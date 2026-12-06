"""Statement execution.

``run(stmt, tables)`` is pure with respect to its inputs: tables (dict keyed by lower-case
name) and Table objects are never mutated; a new dict is returned for changes, so a
raised exception leaves the database exactly as it was.
Returns (tables, result) where result is None or (columns, rows).
"""
from .errors import ExecutionError
from .expr import Binder, Scope, has_aggregate, truthy
from .schema import Column, Table, check_row, coerce


def run(stmt, tables):
    return _HANDLERS[stmt[0]](stmt, tables)


def _lookup(tables, name):
    t = tables.get(name.lower())
    if t is None:
        raise ExecutionError(f"no such table: {name}")
    return t


def _create(stmt, tables):
    _, name, if_not, defs = stmt
    if name.lower() in tables:
        if if_not:
            return tables, None
        raise ExecutionError(f"table already exists: {name}")
    cols, seen, pk = [], set(), False
    for d in defs:
        if d["name"].lower() in seen:
            raise ExecutionError(f"duplicate column name: {d['name']}")
        seen.add(d["name"].lower())
        if d["primary_key"]:
            if pk:
                raise ExecutionError(f"multiple primary keys for table {name}")
            pk = True
        col = Column(**d)
        col.default = coerce(col, col.default)
        cols.append(col)
    new = dict(tables)
    new[name.lower()] = Table(name, cols)
    return new, None


def _drop(stmt, tables):
    _, name, if_exists = stmt
    if name.lower() not in tables:
        if if_exists:
            return tables, None
        raise ExecutionError(f"no such table: {name}")
    new = dict(tables)
    del new[name.lower()]
    return new, None


def _target_columns(table, names):
    idxs = []
    for n in names:
        i = table.index.get(n.lower())
        if i is None:
            raise ExecutionError(f"no such column: {n}")
        if i in idxs:
            raise ExecutionError(f"duplicate column name: {n}")
        idxs.append(i)
    return idxs


def _unique_error(table, ci):
    return ExecutionError(f"UNIQUE constraint failed: {table.name}.{table.columns[ci].name}")


def _insert(stmt, tables):
    _, name, names, value_rows = stmt
    table = _lookup(tables, name)
    targets = list(range(len(table.columns))) if names is None \
        else _target_columns(table, names)
    binder = Binder(Scope())
    fns = [[binder.bind(e) for e in row] for row in value_rows]
    uniq = [i for i, c in enumerate(table.columns) if c.unique]
    seen = {i: {r[i] for r in table.rows if r[i] is not None} for i in uniq}
    new_rows = []
    for row_fns in fns:
        if len(row_fns) != len(targets):
            raise ExecutionError(f"expected {len(targets)} values, got {len(row_fns)}")
        vals = [f(()) for f in row_fns]
        row = [c.default for c in table.columns]
        for i, v in zip(targets, vals):
            row[i] = v
        row = check_row(table, row)
        for i in uniq:
            if row[i] is not None:
                if row[i] in seen[i]:
                    raise _unique_error(table, i)
        for i in uniq:
            if row[i] is not None:
                seen[i].add(row[i])
        new_rows.append(row)
    new = dict(tables)
    new[name.lower()] = table.with_rows(table.rows + new_rows)
    return new, None


def _table_scope(table):
    scope = Scope()
    scope.add(table.name, table)
    return scope


def _update(stmt, tables):
    _, name, sets, where = stmt
    table = _lookup(tables, name)
    targets = _target_columns(table, [c for c, _ in sets])
    binder = Binder(_table_scope(table))
    fns = [binder.bind(e) for _, e in sets]
    where_fn = binder.bind(where) if where is not None else None
    order = sorted(range(len(targets)), key=lambda k: targets[k])
    rows = []
    for row in table.rows:
        if where_fn is not None and not truthy(where_fn(row)):
            rows.append(row)
            continue
        vals = [f(row) for f in fns]
        new = list(row)
        for i, v in zip(targets, vals):
            new[i] = v
        # type / NOT NULL checks for the assigned columns, in table order
        for k in order:
            col = table.columns[targets[k]]
            v = coerce(col, new[targets[k]])
            if v is None and col.not_null:
                raise ExecutionError(
                    f"NOT NULL constraint failed: {table.name}.{col.name}")
            new[targets[k]] = v
        rows.append(tuple(new))
    for i in sorted(targets):
        if table.columns[i].unique:
            seen = set()
            for r in rows:
                if r[i] is not None:
                    if r[i] in seen:
                        raise _unique_error(table, i)
                    seen.add(r[i])
    new = dict(tables)
    new[name.lower()] = table.with_rows(rows)
    return new, None


def _delete(stmt, tables):
    _, name, where = stmt
    table = _lookup(tables, name)
    if where is None:
        rows = []
    else:
        fn = Binder(_table_scope(table)).bind(where)
        rows = [r for r in table.rows if not truthy(fn(r))]
    new = dict(tables)
    new[name.lower()] = table.with_rows(rows)
    return new, None


# -- SELECT ---------------------------------------------------------------
def _sort_key(v):
    return (0,) if v is None else (1, v)


