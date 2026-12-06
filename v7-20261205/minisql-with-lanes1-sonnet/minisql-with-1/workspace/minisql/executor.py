"""Statement execution against a dict of tables (lower-case name -> Table)."""


from . import parser as P
from .errors import ExecutionError
from .evaluator import Compiler, has_aggregate, is_true, sort_key, is_num
from .storage import Column, Table, check_row, check_type


class RowScope:
    """Name resolution over an ordered list of (qualifier, Table) sources."""

    def __init__(self, sources):
        self.sources = sources
        self.cols = []  # (qualifier lower, column lower)
        for q, t in sources:
            for c in t.columns:
                self.cols.append((q.lower(), c.name.lower()))

    def resolve(self, qual, name):
        if qual is None:
            hits = [i for i, (_, c) in enumerate(self.cols) if c == name.lower()]
            shown = name
        else:
            hits = [i for i, (q, c) in enumerate(self.cols) if q == qual.lower() and c == name.lower()]
            shown = f"{qual}.{name}"
        if not hits:
            raise ExecutionError(f"no such column: {shown}")
        if len(hits) > 1:
            raise ExecutionError(f"ambiguous column name: {shown}")
        return hits[0]

    def prefix(self, n_sources):
        return RowScope(self.sources[:n_sources])


def _table(tables, name):
    t = tables.get(name.lower())
    if t is None:
        raise ExecutionError(f"no such table: {name}")
    return t


def _check_unique(table, rows):
    """Raise on the first UNIQUE violation (columns in table order) in ``rows``."""
    for idx, col in enumerate(table.columns):
        if not col.unique:
            continue
        seen = set()
        for r in rows:
            v = r[idx]
            if v is None:
                continue
            if v in seen:
                raise ExecutionError(f"UNIQUE constraint failed: {table.name}.{col.name}")
            seen.add(v)


def _resolve_columns(table, names):
    idxs, seen = [], set()
    lookup = {c.name.lower(): i for i, c in enumerate(table.columns)}
    for n in names:
        i = lookup.get(n.lower())
        if i is None:
            raise ExecutionError(f"no such column: {n}")
        if i in seen:
            raise ExecutionError(f"duplicate column name: {n}")
        seen.add(i)
        idxs.append(i)
    return idxs


# -- DDL ------------------------------------------------------------------

def create_table(tables, st):
    key = st.name.lower()
    if key in tables:
        if st.if_not_exists:
            return
        raise ExecutionError(f"table already exists: {st.name}")
    cols, seen, has_pk = [], set(), False
    for d in st.columns:
        if d.name.lower() in seen:
            raise ExecutionError(f"duplicate column name: {d.name}")
        seen.add(d.name.lower())
        if d.primary_key:
            if has_pk:
                raise ExecutionError(f"multiple primary keys for table {st.name}")
            has_pk = True
        col = Column(d.name, d.type, d.primary_key, d.not_null, d.unique, None)
        col.default = check_type(col, d.default)
        cols.append(col)
    tables[key] = Table(st.name, cols)


def drop_table(tables, st):
    key = st.name.lower()
    if key not in tables:
        if st.if_exists:
            return
        raise ExecutionError(f"no such table: {st.name}")
    del tables[key]


# -- DML ------------------------------------------------------------------

def insert(tables, st):
    table = _table(tables, st.table)
    if st.columns is None:
        idxs = list(range(len(table.columns)))
    else:
        idxs = _resolve_columns(table, st.columns)
    comp = Compiler(RowScope([]))
    compiled = [[comp.compile(e) for e in row] for row in st.rows]
    new_rows = []
    seen_by_col = {i: {r[i] for r in table.rows if r[i] is not None}
                   for i, c in enumerate(table.columns) if c.unique}
    for row in compiled:
        if len(row) != len(idxs):
            raise ExecutionError(f"expected {len(idxs)} values, got {len(row)}")
        values = [c.default for c in table.columns]
        for i, f in zip(idxs, row):
            values[i] = f(())
        stored = check_row(table, values)
        for idx, seen in seen_by_col.items():
            v = stored[idx]
            if v is not None:
                if v in seen:
                    raise ExecutionError(
                        f"UNIQUE constraint failed: {table.name}.{table.columns[idx].name}")
                seen.add(v)
        new_rows.append(stored)
    table.rows = table.rows + new_rows


def update(tables, st):
    table = _table(tables, st.table)
    idxs = _resolve_columns(table, [c for c, _ in st.sets])
    comp = Compiler(RowScope([(table.name, table)]))
    sets = [comp.compile(e) for _, e in st.sets]
    where = comp.compile(st.where) if st.where is not None else None
    out = []
    for row in table.rows:
        if where is not None and not is_true(where(row)):
            out.append(row)
            continue
        values = list(row)
        for i, f in zip(idxs, sets):
            values[i] = f(row)
        out.append(check_row(table, values))
    _check_unique(table, out)
    table.rows = out


def delete(tables, st):
    table = _table(tables, st.table)
    if st.where is None:
        table.rows = []
        return
    where = Compiler(RowScope([(table.name, table)])).compile(st.where)
    table.rows = [r for r in table.rows if not is_true(where(r))]


# -- SELECT ---------------------------------------------------------------

