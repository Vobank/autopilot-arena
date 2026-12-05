"""Name resolution and compilation of expression trees into Python closures."""
from . import values as V
from .errors import ExecutionError
from .parser import AGGREGATES


class Scope:
    """The tables visible to an expression; rows are the concatenation of table rows."""

    def __init__(self):
        self.entries = []      # (lower qualifier, table, offset)
        self.columns = []      # flat list of Column
        self.group_cols = set()

    def add(self, qualifier, table):
        key = qualifier.lower()
        if any(e[0] == key for e in self.entries):
            raise ExecutionError(f"table name specified more than once: {qualifier}")
        self.entries.append((key, table, len(self.columns)))
        self.columns.extend(table.columns)

    def resolve(self, qualifier, name):
        lname = name.lower()
        found = []
        for key, table, offset in self.entries:
            if qualifier is not None and key != qualifier.lower():
                continue
            if lname in table.index:
                found.append(offset + table.index[lname])
        shown = name if qualifier is None else f"{qualifier}.{name}"
        if not found:
            raise ExecutionError(f"no such column: {shown}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {shown}")
        return found[0]


def compile_expr(node, scope, mode="row"):
    """Return ``f(env)``. mode 'row': env is a row; 'group': env is a list of rows (aggregate
    query); 'inner': inside an aggregate argument (row env, aggregates forbidden)."""
    tag = node[0]
    if tag == "lit":
        v = node[1]
        return lambda e: v
    if tag in ("col", "idx"):
        i = scope.resolve(node[1], node[2]) if tag == "col" else node[1]
        if mode == "group":
            if i not in scope.group_cols:
                raise ExecutionError(
                    f"column {scope.columns[i].name} must appear in GROUP BY or an aggregate")
            return lambda g: g[0][i]
        return lambda r: r[i]
    if tag == "func":
        return _compile_func(node, scope, mode)

    def sub(n):
        return compile_expr(n, scope, mode)

    if tag in ("neg", "pos", "not"):
        a, fn = sub(node[1]), {"neg": V.negate, "pos": V.plus, "not": V.logic_not}[tag]
        return lambda e: fn(a(e))
    if tag == "bin":
        op, a, b = node[1], sub(node[2]), sub(node[3])
        if op in V.BINARY:
            fn = V.BINARY[op]
            return lambda e: fn(a(e), b(e))
        return lambda e: V.compare(op, a(e), b(e))
    if tag in ("and", "or"):
        a, b = sub(node[1]), sub(node[2])
        fn = V.logic_and if tag == "and" else V.logic_or
        return lambda e: fn(a(e), b(e))
    if tag == "isnull":
        a, neg = sub(node[1]), node[2]
        return lambda e: int((a(e) is None) != neg)
    if tag == "in":
        a, items, neg = sub(node[1]), [sub(n) for n in node[2]], node[3]

        def run_in(e):
            r = V.in_list(a(e), [f(e) for f in items])
            return V.logic_not(r) if neg else r
        return run_in
    if tag == "between":
        a, lo, hi, neg = sub(node[1]), sub(node[2]), sub(node[3]), node[4]

        def run_between(e):
            x, low, high = a(e), lo(e), hi(e)
            r = V.logic_and(V.compare(">=", x, low), V.compare("<=", x, high))
            return V.logic_not(r) if neg else r
        return run_between
    if tag == "like":
        a, p, neg = sub(node[1]), sub(node[2]), node[3]

        def run_like(e):
            r = V.like(a(e), p(e))
            return V.logic_not(r) if neg else r
        return run_like
    raise AssertionError(f"unknown node {tag}")


def _compile_func(node, scope, mode):
    _, name, args, star = node
    up = name.upper()
    if up in AGGREGATES:
        if mode != "group":
            raise ExecutionError(f"misuse of aggregate function {up}")
        if star:
            if up != "COUNT" or args:
                raise ExecutionError(f"wrong number of arguments to {up}")
            return len
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {up}")
        arg = compile_expr(args[0], scope, "inner")
        impl = V.AGGREGATE_FUNCS[up]

        def run_agg(g):
            return impl([v for v in (arg(r) for r in g) if v is not None])
        return run_agg
    if up not in V.SCALARS:
        raise ExecutionError(f"no such function: {name}")
    lo, hi, impl = V.SCALARS[up]
    if star or len(args) < lo or (hi is not None and len(args) > hi):
        raise ExecutionError(f"wrong number of arguments to {up}")
    fs = [compile_expr(a, scope, mode) for a in args]
    return lambda e: impl([f(e) for f in fs])
