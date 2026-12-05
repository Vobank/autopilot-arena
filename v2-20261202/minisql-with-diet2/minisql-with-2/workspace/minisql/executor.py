"""Statement execution.

Every function takes the current ``{lower_name: Table}`` mapping and either
returns a *new* mapping (DDL/DML) or the result rows (SELECT).  Nothing is
mutated in place, which makes statement atomicity and transactions trivial:
a snapshot is just a reference to the old mapping.
"""

from .catalog import Column, Table, check_store, check_type
from .errors import ExecutionError
from .expr import (Resolver, Scope, compute_aggregate, contains_agg, ev,
                   is_num, truth)


def _get_table(tables, name):
    t = tables.get(name.lower())
    if t is None:
        raise ExecutionError(f"no such table: {name}")
    return t


def _column_index(table, name):
    for i, c in enumerate(table.columns):
        if c.name.lower() == name.lower():
            return i
    raise ExecutionError(f"no such column: {name}")


def _target_columns(table, names):
    idx = []
    for name in names:
        i = _column_index(table, name)
        if i in idx:
            raise ExecutionError(f"duplicate column name: {name}")
        idx.append(i)
    return idx


# -- DDL ----------------------------------------------------------------------
def create_table(tables, name, if_not_exists, defs):
    if name.lower() in tables:
        if if_not_exists:
            return tables
        raise ExecutionError(f"table already exists: {name}")
    cols, seen, has_pk = [], set(), False
    for d in defs:
        if d.name.lower() in seen:
            raise ExecutionError(f"duplicate column name: {d.name}")
        seen.add(d.name.lower())
        if d.primary_key:
            if has_pk:
                raise ExecutionError(f"multiple primary keys for table {name}")
            has_pk = True
        col = Column(d.name, d.type, d.primary_key, d.not_null or d.primary_key,
                     d.unique or d.primary_key, None)
        cols.append(col._replace(default=check_type(col, d.default)))
    new = dict(tables)
    new[name.lower()] = Table(name, cols)
    return new


def drop_table(tables, name, if_exists):
    if name.lower() not in tables:
        if if_exists:
            return tables
        raise ExecutionError(f"no such table: {name}")
    new = dict(tables)
    del new[name.lower()]
    return new


# -- DML ----------------------------------------------------------------------
def _unique_sets(table, rows):
    return [(i, {r[i] for r in rows if r[i] is not None})
            for i, c in enumerate(table.columns) if c.unique]


def _violation(table, i):
    return ExecutionError(f"UNIQUE constraint failed: {table.name}.{table.columns[i].name}")


def insert(tables, name, col_names, value_rows):
    table = _get_table(tables, name)
    targets = (list(range(len(table.columns))) if col_names is None
               else _target_columns(table, col_names))
    resolver = Resolver(Scope())
    exprs = [[resolver.resolve(e) for e in row] for row in value_rows]
    uniq = _unique_sets(table, table.rows)
    new_rows = []
    for row in exprs:
        if len(row) != len(targets):
            raise ExecutionError(f"expected {len(targets)} values, got {len(row)}")
        vals = [ev(e, ()) for e in row]
        full = [c.default for c in table.columns]
        for i, v in zip(targets, vals):
            full[i] = v
        full = [check_store(table, c, v) for c, v in zip(table.columns, full)]
        for i, seen in uniq:
            if full[i] is not None and full[i] in seen:
                raise _violation(table, i)
        for i, seen in uniq:
            if full[i] is not None:
                seen.add(full[i])
        new_rows.append(full)
    new = dict(tables)
    new[name.lower()] = table.with_rows(table.rows + new_rows)
    return new


def _single_scope(table):
    return Scope([(table.name, table, 0)])


def update(tables, name, sets, where):
    table = _get_table(tables, name)
    targets = _target_columns(table, [c for c, _ in sets])
    resolver = Resolver(_single_scope(table))
    exprs = [resolver.resolve(e) for _, e in sets]
    cond = resolver.resolve(where) if where is not None else None
    order = sorted(range(len(targets)), key=lambda k: targets[k])
    new_rows = []
    for row in table.rows:
        if cond is not None and truth(ev(cond, row)) is not True:
            new_rows.append(row)
            continue
        vals = [ev(e, row) for e in exprs]
        new = list(row)
        for k in order:
            i = targets[k]
            new[i] = check_store(table, table.columns[i], vals[k])
        new_rows.append(new)
    for i, seen in _unique_sets(table, []):
        for r in new_rows:
            v = r[i]
            if v is not None:
                if v in seen:
                    raise _violation(table, i)
                seen.add(v)
    new = dict(tables)
    new[name.lower()] = table.with_rows(new_rows)
    return new


def delete(tables, name, where):
    table = _get_table(tables, name)
    cond = Resolver(_single_scope(table)).resolve(where) if where is not None else None
    kept = [] if cond is None else [r for r in table.rows if truth(ev(cond, r)) is not True]
    new = dict(tables)
    new[name.lower()] = table.with_rows(kept)
    return new


# -- SELECT -------------------------------------------------------------------
def _sort_key(v):
    return (0, 0) if v is None else (1, v)


