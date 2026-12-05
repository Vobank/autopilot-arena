"""SELECT execution."""
from .errors import ExecutionError
from .evaluator import Scope, check_grouped, contains_agg, ev, is_num, resolve, truth


def _build_scope(db, st):
    """Resolve FROM/JOIN tables; returns (scope, base table, [(table, resolved ON, is_left)])."""
    scope = Scope()
    if st["from"] is None:
        return scope, None, []
    name, alias = st["from"]
    base = db.table(name)
    scope.add(alias or name, base)
    joins = []
    for j in st["joins"]:
        name, alias = j["ref"]
        t = db.table(name)
        scope.add(alias or name, t)
        joins.append((t, resolve(j["on"], scope), j["left"]))
    return scope, base, joins


def _expand_items(st, scope):
    """Return a list of (resolved expr, column name, explicit alias or None) per output column."""
    out = []
    for it in st["items"]:
        if it["star"]:
            q = it["qual"]
            entries = [e for e in scope.entries if q is None or e[0] == q.lower()]
            if not entries:
                raise ExecutionError(f"no such table: {q}" if q else "no tables specified")
            for _, _, table, off in entries:
                for i, c in enumerate(table.columns):
                    out.append((("slot", off + i, c.name), c.name, None))
            continue
        node = resolve(it["expr"], scope, allow_agg=True)
        if it["alias"] is not None:
            name = it["alias"]
        elif node[0] == "slot":
            name = node[2]
        else:
            name = it["text"]
        out.append((node, name, it["alias"]))
    return out


def _resolve_order(st, scope, outputs):
    """Each ORDER BY item becomes (('out', index) | ('expr', node), desc)."""
    specs = []
    for e, desc in st["order"]:
        if e[0] == "lit" and type(e[1]) is int:
            if not 1 <= e[1] <= len(outputs):
                raise ExecutionError(f"ORDER BY position {e[1]} out of range")
            specs.append((("out", e[1] - 1), desc))
            continue
        if e[0] == "col" and e[1] is None:
            idx = next((i for i, o in enumerate(outputs) if o[2] is not None and o[2].lower() == e[2].lower()), None)
            if idx is not None:
                specs.append((("out", idx), desc))
                continue
        specs.append((("expr", resolve(e, scope, allow_agg=True)), desc))
    return specs


def _source_rows(db, base, joins, where):
    if base is None:
        rows = [()]
    else:
        rows = base.rows
    for table, on, is_left in joins:
        new = []
        pad = (None,) * len(table.columns)
        for left in rows:
            matched = False
            for right in table.rows:
                combined = left + right
                if truth(ev(on, combined, None)):
                    new.append(combined)
                    matched = True
            if is_left and not matched:
                new.append(left + pad)
        rows = new
    if where is not None:
        rows = [r for r in rows if truth(ev(where, r, None))]
    return rows


def _check_mixed(keys):
    kinds = {("n" if is_num(k) else "s") for k in keys if k is not None}
    if len(kinds) > 1:
        raise ExecutionError("cannot order numbers and text together")


def run_select(db, st):
    """Execute a parsed SELECT; returns (rows, column names)."""
    scope, base, joins = _build_scope(db, st)
    outputs = _expand_items(st, scope)
    where = resolve(st["where"], scope) if st["where"] is not None else None
    group = [resolve(g, scope) for g in st["group"]]
    having = resolve(st["having"], scope, allow_agg=True) if st["having"] is not None else None
    order = _resolve_order(st, scope, outputs)

    exprs = [o[0] for o in outputs] + [s[0][1] for s in order if s[0][0] == "expr"]
    if having is not None:
        exprs.append(having)
    is_agg = bool(group) or having is not None or any(contains_agg(e) for e in exprs)
    if is_agg:
        group_slots = {g[1] for g in group if g[0] == "slot"}
        for e in exprs:
            check_grouped(e, group_slots)

    rows = _source_rows(db, base, joins, where)
    if is_agg:
        if group:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(ev(g, r, None) for g in group), []).append(r)
            units = [(rs[0], rs) for rs in groups.values()]
        else:
            units = [(rows[0] if rows else None, rows)]
        if having is not None:
            units = [(r, rs) for r, rs in units if truth(ev(having, r, rs))]
    else:
        units = [(r, None) for r in rows]

    entries = []
    seen = set()
    for r, rs in units:
        out = tuple(ev(o[0], r, rs) for o in outputs)
        if st["distinct"]:
            if out in seen:
                continue
            seen.add(out)
        keys = [out[s[0][1]] if s[0][0] == "out" else ev(s[0][1], r, rs) for s in order]
        entries.append((out, keys))

    for pos in range(len(order) - 1, -1, -1):
        _check_mixed([e[1][pos] for e in entries])
        entries.sort(key=lambda e, p=pos: (e[1][p] is not None, e[1][p] if e[1][p] is not None else 0),
                     reverse=order[pos][1])
    result = [e[0] for e in entries]
    start = st["offset"] or 0
    end = None if st["limit"] is None else start + st["limit"]
    return result[start:end], [o[1] for o in outputs]
