"""Expression compiler: resolves names up front and returns closures evaluated per row/group."""

import math

from .errors import ExecutionError
from .schema import type_name

AGGREGATES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
SCALARS = {"UPPER": 1, "LOWER": 1, "LENGTH": 1, "ABS": 1, "TYPEOF": 1, "COALESCE": None}
_UPPER = {c: c - 32 for c in range(97, 123)}
_LOWER = {c: c + 32 for c in range(65, 91)}


def is_num(v):
    return isinstance(v, (int, float))


def walk(node):
    """Yield every expression node under (and including) ``node``."""
    yield node
    for child in node[1:]:
        if isinstance(child, tuple):
            yield from walk(child)
        elif isinstance(child, list):
            for c in child:
                yield from walk(c)


def has_aggregate(node):
    return any(n[0] == "func" and n[1].upper() in AGGREGATES for n in walk(node))


def truth(v):
    """WHERE/ON/HAVING condition: True only for a nonzero number."""
    if v is None:
        return False
    if isinstance(v, str):
        raise ExecutionError("condition must be a number, got TEXT")
    return v != 0


def _logic_operand(v):
    if isinstance(v, str):
        raise ExecutionError("logical operand must be a number or NULL, got TEXT")
    return None if v is None else v != 0


def and3(a, b):
    a, b = _logic_operand(a), _logic_operand(b)
    if a is False or b is False:
        return 0
    return None if a is None or b is None else 1


def or3(a, b):
    a, b = _logic_operand(a), _logic_operand(b)
    if a is True or b is True:
        return 1
    return None if a is None or b is None else 0


def not3(a):
    a = _logic_operand(a)
    return None if a is None else int(not a)


def _order(a, b):
    """Three-way compare of two non-NULL values of compatible type."""
    if isinstance(a, str) != isinstance(b, str):
        raise ExecutionError("cannot compare TEXT with a number")
    return (a > b) - (a < b)


