"""SELECT execution: joins, filtering, grouping, DISTINCT, ORDER BY, LIMIT/OFFSET."""
from .errors import ExecutionError
from .expr import Scope, compile_expr
from .values import condition


def lookup(tables, name):
    table = tables.get(name.lower())
    if table is None:
        raise ExecutionError(f"no such table: {name}")
    return table


def _expand_items(st, scope):
    """Return a list of (output name, node, explicit alias) for the select list."""
    outputs = []
    for item in st.items:
        if not item.star:
            node = item.node
            if item.alias is not None:
                name = item.alias
            elif item.plain:
                name = scope.columns[scope.resolve(node[1], node[2])].name
            else:
                name = item.text
            outputs.append((name, node, item.alias, item.has_agg))
            continue
        if item.qualifier is not None:
            picked = [e for e in scope.entries if e[0] == item.qualifier.lower()]
            if not picked:
                raise ExecutionError(f"no such table: {item.qualifier}")
        else:
            picked = scope.entries
            if not picked:
                raise ExecutionError("no tables specified")
        for _, table, offset in picked:
            for i, col in enumerate(table.columns):
                outputs.append((col.name, ("idx", offset + i, col.name), None, False))
    return outputs


def run_select(tables, st):
    """Execute a parsed SELECT; returns (column names, list of row tuples)."""
    scope = Scope()
    ons = []
    if st.source is not None:
        ref = st.source
        scope.add(ref.alias or ref.name, lookup(tables, ref.name))
        for j in st.joins:
            scope.add(j.ref.alias or j.ref.name, lookup(tables, j.ref.name))
            ons.append(compile_expr(j.on, scope))
    outputs = _expand_items(st, scope)
    is_agg = bool(st.group) or st.having is not None or st.having_agg or \
        any(o[3] for o in outputs) or any(o.has_agg for o in st.order)
    mode = "group" if is_agg else "row"

    where = compile_expr(st.where, scope) if st.where is not None else None
    group_fns = [compile_expr(g, scope) for g in st.group]
    scope.group_cols = {scope.resolve(g[1], g[2]) for g in st.group if g[0] == "col"}
    out_fns = [compile_expr(o[1], scope, mode) for o in outputs]
    having = compile_expr(st.having, scope, mode) if st.having is not None else None
    order = _compile_order(st, scope, outputs, mode)

    # rows: FROM / JOIN
    rows = [[]]
    if st.source is not None:
        rows = list(lookup(tables, st.source.name).rows)
        for j, on in zip(st.joins, ons):
            right = lookup(tables, j.ref.name)
            nulls = [None] * len(right.columns)
            joined = []
            for left in rows:
                matched = False
                for r in right.rows:
                    combined = left + r
                    if condition(on(combined)):
                        joined.append(combined)
                        matched = True
                if j.left and not matched:
                    joined.append(left + nulls)
            rows = joined
    if where is not None:
        rows = [r for r in rows if condition(where(r))]

    if is_agg:
        if group_fns:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(f(r) for f in group_fns), []).append(r)
            units = list(groups.values())
        else:
            units = [rows]
        if having is not None:
            units = [u for u in units if condition(having(u))]
    else:
        units = rows

    results = [(tuple(f(u) for f in out_fns), u) for u in units]
    if st.distinct:
        seen, unique = set(), []
        for pair in results:
            if pair[0] not in seen:
                seen.add(pair[0])
                unique.append(pair)
        results = unique
    if order:
        results = _sort(results, order)
    out = [pair[0] for pair in results]
    start = st.offset or 0
    if st.limit is not None:
        out = out[start:start + st.limit]
    elif start:
        out = out[start:]
    return [o[0] for o in outputs], out


def _compile_order(st, scope, outputs, mode):
    """Each key is (output position or None, compiled function or None, descending)."""
    keys = []
    for item in st.order:
        node = item.node
        if node[0] == "lit" and isinstance(node[1], int):
            k = node[1]
            if not 1 <= k <= len(outputs):
                raise ExecutionError(f"ORDER BY position {k} out of range")
            keys.append((k - 1, None, item.desc))
            continue
        if item.bare:
            pos = next((i for i, o in enumerate(outputs)
                        if o[2] is not None and o[2].lower() == node[2].lower()), None)
            if pos is not None:
                keys.append((pos, None, item.desc))
                continue
        keys.append((None, compile_expr(node, scope, mode), item.desc))
    return keys


def _sort(results, order):
    idx = list(range(len(results)))
    for pos, fn, desc in reversed(order):
        col = [pair[0][pos] if fn is None else fn(pair[1]) for pair in results]
        if len({isinstance(v, str) for v in col if v is not None}) > 1:
            raise ExecutionError("cannot order TEXT together with numbers")
        idx.sort(key=lambda i: (0, 0) if col[i] is None else (1, col[i]), reverse=desc)
    return [results[i] for i in idx]
