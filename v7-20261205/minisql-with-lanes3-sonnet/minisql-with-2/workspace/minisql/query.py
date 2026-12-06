"""SELECT execution."""
from .errors import ExecutionError
from .expr import Ctx, Scope, compile_expr, contains_aggregate, is_num, truthy


def _lookup(catalog, name):
    t = catalog.get(name.lower())
    if t is None:
        raise ExecutionError("no such table: %s" % name)
    return t


def run_select(catalog, q):
    """Run a parsed SELECT; returns (column names, rows)."""
    scope = Scope()
    tables = []
    if q["from"]:
        name, alias = q["from"]
        t = _lookup(catalog, name)
        tables.append(t)
        scope.add(alias if alias is not None else t.name, t)
        for _, (jname, jalias), _on in q["joins"]:
            jt = _lookup(catalog, jname)
            tables.append(jt)
            scope.add(jalias if jalias is not None else jt.name, jt)
    # joins: compile ON against the tables up to and including the joined one
    on_fns = [compile_expr(on, Ctx(scope.limited(k + 2))) for k, (_, _, on) in enumerate(q["joins"])]
    row_ctx = Ctx(scope)
    where = compile_expr(q["where"], row_ctx) if q["where"] is not None else None

    # expand select items
    items = []  # (node, output name, explicit alias or None)
    for it in q["items"]:
        if it[0] == "star":
            if not scope.entries:
                raise ExecutionError("no tables specified")
            for _, _, t, off in scope.entries:
                for i, c in enumerate(t.columns):
                    items.append((("colidx", off + i), c.name, None))
        elif it[0] == "qstar":
            ent = [e for e in scope.entries if e[0] == it[1].lower()]
            if not ent:
                raise ExecutionError("no such table: %s" % it[1])
            _, _, t, off = ent[0]
            for i, c in enumerate(t.columns):
                items.append((("colidx", off + i), c.name, None))
        else:
            _, node, alias, text = it
            if alias is not None:
                name = alias
            elif node[0] == "col":
                name = _declared(scope, node)
            else:
                name = text
            items.append((node, name, alias))

    group_nodes = q["group"]
    is_agg = bool(group_nodes) or q["having"] is not None or any(
        contains_aggregate(n) for n, _, _ in items) or any(contains_aggregate(e) for e, _ in q["order"])
    if is_agg:
        group_cols = set()
        for g in group_nodes:
            if g[0] == "col":
                group_cols.add(scope.resolve(g[1], g[2]))
        octx = Ctx(scope, group_cols)
    else:
        octx = row_ctx
    group_fns = [compile_expr(g, row_ctx) for g in group_nodes]
    having = compile_expr(q["having"], octx) if q["having"] is not None else None
    out_fns = [compile_expr(n, octx) for n, _, _ in items]

    # ORDER BY
    order = []  # (kind, payload, desc): ('out', index) or ('expr', fn)
    for e, desc in q["order"]:
        if e[0] == "lit" and type(e[1]) is int:
            if not 1 <= e[1] <= len(items):
                raise ExecutionError("ORDER BY position %d out of range" % e[1])
            order.append(("out", e[1] - 1, desc))
            continue
        if e[0] == "col" and e[1] is None:
            hit = [i for i, (_, _, al) in enumerate(items) if al is not None and al.lower() == e[2].lower()]
            if hit:
                order.append(("out", hit[0], desc))
                continue
        order.append(("expr", compile_expr(e, octx), desc))

    # --- execution ---
    rows = [()]
    if tables:
        rows = [tuple(r) for r in tables[0].rows]
        for (kind, _, _), fn, jt in zip(q["joins"], on_fns, tables[1:]):
            new = []
            pad = (None,) * len(jt.columns)
            for left in rows:
                matched = False
                for r in jt.rows:
                    combined = left + r
                    if truthy(fn(combined)):
                        new.append(combined)
                        matched = True
                if kind == "left" and not matched:
                    new.append(left + pad)
            rows = new
    if where is not None:
        rows = [r for r in rows if truthy(where(r))]

    if is_agg:
        if group_fns:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(f(r) for f in group_fns), []).append(r)
            envs = list(groups.values())
        else:
            envs = [rows]
        if having is not None:
            envs = [g for g in envs if truthy(having(g))]
    else:
        envs = rows

    produced = [(tuple(f(env) for f in out_fns), env) for env in envs]
    if q["distinct"]:
        seen, uniq = set(), []
        for out, env in produced:
            if out not in seen:
                seen.add(out)
                uniq.append((out, env))
        produced = uniq

    if order:
        keyed = []
        for out, env in produced:
            keys = [out[p] if k == "out" else p(env) for k, p, _ in order]
            keyed.append((out, keys))
        for pos in range(len(order)):
            vals = [kk[1][pos] for kk in keyed if kk[1][pos] is not None]
            if any(is_num(v) for v in vals) and any(type(v) is str for v in vals):
                raise ExecutionError("ORDER BY keys mix numbers and text")
        for pos in range(len(order) - 1, -1, -1):
            keyed.sort(key=lambda kk, pos=pos: (0,) if kk[1][pos] is None else (1, kk[1][pos]),
                       reverse=order[pos][2])
        result = [kk[0] for kk in keyed]
    else:
        result = [out for out, _ in produced]

    if q["offset"]:
        result = result[q["offset"]:]
    if q["limit"] is not None:
        result = result[:q["limit"]]
    return [n for _, n, _ in items], result


def _declared(scope, node):
    """Declared column name for a plain column reference."""
    return _decl_name(scope, scope.resolve(node[1], node[2]))


def _decl_name(scope, idx):
    for _, _, t, off in scope.entries:
        if off <= idx < off + len(t.columns):
            return t.columns[idx - off].name
    raise ExecutionError("bad column")  # pragma: no cover
