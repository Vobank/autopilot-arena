"""SELECT execution."""
from .errors import ExecutionError
from .expr import Compiler, Scope, has_aggregate, keep


def run_select(tables, s):
    """Run a parsed SELECT against `tables`; return (rows, column names)."""
    scope = Scope()
    joins = []   # (table, kind, compiled ON)
    for ref, kind, on in s.sources:
        name, alias = ref
        table = tables.get(name.lower())
        if table is None:
            raise ExecutionError(f"no such table: {name}")
        scope.add(alias or table.name, table)
        joins.append((table, kind, Compiler(scope).c(on) if on is not None else None))

    item_nodes = [it[1] for it in s.items if it[0] == "expr"]
    is_agg = bool(s.group_by) or s.having is not None or any(
        has_aggregate(n) for n in item_nodes + [e for e, _ in s.order_by])

    where = Compiler(scope).c(s.where) if s.where is not None else None
    group_fns = [Compiler(scope).c(e) for e in s.group_by]
    group_cols = {scope.resolve(e[1], e[2])[0] for e in s.group_by if e[0] == "col"}
    comp = Compiler(scope, allow_agg=is_agg, group_cols=group_cols if is_agg else None)

    names, item_fns, aliases = _compile_items(s, scope, comp)
    having = comp.c(s.having) if s.having is not None else None
    order = [(_order_key(e, comp, aliases, len(names)), desc) for e, desc in s.order_by]

    # -- execution ---------------------------------------------------------------
    rows = _join_rows(joins)
    if where:
        rows = [r for r in rows if keep(where(r, None))]
    if is_agg:
        if group_fns:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(f(r, None) for f in group_fns), []).append(r)
            groups = list(groups.values())
        else:
            groups = [rows]
        envs = [(g[0] if g else None, g) for g in groups]
        if having:
            envs = [e for e in envs if keep(having(*e))]
    else:
        envs = [(r, None) for r in rows]
    outs = [tuple(f(r, g) for f in item_fns) for r, g in envs]

    if s.distinct:
        seen, keep_idx = set(), []
        for i, out in enumerate(outs):
            if out not in seen:
                seen.add(out)
                keep_idx.append(i)
        envs, outs = [envs[i] for i in keep_idx], [outs[i] for i in keep_idx]

    idx = list(range(len(outs)))
    for key, desc in reversed(order):
        if isinstance(key, int):
            values = [o[key] for o in outs]
        else:
            values = [key(*e) for e in envs]
        if len({isinstance(v, str) for v in values if v is not None}) > 1:
            raise ExecutionError("ORDER BY key mixes numbers and text")
        idx.sort(key=lambda i: (0, 0) if values[i] is None else (1, values[i]), reverse=desc)
    result = [outs[i] for i in idx]

    start = s.offset or 0
    result = result[start:] if s.limit is None else result[start:start + s.limit]
    return result, names


def _join_rows(joins):
    if not joins:
        return [()]
    rows = [tuple(r) for r in joins[0][0].rows]
    for table, kind, on in joins[1:]:
        nulls = (None,) * len(table.columns)
        out = []
        for left in rows:
            matched = False
            for right in table.rows:
                row = left + right
                if keep(on(row, None)):
                    out.append(row)
                    matched = True
            if kind == "left" and not matched:
                out.append(left + nulls)
        rows = out
    return rows


def _compile_items(s, scope, comp):
    """Return (output names, item closures, {lowercase explicit alias: first position})."""
    names, fns, aliases = [], [], {}
    for item in s.items:
        if item[0] == "star":
            qual = item[1]
            if not scope.tables:
                raise ExecutionError("no tables specified")
            matched = [t for t in scope.tables if qual is None or t[0] == qual.lower()]
            if not matched:
                raise ExecutionError(f"no such table: {qual}")
            for _, table, offset in matched:
                for i, col in enumerate(table.columns):
                    names.append(col.name)
                    fns.append(comp.column(offset + i))
            continue
        _, node, alias, text = item
        fns.append(comp.c(node))
        if alias is not None:
            aliases.setdefault(alias.lower(), len(names))
            names.append(alias)
        elif node[0] == "col":
            names.append(scope.resolve(node[1], node[2])[1])
        else:
            names.append(text)
    return names, fns, aliases


def _order_key(node, comp, aliases, ncols):
    """An int (output column index) or a closure over (row, group)."""
    if node[0] == "lit" and type(node[1]) is int:
        if not 1 <= node[1] <= ncols:
            raise ExecutionError(f"ORDER BY position {node[1]} out of range")
        return node[1] - 1
    if node[0] == "col" and node[1] is None and node[2].lower() in aliases:
        return aliases[node[2].lower()]
    return comp.c(node)