_CMP_TEST = {"=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
             "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0}


def compare(op, a, b):
    if a is None or b is None:
        return None
    return int(_CMP_TEST[op](_order(a, b)))


def _need_nums(a, b):
    if isinstance(a, str) or isinstance(b, str):
        raise ExecutionError("arithmetic on TEXT")


def arith(op, a, b):
    _need_nums(a, b)
    if a is None or b is None:
        return None
    both_int = isinstance(a, int) and isinstance(b, int)
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if b == 0:
        return None
    if both_int:
        q, r = divmod(abs(a), abs(b))
        if op == "/":
            return q if (a < 0) == (b < 0) else -q
        return -r if a < 0 else r
    return a / b if op == "/" else math.fmod(a, b)


def concat(a, b):
    for v in (a, b):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("|| requires TEXT operands")
    return None if a is None or b is None else a + b


def _like_match(text, pat):
    """Linear-time wildcard match: % = any sequence, _ = any one character."""
    t = q = 0
    star = mark = -1
    while t < len(text):
        if q < len(pat) and pat[q] != "%" and (pat[q] == "_" or pat[q] == text[t]):
            t += 1
            q += 1
        elif q < len(pat) and pat[q] == "%":
            star, mark = q, t
            q += 1
        elif star >= 0:
            mark += 1
            t, q = mark, star + 1
        else:
            return False
    return pat[q:].strip("%") == ""


def like(a, p):
    for v in (a, p):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("LIKE requires TEXT operands")
    if a is None or p is None:
        return None
    return int(_like_match(a, p))


def _scalar(name, args):
    if name == "TYPEOF":
        t = type_name(args[0])
        return "null" if t is None else t.lower()
    if name == "COALESCE":
        return next((v for v in args if v is not None), None)
    v = args[0]
    if v is None:
        return None
    if name == "ABS":
        if isinstance(v, str):
            raise ExecutionError("ABS requires a number")
        return abs(v)
    if not isinstance(v, str):
        raise ExecutionError(f"{name} requires TEXT")
    if name == "LENGTH":
        return len(v)
    return v.translate(_UPPER if name == "UPPER" else _LOWER)


def _aggregate(name, vals):
    """``vals`` are the per-row argument values (or None-filled rows for COUNT(*))."""
    vals = [v for v in vals if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("MIN", "MAX"):
        if len({isinstance(v, str) for v in vals}) > 1:
            raise ExecutionError(f"{name} of mixed TEXT and numbers")
        return min(vals) if name == "MIN" else max(vals)
    if any(isinstance(v, str) for v in vals):
        raise ExecutionError(f"{name} requires numbers")
    if all(isinstance(v, int) for v in vals):
        total = sum(vals)
    else:
        total = 0.0
        for v in vals:
            total += v
    return total if name == "SUM" else total / len(vals)


class Scope:
    """Ordered FROM sources: (qualifier, Table) with flat-row offsets."""

    def __init__(self, sources=()):
        self.sources = []  # (qual_lower, table, offset)
        self.width = 0
        for qual, table in sources:
            self.add(qual, table)

    def add(self, qual, table):
        self.sources.append((qual.lower(), table, self.width))
        self.width += len(table.columns)

    def resolve(self, qual, name):
        """Flat index of a column reference; raises as the spec requires."""
        shown = name if qual is None else f"{qual}.{name}"
        low = name.lower()
        hits = []
        for q, table, off in self.sources:
            if qual is None or q == qual.lower():
                if low in table.index:
                    hits.append(off + table.index[low])
        if not hits:
            raise ExecutionError(f"no such column: {shown}")
        if len(hits) > 1:
            raise ExecutionError(f"ambiguous column name: {shown}")
        return hits[0]

    def column_at(self, idx):
        for _, table, off in self.sources:
            if off <= idx < off + len(table.columns):
                return table.columns[idx - off]


class Compiler:
    """Compiles expression nodes. With ``group_cols`` (a set of flat indexes) the compiler is in
    aggregate mode: closures take a list of rows and aggregates are allowed; otherwise they take a row."""

    def __init__(self, scope, group_cols=None):
        self.scope = scope
        self.group_cols = group_cols

    def compile(self, node, in_agg=False):
        kind = node[0]
        c = lambda n: self.compile(n, in_agg)  # noqa: E731
        if kind == "lit":
            v = node[1]
            return lambda env: v
        if kind in ("col", "idx"):
            idx = self.scope.resolve(node[1], node[2]) if kind == "col" else node[1]
            if self.group_cols is not None and not in_agg:
                if idx not in self.group_cols:
                    name = self.scope.column_at(idx).name
                    raise ExecutionError(f"column {name} must appear in GROUP BY or inside an aggregate")
                return lambda g: g[0][idx]
            return lambda r: r[idx]
        if kind == "un":
            f, op = c(node[2]), node[1]

            def unary(env):
                v = f(env)
                if isinstance(v, str):
                    raise ExecutionError("unary operator on TEXT")
                return -v if op == "-" and v is not None else v
            return unary
        if kind == "not":
            f = c(node[1])
            return lambda env: not3(f(env))
        if kind == "bin":
            return self._binary(node, c)
        if kind == "isnull":
            f, neg = c(node[1]), node[2]
            return lambda env: int((f(env) is None) != neg)
        if kind == "in":
            return self._in(node, c)
        if kind == "between":
            x, lo, hi, neg = c(node[1]), c(node[2]), c(node[3]), node[4]

            def between(env):
                v = x(env)
                r = and3(compare(">=", v, lo(env)), compare("<=", v, hi(env)))
                return not3(r) if neg else r
            return between
        if kind == "like":
            x, p, neg = c(node[1]), c(node[2]), node[3]

            def like_fn(env):
                r = like(x(env), p(env))
                return r if r is None or not neg else 1 - r
            return like_fn
        if kind == "func":
            return self._func(node, in_agg)
        raise AssertionError(kind)

    def _binary(self, node, c):
        op, a, b = node[1], c(node[2]), c(node[3])
        if op == "AND":
            return lambda env: and3(a(env), b(env))
        if op == "OR":
            return lambda env: or3(a(env), b(env))
        if op == "||":
            return lambda env: concat(a(env), b(env))
        if op in "+-*/%":
            return lambda env: arith(op, a(env), b(env))
        return lambda env: compare(op, a(env), b(env))

    def _in(self, node, c):
        x, items, neg = c(node[1]), [c(i) for i in node[2]], node[3]

        def in_fn(env):
            v = x(env)
            vals = [i(env) for i in items]
            if v is None:
                return None
            found = saw_null = False
            for e in vals:
                r = compare("=", v, e)
                if r is None:
                    saw_null = True
                elif r:
                    found = True
            res = 1 if found else None if saw_null else 0
            return not3(res) if neg else res
        return in_fn

    def _func(self, node, in_agg):
        _, written, args, star = node
        name = written.upper()
        if name in AGGREGATES:
            if self.group_cols is None or in_agg:
                raise ExecutionError(f"misuse of aggregate function {name}")
            if star and name != "COUNT" or (not star and len(args) != 1):
                raise ExecutionError(f"wrong number of arguments to {name}")
            if star:
                return lambda g: len(g)
            f = self.compile(args[0], True)
            return lambda g: _aggregate(name, [f(r) for r in g])
        if name not in SCALARS:
            raise ExecutionError(f"no such function: {written}")
        want = SCALARS[name]
        if star or (len(args) != want if want else not args):
            raise ExecutionError(f"wrong number of arguments to {name}")
        fs = [self.compile(a, in_agg) for a in args]
        return lambda env: _scalar(name, [f(env) for f in fs])
