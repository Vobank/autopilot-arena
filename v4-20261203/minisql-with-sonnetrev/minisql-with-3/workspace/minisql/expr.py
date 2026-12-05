"""Expression compiler: resolves names up front, then yields closures ``f(row, group)``.

``row`` is the (combined) source row tuple; ``group`` is the list of rows of the current
group in aggregate queries, else ``None``.
"""
import math

from .errors import ExecutionError
from .model import type_name

AGGREGATES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
_UPPER = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def walk(node):
    """Yield an expression node and all of its descendants."""
    yield node
    for x in node[1:]:
        if isinstance(x, tuple):
            yield from walk(x)
        elif isinstance(x, list):
            for y in x:
                yield from walk(y)


def contains_aggregate(node):
    return any(n[0] == "func" and n[1].upper() in AGGREGATES for n in walk(node))


def is_number(v):
    return isinstance(v, (int, float))


class Scope:
    """Name resolution over FROM sources: list of (qualifier_lower, Table, offset)."""

    def __init__(self, sources):
        self.sources = sources
        self.columns = [c for _, t, _ in sources for c in t.columns]

    def resolve(self, qual, name, written):
        lname = name.lower()
        if qual is not None:
            for q, table, offset in self.sources:
                if q == qual.lower():
                    if lname in table.index:
                        return offset + table.index[lname]
                    break
            raise ExecutionError(f"no such column: {written}")
        found = [offset + table.index[lname] for _, table, offset in self.sources
                 if lname in table.index]
        if not found:
            raise ExecutionError(f"no such column: {written}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {written}")
        return found[0]


# -- value semantics --------------------------------------------------------
def truth(v):
    """Three-valued truth of an AND/OR/NOT operand: True, False or None."""
    if v is None:
        return None
    if isinstance(v, str):
        raise ExecutionError("TEXT value used as a boolean")
    return v != 0


def keep(v):
    """WHERE/ON/HAVING: only a nonzero number keeps the row."""
    if v is None:
        return False
    if isinstance(v, str):
        raise ExecutionError("TEXT value used as a condition")
    return v != 0


def compare(a, b):
    if a is None or b is None:
        return None
    if isinstance(a, str) != isinstance(b, str):
        raise ExecutionError("cannot compare a number with text")
    return (a > b) - (a < b)


_CMP = {
    "=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
    "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0,
}


def _numbers(a, b):
    if not (is_number(a) and is_number(b)):
        raise ExecutionError("arithmetic needs numbers")


def _arith(op):
    def run(a, b):
        if a is None or b is None:
            return None
        _numbers(a, b)
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if b == 0:
            return None
        both_int = isinstance(a, int) and isinstance(b, int)
        if op == "/":
            if both_int:
                q = abs(a) // abs(b)
                return q if (a < 0) == (b < 0) else -q
            return float(a) / float(b)
        if both_int:
            r = abs(a) % abs(b)
            return -r if a < 0 else r
        return math.fmod(float(a), float(b))
    return run


def _concat(a, b):
    if a is None or b is None:
        return None
    if not (isinstance(a, str) and isinstance(b, str)):
        raise ExecutionError("|| needs TEXT operands")
    return a + b


def _like_match(s, p):
    """Linear-backtracking LIKE matcher: ``%`` any sequence, ``_`` one character."""
    i = j = 0
    star = mark = -1
    while i < len(s):
        if j < len(p) and p[j] == "%":
            star, mark = j, i
            j += 1
        elif j < len(p) and (p[j] == "_" or p[j] == s[i]):
            i += 1
            j += 1
        elif star >= 0:
            mark += 1
            i, j = mark, star + 1
        else:
            return False
    while j < len(p) and p[j] == "%":
        j += 1
    return j == len(p)


def _like(s, p):
    if s is None or p is None:
        return None
    if not (isinstance(s, str) and isinstance(p, str)):
        raise ExecutionError("LIKE needs TEXT operands")
    return 1 if _like_match(s, p) else 0


def _bool(v):
    return None if v is None else (1 if v else 0)


def _negate(v):
    return None if v is None else 1 - v


def _and(a, b):
    a, b = truth(a), truth(b)
    if a is False or b is False:
        return 0
    return None if a is None or b is None else 1


def _or(a, b):
    a, b = truth(a), truth(b)
    if a is True or b is True:
        return 1
    return None if a is None or b is None else 0


# -- scalar functions ---------------------------------------------------------
def _text_fn(fn):
    def run(s):
        if s is None:
            return None
        if not isinstance(s, str):
            raise ExecutionError("function needs TEXT")
        return fn(s)
    return run


def _abs(v):
    if v is None:
        return None
    if not is_number(v):
        raise ExecutionError("ABS needs a number")
    return abs(v)


def _typeof(v):
    return "null" if v is None else type_name(v).lower()


def _coalesce(*args):
    return next((a for a in args if a is not None), None)


# name -> (min_args, max_args or None, impl)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_UPPER))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_LOWER))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


