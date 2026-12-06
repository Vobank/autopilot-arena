"""Statement execution: DDL, DML and SELECT. Every statement computes its result first and
only then commits it to the tables, so a failure leaves the database untouched."""
from .errors import ExecutionError
from .expr import Compiler, Scope, contains_aggregate, truthy
from .table import Column, Table


def get_table(tables, name):
    t = tables.get(name.lower())
    if t is None:
        raise ExecutionError(f"no such table: {name}")
    return t


# ---------------------------------------------------------------- DDL
def create(tables, st):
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
        cols.append(Column(d.name, d.type, d.primary_key, d.not_null, d.unique, d.default))
    probe = Table(st.name, cols)
    for i, c in enumerate(cols):
        if c.default is not None:
            c.default = probe.coerce(i, c.default)
    tables[key] = Table(st.name, cols)


def drop(tables, st):
    if st.name.lower() not in tables:
        if st.if_exists:
            return
        raise ExecutionError(f"no such table: {st.name}")
    del tables[st.name.lower()]


# ---------------------------------------------------------------- DML
def _targets(table, names):
    idxs = []
    for n in names:
        i = table.colmap.get(n.lower())
        if i is None:
            raise ExecutionError(f"no such column: {n}")
        if i in idxs:
            raise ExecutionError(f"duplicate column name: {n}")
        idxs.append(i)
    return idxs


def insert(tables, st):
    table = get_table(tables, st.name)
    names = st.columns if st.columns is not None else [c.name for c in table.columns]
    targets = _targets(table, names)
    comp = Compiler()
    rows_fs = [[comp.compile(e) for e in row] for row in st.rows]
    index = table.index()
    pending = {i: set() for i in table.unique_cols}
    new_rows = []
    for fs in rows_fs:
        if len(fs) != len(targets):
            raise ExecutionError(f"expected {len(targets)} values, got {len(fs)}")
        given = dict(zip(targets, (f(None) for f in fs)))
        row = [table.coerce(i, given[i] if i in given else c.default)
               for i, c in enumerate(table.columns)]
        for i in table.unique_cols:
            v = row[i]
            if v is not None:
                if v in index[i] or v in pending[i]:
                    raise table.unique_violation(i)
                pending[i].add(v)
        new_rows.append(row)
    table.rows.extend(new_rows)
    for i, s in pending.items():
        index[i].update(s)


def update(tables, st):
    table = get_table(tables, st.name)
    targets = _targets(table, [c for c, _ in st.sets])
    scope = Scope([(table.name.lower(), table, 0)])
    comp = Compiler(scope)
    fs = [comp.compile(e) for _, e in st.sets]
    where = comp.compile(st.where) if st.where is not None else None
    new_rows = []
    for row in table.rows:
        if where is None or truthy(where(row)):
            vals = [f(row) for f in fs]
            new = list(row)
            for i in sorted(targets):
                new[i] = table.coerce(i, vals[targets.index(i)])
            row = new
        new_rows.append(row)
    old = table.rows
    table.rows = new_rows
    try:
        table.check_unique_all([i for i in targets if table.columns[i].unique])
    except ExecutionError:
        table.rows = old
        raise
    table.invalidate()


def delete(tables, st):
    table = get_table(tables, st.name)
    if st.where is None:
        kept = []
    else:
        where = Compiler(Scope([(table.name.lower(), table, 0)])).compile(st.where)
        kept = [r for r in table.rows if not truthy(where(r))]
    table.rows = kept
    table.invalidate()


# ---------------------------------------------------------------- SELECT
def _sort_key(v):
    return (0, 0) if v is None else (1, v)


