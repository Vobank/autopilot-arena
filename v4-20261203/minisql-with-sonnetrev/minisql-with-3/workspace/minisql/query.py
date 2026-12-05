"""SELECT execution: name resolution, joins, grouping, DISTINCT, ORDER BY, LIMIT."""
from .errors import ExecutionError
from .expr import Compiler, Scope, contains_aggregate, keep


def _build_scope(tables, stmt):
    sources, offset, seen = [], 0, set()
    for s in stmt.sources:
        table = tables.get(s.name.lower())
        if table is None:
            raise ExecutionError(f"no such table: {s.name}")
        qual = (s.alias or s.name).lower()
        if qual in seen:
            raise ExecutionError(f"table name used twice in FROM: {s.alias or s.name}")
        seen.add(qual)
        sources.append((qual, table, offset))
        offset += len(table.columns)
    return sources


def _expand_items(stmt, scope):
    """Return output specs [(name, node, explicit_alias)] with ``*`` expanded."""
    out = []
    for item in stmt.items:
        if item[0] == "expr":
            _, node, alias, text = item
            if alias is not None:
                name = alias
            elif node[0] == "col":
                name = scope.columns[scope.resolve(node[1], node[2], node[3])].name
            else:
                name = text
            out.append((name, node, alias))
            continue
        if not scope.sources:
            raise ExecutionError("no tables specified")
        matched = False
        for qual, table, offset in scope.sources:
            if item[0] == "qstar" and qual != item[1].lower():
                continue
            matched = True
            for i, col in enumerate(table.columns):
                out.append((col.name, ("colidx", offset + i), None))
        if not matched:
            raise ExecutionError(f"no such table: {item[1]}")
    return out


def _joined_rows(tables, stmt, scope, compiled_on):
    if not stmt.sources:
        return [()]
    rows = list(scope.sources[0][1].rows)
    for i in range(1, len(stmt.sources)):
        right = scope.sources[i][1]
        on, left_join = compiled_on[i], stmt.sources[i].join == "left"
        nulls = (None,) * len(right.columns)
        joined = []
        for l in rows:
            matched = False
            for r in right.rows:
                row = l + r
                if keep(on(row, None)):
                    matched = True
                    joined.append(row)
            if left_join and not matched:
                joined.append(l + nulls)
        rows = joined
    return rows


def _sort_key(value):
    return (0,) if value is None else (1, value)


def run_select(tables, stmt):
    """Execute a SELECT; returns (column_names, list_of_tuples)."""
    sources = _build_scope(tables, stmt)
    scope = Scope(sources)
    outputs = _expand_items(stmt, scope)

    is_agg = bool(stmt.group) or stmt.having is not None or any(
        contains_aggregate(n) for _, n, _ in outputs) or any(
        contains_aggregate(n) for n, _ in stmt.order)

    row_compiler = Compiler(scope)
    compiled_on = [None] + [
        Compiler(Scope(sources[:i + 1])).compile(s.on) for i, s in enumerate(stmt.sources) if i
    ]
    where = row_compiler.compile(stmt.where) if stmt.where is not None else None
    group_fns = [row_compiler.compile(g) for g in stmt.group]

    if is_agg:
        group_cols = {scope.resolve(g[1], g[2], g[3]) for g in stmt.group if g[0] == "col"}
        comp = Compiler(scope, allow_agg=True, group_cols=group_cols)
    else:
        comp = row_compiler
    out_fns = [comp.compile(n) for _, n, _ in outputs]
    having = comp.compile(stmt.having) if stmt.having is not None else None

    # ORDER BY: (output position | compiled expr, desc)
    order = []
    aliases = {}
    for pos, (_, _, alias) in enumerate(outputs):
        if alias is not None:
            aliases.setdefault(alias.lower(), pos)
    for node, desc in stmt.order:
        if node[0] == "lit" and type(node[1]) is int:
            if not 1 <= node[1] <= len(outputs):
                raise ExecutionError(f"ORDER BY position {node[1]} out of range")
            order.append((node[1] - 1, None, desc))
        elif node[0] == "col" and node[1] is None and node[2].lower() in aliases:
            order.append((aliases[node[2].lower()], None, desc))
        else:
            order.append((None, comp.compile(node), desc))

    # --- execution ---
    rows = _joined_rows(tables, stmt, scope, compiled_on)
    if where is not None:
        rows = [r for r in rows if keep(where(r, None))]
    if is_agg:
        if stmt.group:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(f(r, None) for f in group_fns), []).append(r)
            entries = list(groups.values())
        else:
            entries = [rows]
        entries = [(g[0] if g else None, g) for g in entries]
        if having is not None:
            entries = [e for e in entries if keep(having(*e))]
    else:
        entries = [(r, None) for r in rows]

    results = [(tuple(f(r, g) for f in out_fns), r, g) for r, g in entries]
    if stmt.distinct:
        seen, unique = set(), []
        for item in results:
            if item[0] not in seen:
                seen.add(item[0])
                unique.append(item)
        results = unique

    if order:
        keyed = []
        for out, r, g in results:
            keys = [out[pos] if pos is not None else fn(r, g) for pos, fn, _ in order]
            keyed.append((out, keys))
        for k in range(len(order)):
            kinds = {isinstance(ks[k], str) for _, ks in keyed if ks[k] is not None}
            if len(kinds) > 1:
                raise ExecutionError("ORDER BY key mixes numbers and text")
        for k in range(len(order) - 1, -1, -1):
            keyed.sort(key=lambda it, k=k: _sort_key(it[1][k]), reverse=order[k][2])
        final = [out for out, _ in keyed]
    else:
        final = [out for out, _, _ in results]

    start = stmt.offset or 0
    end = None if stmt.limit is None else start + stmt.limit
    return [name for name, _, _ in outputs], final[start:end]
