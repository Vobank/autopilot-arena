"""SELECT execution."""
from .errors import ExecutionError
from .evaluator import Compiler, Scope, contains_aggregate, truth


def _passes(value):
    return truth(value) is True


def _sort_key(v):
    return (0, 0) if v is None else (1, v)


def _sort(entries, keys, desc):
    if len({isinstance(k, str) for k in keys if k is not None}) > 1:
        raise ExecutionError("cannot compare numbers and text in ORDER BY")
    order = sorted(range(len(entries)), key=lambda i: _sort_key(keys[i]), reverse=desc)
    return [entries[i] for i in order]


def _expand_items(st, scope):
    """Return (node, output name, explicit alias or None) per output column; stars become ('idx', i)."""
    out = []
    for item in st.items:
        if item.star:
            tables = scope.tables
            if item.qual is not None:
                tables = [t for t in tables if t[1] == item.qual.lower()]
                if not tables:
                    raise ExecutionError(f"no such table: {item.qual}")
            elif not tables:
                raise ExecutionError("no tables specified")
            for _, _, offset, width in tables:
                out.extend((("idx", i), scope.declared(i), None)
                           for i in range(offset, offset + width))
        elif item.alias is not None:
            out.append((item.node, item.alias, item.alias))
        elif item.node[0] == "col":
            out.append((item.node, scope.declared(scope.resolve(item.node[1], item.node[2])), None))
        else:
            out.append((item.node, item.text, None))
    return out


def _plan_from(tables, st, scope):
    """Resolve FROM tables and compile ON conditions; returns [(table, join kind, on fn)]."""
    plan, seen = [], set()
    for ref in st.froms:
        table = tables.get(ref.name.lower())
        if table is None:
            raise ExecutionError(f"no such table: {ref.name}")
        qual = ref.alias or ref.name
        if qual.lower() in seen:
            raise ExecutionError(f"table name specified more than once: {qual}")
        seen.add(qual.lower())
        scope.add_table(qual, table)
        on = Compiler(scope).compile(ref.on) if ref.on is not None else None
        plan.append((table, ref.join, on))
    return plan


def _join(plan):
    rows = [()]
    for table, kind, on in plan:
        if kind is None:
            rows = list(table.rows)
            continue
        pad = (None,) * len(table.columns)
        joined = []
        for left in rows:
            matched = False
            for right in table.rows:
                combined = left + right
                if _passes(on(combined)):
                    joined.append(combined)
                    matched = True
            if not matched and kind == "left":
                joined.append(left + pad)
        rows = joined
    return rows


def run_select(tables, st):
    """Returns (rows, column names)."""
    scope = Scope()
    plan = _plan_from(tables, st, scope)
    row_compiler = Compiler(scope)
    items = _expand_items(st, scope)
    where = row_compiler.compile(st.where) if st.where is not None else None

    nodes = [n for n, _, _ in items]
    aggregate = bool(st.group) or st.having is not None or any(
        contains_aggregate(n) for n in nodes) or any(contains_aggregate(e) for e, _ in st.order)

    group_fns = [row_compiler.compile(g) for g in st.group]
    if aggregate:
        group_cols = {scope.resolve(g[1], g[2]) for g in st.group if g[0] == "col"}
        comp = Compiler(scope, group_cols)
    else:
        comp = row_compiler
    out_fns = [comp.compile(n) for n in nodes]
    having = comp.compile(st.having) if st.having is not None else None

    aliases = {}
    for pos, (_, _, alias) in enumerate(items):
        if alias is not None:
            aliases.setdefault(alias.lower(), pos)

    order = []  # (key function over (out, src), desc)
    for expr, desc in st.order:
        if expr[0] == "lit" and type(expr[1]) is int:
            k = expr[1]
            if not 1 <= k <= len(items):
                raise ExecutionError(f"ORDER BY position {k} out of range")
            order.append(((lambda k: lambda out, src: out[k - 1])(k), desc))
        elif expr[0] == "col" and expr[1] is None and expr[2].lower() in aliases:
            k = aliases[expr[2].lower()]
            order.append(((lambda k: lambda out, src: out[k])(k), desc))
        else:
            f = comp.compile(expr)
            order.append(((lambda f: lambda out, src: f(src))(f), desc))

    rows = _join(plan) if plan else [()]
    if where is not None:
        rows = [r for r in rows if _passes(where(r))]

    # grouping / output values
    entries = []  # (output tuple, source row or group)
    if aggregate:
        groups = {}
        for r in rows:
            groups.setdefault(tuple(f(r) for f in group_fns), []).append(r)
        group_list = list(groups.values())
        if not st.group:
            group_list = [rows]
        for g in group_list:
            if having is None or _passes(having(g)):
                entries.append((tuple(f(g) for f in out_fns), g))
    else:
        entries = [(tuple(f(r) for f in out_fns), r) for r in rows]

    if st.distinct:
        seen = set()
        unique = []
        for out, src in entries:
            if out not in seen:
                seen.add(out)
                unique.append((out, src))
        entries = unique

    for keyfn, desc in reversed(order):
        entries = _sort(entries, [keyfn(o, s) for o, s in entries], desc)

    result = [out for out, _ in entries]
    if st.offset:
        result = result[st.offset:]
    if st.limit is not None:
        result = result[:st.limit]
    return result, [name for _, name, _ in items]