def select(tables, sel):
    """Run a SELECT; returns (rows, column names)."""
    sources, width = [], 0
    seen = set()
    for name, alias, _, _ in sel.sources:
        table = _get_table(tables, name)
        qual = alias or name
        if qual.lower() in seen:
            raise ExecutionError(f"duplicate table name in FROM: {qual}")
        seen.add(qual.lower())
        sources.append((qual, table, width))
        width += len(table.columns)
    full_scope = Scope(sources)

    # ON / WHERE / GROUP BY are resolved without aggregates.
    ons = []
    for k, (_, _, _, on) in enumerate(sel.sources):
        ons.append(Resolver(Scope(sources[:k + 1])).resolve(on) if on is not None else None)
    plain = Resolver(full_scope)
    where = plain.resolve(sel.where) if sel.where is not None else None
    group = [plain.resolve(g) for g in sel.group]
    group_slots = {g[1] for raw, g in zip(sel.group, group) if raw[0] == "col"}

    # Expand the select list.
    out = []  # (name, unresolved node, explicit alias)
    for item in sel.items:
        if item[0] == "star":
            qual = item[1]
            matched = False
            for q, table, _ in sources:
                if qual is None or q.lower() == qual.lower():
                    matched = True
                    for c in table.columns:
                        out.append((c.name, ("col", q, c.name, c.name), None))
            if not matched:
                raise ExecutionError(
                    f"no such table: {qual}" if qual else "SELECT * requires a FROM clause")
        else:
            _, node, alias, text = item
            if alias is not None:
                name = alias
            elif node[0] == "col":
                name = full_scope.lookup(node[1], node[2])[1].name
            else:
                name = text
            out.append((name, node, alias))

    order_nodes = [o for o, _ in sel.order]
    aggregate = (bool(sel.group) or sel.having is not None
                 or any(contains_agg(n) for _, n, _ in out)
                 or any(contains_agg(n) for n in order_nodes))
    res = Resolver(full_scope, allow_aggs=aggregate,
                   group_slots=group_slots if aggregate else None)
    out_exprs = [res.resolve(n) for _, n, _ in out]
    having = res.resolve(sel.having) if sel.having is not None else None
    aliases = {a.lower(): i for i, (_, _, a) in reversed(list(enumerate(out))) if a is not None}
    order = []  # (kind, value, desc): kind 'out' index or 'expr' node
    for node, desc in sel.order:
        if node[0] == "lit" and type(node[1]) is int:
            if not 1 <= node[1] <= len(out):
                raise ExecutionError(f"ORDER BY position {node[1]} out of range")
            order.append(("out", node[1] - 1, desc))
        elif node[0] == "col" and node[1] is None and node[2].lower() in aliases:
            order.append(("out", aliases[node[2].lower()], desc))
        else:
            order.append(("expr", res.resolve(node), desc))

    # Execute: rows, joins, WHERE.
    rows = [[]]
    if sources:
        rows = [list(r) for r in sources[0][1].rows]
        for k in range(1, len(sources)):
            right = sources[k][1]
            left_join = sel.sources[k][2] == "LEFT"
            width = len(right.columns)
            joined = []
            for lrow in rows:
                matched = False
                for rrow in right.rows:
                    combo = lrow + rrow
                    if truth(ev(ons[k], combo)) is True:
                        joined.append(combo)
                        matched = True
                if left_join and not matched:
                    joined.append(lrow + [None] * width)
            rows = joined
    if where is not None:
        rows = [r for r in rows if truth(ev(where, r)) is True]

    # Grouping.
    if aggregate:
        if sel.group:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(ev(g, r) for g in group), []).append(r)
            group_rows = list(groups.values())
        else:
            group_rows = [rows]
        envs = []
        for grows in group_rows:
            rep = grows[0] if grows else [None] * width
            vals = [compute_aggregate(n, a, grows) for n, a in res.aggs]
            if having is None or truth(ev(having, rep, vals)) is True:
                envs.append((rep, vals))
    else:
        envs = [(r, None) for r in rows]

    results = [(tuple(ev(e, r, a) for e in out_exprs), (r, a)) for r, a in envs]
    if sel.distinct:
        seen_rows, uniq = set(), []
        for item in results:
            if item[0] not in seen_rows:
                seen_rows.add(item[0])
                uniq.append(item)
        results = uniq

    # ORDER BY: stable passes from the last key to the first.
    for kind, val, desc in reversed(order):
        keys = [outv[val] if kind == "out" else ev(val, *env) for outv, env in results]
        _check_comparable(keys)
        idx = sorted(range(len(results)), key=lambda i: _sort_key(keys[i]), reverse=desc)
        results = [results[i] for i in idx]

    final = [r[0] for r in results]
    start = sel.offset or 0
    if sel.limit is not None:
        final = final[start:start + sel.limit]
    else:
        final = final[start:]
    return final, [n for n, _, _ in out]


def _check_comparable(keys):
    has_num = has_text = False
    for k in keys:
        if k is None:
            continue
        if is_num(k):
            has_num = True
        else:
            has_text = True
    if has_num and has_text:
        raise ExecutionError("cannot order numbers and text together")