def aggregate(name, arg, group):
    """Evaluate aggregate ``name`` over ``group`` rows; ``arg`` None means ``*``."""
    if arg is None:
        return len(group)
    vals = [v for v in (arg(r, None) for r in group) if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("MIN", "MAX"):
        if len({isinstance(v, str) for v in vals}) > 1:
            raise ExecutionError(f"{name} over mixed types")
        return min(vals) if name == "MIN" else max(vals)
    if not all(is_number(v) for v in vals):
        raise ExecutionError(f"{name} needs numbers")
    if all(isinstance(v, int) for v in vals):
        total = sum(vals)
    else:
        total = 0.0
        for v in vals:
            total += float(v)
    return total if name == "SUM" else total / len(vals)


class Compiler:
    """Compiles expression trees against a Scope.

    ``group_cols`` is None in row mode, or the set of column indexes allowed outside
    aggregates in aggregate mode. ``allow_agg`` says whether aggregates may appear.
    """

    def __init__(self, scope, allow_agg=False, group_cols=None):
        self.scope = scope
        self.allow_agg = allow_agg
        self.group_cols = group_cols

    def compile(self, node, in_agg=False):
        k = node[0]
        method = getattr(self, "c_" + k)
        return method(node, in_agg)

    def c_lit(self, node, in_agg):
        v = node[1]
        return lambda r, g: v

    def c_colidx(self, node, in_agg):
        idx = node[1]
        if self.group_cols is not None and not in_agg and idx not in self.group_cols:
            raise ExecutionError(
                f"column {self.scope.columns[idx].name} must appear in GROUP BY or an aggregate")
        return lambda r, g: r[idx]

    def c_col(self, node, in_agg):
        return self.c_colidx(("colidx", self.scope.resolve(node[1], node[2], node[3])), in_agg)

    def c_un(self, node, in_agg):
        op, e = node[1], self.compile(node[2], in_agg)

        def run(r, g):
            v = e(r, g)
            if v is None:
                return None
            if not is_number(v):
                raise ExecutionError("unary operator needs a number")
            return -v if op == "-" else v
        return run

    def c_bin(self, node, in_agg):
        op = node[1]
        left, right = self.compile(node[2], in_agg), self.compile(node[3], in_agg)
        if op in _CMP:
            test = _CMP[op]

            def run(r, g):
                c = compare(left(r, g), right(r, g))
                return None if c is None else (1 if test(c) else 0)
        else:
            fn = _concat if op == "||" else _arith(op)

            def run(r, g):
                return fn(left(r, g), right(r, g))
        return run

    def c_and(self, node, in_agg):
        a, b = self.compile(node[1], in_agg), self.compile(node[2], in_agg)
        return lambda r, g: _and(a(r, g), b(r, g))

    def c_or(self, node, in_agg):
        a, b = self.compile(node[1], in_agg), self.compile(node[2], in_agg)
        return lambda r, g: _or(a(r, g), b(r, g))

    def c_not(self, node, in_agg):
        e = self.compile(node[1], in_agg)

        def run(r, g):
            t = truth(e(r, g))
            return None if t is None else (0 if t else 1)
        return run

    def c_isnull(self, node, in_agg):
        e, neg = self.compile(node[1], in_agg), node[2]
        return lambda r, g: 1 if (e(r, g) is None) != neg else 0

    def c_in(self, node, in_agg):
        e = self.compile(node[1], in_agg)
        items = [self.compile(i, in_agg) for i in node[2]]
        neg = node[3]

        def run(r, g):
            x = e(r, g)
            vals = [i(r, g) for i in items]
            if x is None:
                return None
            found = saw_null = False
            for v in vals:
                c = compare(x, v)
                if c is None:
                    saw_null = True
                elif c == 0:
                    found = True
            res = 1 if found else (None if saw_null else 0)
            return _negate(res) if neg else res
        return run

    def c_between(self, node, in_agg):
        e, lo, hi = (self.compile(n, in_agg) for n in node[1:4])
        neg = node[4]

        def run(r, g):
            x, a, b = e(r, g), lo(r, g), hi(r, g)
            ca, cb = compare(x, a), compare(x, b)
            res = _and(None if ca is None else int(ca >= 0), None if cb is None else int(cb <= 0))
            return _negate(res) if neg else res
        return run

    def c_like(self, node, in_agg):
        e, p, neg = self.compile(node[1], in_agg), self.compile(node[2], in_agg), node[3]

        def run(r, g):
            res = _like(e(r, g), p(r, g))
            return _negate(res) if neg else res
        return run

    def c_func(self, node, in_agg):
        written, args, star = node[1], node[2], node[3]
        name = written.upper()
        if name in AGGREGATES:
            return self._aggregate(name, args, star, in_agg)
        spec = SCALARS.get(name)
        if spec is None:
            raise ExecutionError(f"no such function: {written}")
        lo, hi, impl = spec
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        compiled = [self.compile(a, in_agg) for a in args]
        return lambda r, g: impl(*[c(r, g) for c in compiled])

    def _aggregate(self, name, args, star, in_agg):
        if not self.allow_agg or in_agg:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if star:
            if name != "COUNT" or args:
                raise ExecutionError(f"wrong number of arguments to {name}")
            arg = None
        else:
            if len(args) != 1:
                raise ExecutionError(f"wrong number of arguments to {name}")
            arg = self.compile(args[0], in_agg=True)
        return lambda r, g: aggregate(name, arg, g)