def select(tables, st):
    """Returns (column names, rows)."""
    sources, seen = [], set()
    for ref in st.tables:
        t = _table(tables, ref.name)
        q = ref.alias or ref.name
        if q.lower() in seen:
            raise ExecutionError(f"duplicate table name in FROM: {q}")
        seen.add(q.lower())
        sources.append((q, t))
    scope = RowScope(sources)
    row_comp = Compiler(scope)

    # output items
    names, out_exprs, out_aliases = [], [], []   # out_exprs: ('idx', i) or ('expr', ast)
    offsets = []
    off = 0
    for _, t in sources:
        offsets.append(off)
        off += len(t.columns)
    for item in st.items:
        if item.kind == "star":
            if not sources:
                raise ExecutionError("no tables specified")
            for i, (_, t) in enumerate(sources):
                for j, c in enumerate(t.columns):
                    names.append(c.name)
                    out_exprs.append(("col", None, offsets[i] + j))
                    out_aliases.append(None)
        elif item.kind == "qstar":
            hits = [i for i, (q, _) in enumerate(sources) if q.lower() == item.qual.lower()]
            if not hits:
                raise ExecutionError(f"no such table: {item.qual}")
            i = hits[0]
            for j, c in enumerate(sources[i][1].columns):
                names.append(c.name)
                out_exprs.append(("col", None, offsets[i] + j))
                out_aliases.append(None)
        else:
            e = item.expr
            if item.alias is not None:
                names.append(item.alias)
            elif e[0] == "col":
                names.append(sources and _declared(scope, sources, e) or e[2])
            else:
                names.append(item.text)
            out_exprs.append(("ast", e))
            out_aliases.append(item.alias)

    # which query shape
    exprs_to_scan = [x[1] for x in out_exprs if x[0] == "ast"] + [e for e, _ in st.order]
    is_agg = bool(st.group) or st.having is not None or any(has_aggregate(e) for e in exprs_to_scan)

    # joins
    join_conds = []
    for n, ref in enumerate(st.tables):
        join_conds.append(Compiler(scope.prefix(n + 1)).compile(ref.on) if ref.on is not None else None)
    where = row_comp.compile(st.where) if st.where is not None else None
    group_fns = [row_comp.compile(g) for g in st.group]

    if is_agg:
        group_cols = {scope.resolve(g[1], g[2]) for g in st.group if g[0] == "col"}
        comp = Compiler(scope, group_cols)
    else:
        comp = row_comp

    def compile_out(entry):
        if entry[0] == "col":
            idx = entry[2]
            if is_agg and idx not in group_cols:
                raise ExecutionError("column must appear in GROUP BY or in an aggregate")
            return (lambda env: env[0][idx]) if is_agg else (lambda env: env[idx])
        return comp.compile(entry[1])

    out_fns = [compile_out(x) for x in out_exprs]
    having = comp.compile(st.having) if st.having is not None else None

    # ORDER BY
    order_fns = []   # ('out', k) or ('fn', f)
    for e, _ in st.order:
        if e[0] == "lit" and type(e[1]) is int:
            if not 1 <= e[1] <= len(out_fns):
                raise ExecutionError(f"ORDER BY position {e[1]} out of range")
            order_fns.append(("out", e[1] - 1))
        elif e[0] == "col" and e[1] is None and any(
                a is not None and a.lower() == e[2].lower() for a in out_aliases):
            k = next(i for i, a in enumerate(out_aliases) if a is not None and a.lower() == e[2].lower())
            order_fns.append(("out", k))
        else:
            order_fns.append(("fn", comp.compile(e)))

    # rows: FROM / joins / WHERE
    rows = [()]
    for n, ref in enumerate(st.tables):
        right = sources[n][1].rows
        width = len(sources[n][1].columns)
        cond = join_conds[n]
        new = []
        for left in rows:
            matched = False
            for r in right:
                comb = left + r
                if cond is None or is_true(cond(comb)):
                    new.append(comb)
                    matched = True
            if ref.join == "left" and not matched:
                new.append(left + (None,) * width)
        rows = new
    if where is not None:
        rows = [r for r in rows if is_true(where(r))]

    # grouping
    if is_agg:
        if group_fns:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(f(r) for f in group_fns), []).append(r)
            envs = list(groups.values())
        else:
            envs = [rows]
        if having is not None:
            envs = [g for g in envs if is_true(having(g))]
    else:
        envs = rows

    # outputs
    results = []
    for env in envs:
        out = tuple(f(env) for f in out_fns)
        keys = [out[k] if kind == "out" else k(env) for kind, k in order_fns]
        results.append((out, keys))
    if st.distinct:
        seen_out, uniq = set(), []
        for out, keys in results:
            if out not in seen_out:
                seen_out.add(out)
                uniq.append((out, keys))
        results = uniq
    for pos in range(len(order_fns) - 1, -1, -1):
        vals = [keys[pos] for _, keys in results]
        has_num = any(is_num(v) for v in vals)
        has_str = any(isinstance(v, str) for v in vals)
        if has_num and has_str:
            raise ExecutionError("cannot order numbers and text together")
        results.sort(key=lambda item: sort_key(item[1][pos]), reverse=st.order[pos][1])
    final = [out for out, _ in results]
    if st.offset:
        final = final[st.offset:]
    if st.limit is not None:
        final = final[:st.limit]
    return names, final


def _declared(scope, sources, e):
    idx = scope.resolve(e[1], e[2])
    for _, t in sources:
        if idx < len(t.columns):
            return t.columns[idx].name
        idx -= len(t.columns)


HANDLERS = {
    P.CreateTable: create_table, P.DropTable: drop_table, P.Insert: insert,
    P.Update: update, P.Delete: delete,
}