def select(tables, st):
    """Return (rows, column names)."""
    entries, width, srcs = [], 0, []
    refs = ([st.source] if st.source else []) + [j.ref for j in st.joins]
    for ref in refs:
        t = get_table(tables, ref.name)
        q = (ref.alias or t.name).lower()
        if any(e[0] == q for e in entries):
            raise ExecutionError(f"duplicate table name in FROM: {ref.alias or ref.name}")
        entries.append((q, t, width))
        width += len(t.columns)
        srcs.append(t)
    scope = Scope(entries)

    # joins
    rows = [[]]
    if st.source:
        rows = [list(r) for r in srcs[0].rows]
    for k, j in enumerate(st.joins, start=1):
        on = Compiler(Scope(entries[:k + 1])).compile(j.on)
        right, pad = srcs[k].rows, [None] * len(srcs[k].columns)
        out = []
        for l in rows:
            matched = False
            for r in right:
                c = l + r
                if truthy(on(c)):
                    out.append(c)
                    matched = True
            if j.left and not matched:
                out.append(l + pad)
        rows = out
    if st.where is not None:
        where = Compiler(scope).compile(st.where)
        rows = [r for r in rows if truthy(where(r))]

    # select list
    items = []  # (name, node, alias)
    for it in st.items:
        if it.star:
            if it.qual is None and not entries:
                raise ExecutionError("no tables specified")
            hit = False
            for q, t, off in entries:
                if it.qual is None or q == it.qual.lower():
                    hit = True
                    items += [(c.name, ("idx", off + i, c.name), None)
                              for i, c in enumerate(t.columns)]
            if not hit:
                raise ExecutionError(f"no such table: {it.qual}")
        else:
            node = it.expr
            if it.alias is not None:
                name = it.alias
            elif node[0] == "col":
                name = scope.column(scope.resolve(node[1], node[2], node[3])).name
            else:
                name = it.text
            items.append((name, node, it.alias))
    names = [i[0] for i in items]
    aliases = {}
    for k, (_, _, a) in enumerate(items):
        if a is not None:
            aliases.setdefault(a.lower(), k)

    is_agg = bool(st.group or st.having is not None
                  or any(contains_aggregate(n) for _, n, _ in items)
                  or any(contains_aggregate(e) for e, _ in st.order))
    if is_agg:
        keyfs = [Compiler(scope).compile(g) for g in st.group]
        group_cols = {scope.resolve(g[1], g[2], g[3]) for g in st.group if g[0] == "col"}
        comp = Compiler(scope, group=group_cols, agg_ok=True)
        if keyfs:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(f(r) for f in keyfs), []).append(r)
            units = list(groups.values())
        else:
            units = [rows]
    else:
        comp = Compiler(scope)
        units = rows
    out_fs = [comp.compile(n) for _, n, _ in items]
    having = comp.compile(st.having) if st.having is not None else None
    order = []  # (out position or None, fn, desc)
    for e, desc in st.order:
        if e[0] == "lit" and type(e[1]) is int:
            if not 1 <= e[1] <= len(items):
                raise ExecutionError(f"ORDER BY position {e[1]} out of range")
            order.append((e[1] - 1, None, desc))
        elif e[0] == "col" and e[1] is None and e[2].lower() in aliases:
            order.append((aliases[e[2].lower()], None, desc))
        else:
            order.append((None, comp.compile(e), desc))

    if having is not None:
        units = [u for u in units if truthy(having(u))]
    results, seen = [], set()
    for u in units:
        out = [f(u) for f in out_fs]
        if st.distinct:
            key = tuple(out)
            if key in seen:
                continue
            seen.add(key)
        results.append((out, [out[p] if p is not None else f(u) for p, f, _ in order]))
    for pos in range(len(order) - 1, -1, -1):
        kinds = {type(k[pos]) is str for _, k in results if k[pos] is not None}
        if len(kinds) > 1:
            raise ExecutionError("ORDER BY key mixes TEXT and numbers")
        results.sort(key=lambda x: _sort_key(x[1][pos]), reverse=order[pos][2])
    final = [tuple(o) for o, _ in results]
    if st.limit is not None:
        off = st.offset or 0
        final = final[off:off + st.limit]
    return final, names