def _select(stmt, tables):
    s = stmt[1]
    scope = Scope()
    sources = []
    for tname, alias in s.tables:
        t = _lookup(tables, tname)
        scope.add(alias or tname, t)
        sources.append(t)
    ons = []
    for k, (outer, on) in enumerate(s.joins, start=1):
        partial = Scope()
        partial.entries = scope.entries[:k + 1]
        ons.append((outer, Binder(partial).bind(on)))
    row_binder = Binder(scope)
    where_fn = row_binder.bind(s.where) if s.where is not None else None
    group_fns = [row_binder.bind(g) for g in s.group_by]

    # output items: (name, node or column index, explicit alias)
    items = []
    for it in s.items:
        if it[0] == "star":
            if not scope.entries:
                raise ExecutionError("no tables specified")
            hit = False
            for q, t, off in scope.entries:
                if it[1] is None or q.lower() == it[1].lower():
                    hit = True
                    items += [(c.name, ("idx", off + i), None) for i, c in enumerate(t.columns)]
            if not hit:
                raise ExecutionError(f"no such table: {it[1]}")
        else:
            _, node, alias, text = it
            name = alias
            if name is None:
                if node[0] == "col":
                    name = _declared(scope, node)
                else:
                    name = text
            items.append((name, node, alias))

    aliases = {}
    for k, (_, _, alias) in enumerate(items):
        if alias is not None:
            aliases.setdefault(alias.lower(), k)
    order_specs = []   # ('pos', k) or ('expr', node)
    for node, _ in s.order_by:
        if node[0] == "lit" and isinstance(node[1], int):
            if not 1 <= node[1] <= len(items):
                raise ExecutionError(f"ORDER BY position {node[1]} out of range")
            order_specs.append(("pos", node[1] - 1))
        elif node[0] == "col" and node[1] is None and node[2].lower() in aliases:
            order_specs.append(("pos", aliases[node[2].lower()]))
        else:
            order_specs.append(("expr", node))

    item_nodes = [n for _, n, _ in items if n[0] != "idx"]
    aggregate = bool(s.group_by) or s.having is not None or any(
        has_aggregate(n) for n in item_nodes) or any(
        has_aggregate(sp[1]) for sp in order_specs if sp[0] == "expr")

    if aggregate:
        gset = set()
        for g in s.group_by:
            if g[0] == "col":
                gset.add(scope.resolve(g[1], g[2], g[3]))
        binder = Binder(scope, gset)
        having_fn = binder.bind(s.having) if s.having is not None else None
    else:
        binder = row_binder
        having_fn = None
    out_fns = []
    for _, n, _ in items:
        if n[0] == "idx":
            idx = n[1]
            if aggregate:
                if idx not in gset:
                    raise ExecutionError("column must appear in GROUP BY or an aggregate")
                out_fns.append(lambda ctx, idx=idx: ctx[0][idx])
            else:
                out_fns.append(lambda ctx, idx=idx: ctx[idx])
        else:
            out_fns.append(binder.bind(n))
    key_fns = [binder.bind(sp[1]) if sp[0] == "expr" else None for sp in order_specs]

    # -- execution ---
    rows = sources[0].rows if sources else [()]
    for (outer, on_fn), right in zip(ons, sources[1:]):
        joined = []
        nulls = (None,) * len(right.columns)
        for left in rows:
            matched = False
            for r in right.rows:
                c = left + r
                if truthy(on_fn(c)):
                    joined.append(c)
                    matched = True
            if outer and not matched:
                joined.append(left + nulls)
        rows = joined
    if where_fn is not None:
        rows = [r for r in rows if truthy(where_fn(r))]
    if aggregate:
        if group_fns:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(f(r) for f in group_fns), []).append(r)
            ctxs = list(groups.values())
        else:
            ctxs = [list(rows)]
        if having_fn is not None:
            ctxs = [g for g in ctxs if truthy(having_fn(g))]
    else:
        ctxs = rows

    entries = []
    for ctx in ctxs:
        out = tuple(f(ctx) for f in out_fns)
        keys = [out[sp[1]] if sp[0] == "pos" else kf(ctx)
                for sp, kf in zip(order_specs, key_fns)]
        entries.append((out, keys))
    if s.distinct:
        seen = set()
        uniq = []
        for e in entries:
            if e[0] not in seen:
                seen.add(e[0])
                uniq.append(e)
        entries = uniq
    for k in range(len(order_specs) - 1, -1, -1):
        vals = [e[1][k] for e in entries if e[1][k] is not None]
        if any(isinstance(v, str) for v in vals) and not all(isinstance(v, str) for v in vals):
            raise ExecutionError("ORDER BY key mixes TEXT and numbers")
        entries.sort(key=lambda e, k=k: _sort_key(e[1][k]), reverse=s.order_by[k][1])
    result = [e[0] for e in entries]
    start = s.offset or 0
    if s.limit is not None:
        result = result[start:start + s.limit]
    else:
        result = result[start:]
    return tables, ([n for n, _, _ in items], result)


def _declared(scope, node):
    idx = scope.resolve(node[1], node[2], node[3])
    for _, t, off in scope.entries:
        if off <= idx < off + len(t.columns):
            return t.columns[idx - off].name


def _txn(stmt, tables):  # handled by Database; here only for completeness
    raise AssertionError("transaction statements are handled by Database")


_HANDLERS = {"create": _create, "drop": _drop, "insert": _insert, "update": _update,
             "delete": _delete, "select": _select, "begin": _txn, "commit": _txn,
             "rollback": _txn}
