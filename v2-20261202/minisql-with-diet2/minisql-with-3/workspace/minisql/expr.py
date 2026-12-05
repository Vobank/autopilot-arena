"""Expression compiler: resolves names up front, returns closures over a row.

In *row* mode a compiled expression takes one flat row (a list of values).
In *group* mode it takes the list of rows of one group; aggregates fold over
that list and bare column references read the group's first row.
"""

import math
import operator

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")
_ASCII_UP = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_ASCII_LOW = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}
_CMP = {"=": operator.eq, "<>": operator.ne, "<": operator.lt,
        "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def type_name(v):
    """Lower-case SQL type name of a value."""
    if v is None:
        return "null"
    if isinstance(v, str):
        return "text"
    return "integer" if isinstance(v, int) else "real"


def has_aggregate(e):
    """True if the expression tree contains an aggregate call."""
    stack = [e]
    while stack:
        node = stack.pop()
        if isinstance(node, tuple):
            if node and node[0] == "func" and node[1].upper() in AGGREGATES:
                return True
            stack.extend(node)
        elif isinstance(node, list):
            stack.extend(node)
    return False


def truth(v):
    """Three-valued truth: None, True or False. Text is an error."""
    if v is None:
        return None
    if isinstance(v, str):
        raise ExecutionError("expected a number or NULL, got text")
    return v != 0


def is_true(v):
    """WHERE/ON/HAVING condition: only TRUE keeps a row."""
    return truth(v) is True


def _from_bool(b):
    return None if b is None else int(b)


def _need_nums(*vals):
    for v in vals:
        if isinstance(v, str):
            raise ExecutionError("arithmetic needs numbers, got text")


def _nonan(v):
    return None if v != v else v


def _arith(op, x, y):
    _need_nums(x, y)
    if x is None or y is None:
        return None
    both_int = isinstance(x, int) and isinstance(y, int)
    if op == "+":
        return x + y if both_int else _nonan(float(x) + float(y))
    if op == "-":
        return x - y if both_int else _nonan(float(x) - float(y))
    if op == "*":
        return x * y if both_int else _nonan(float(x) * float(y))
    if y == 0:
        return None
    if op == "/":
        if both_int:
            q = abs(x) // abs(y)
            return q if (x < 0) == (y < 0) else -q
        return _nonan(float(x) / float(y))
    if both_int:  # "%"
        r = abs(x) % abs(y)
        return -r if x < 0 else r
    try:
        return math.fmod(x, y)
    except ValueError:
        return None


def _concat(x, y):
    for v in (x, y):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("|| needs text operands")
    return None if x is None or y is None else x + y


def _compare(op, x, y):
    if x is None or y is None:
        return None
    if isinstance(x, str) != isinstance(y, str):
        raise ExecutionError("cannot compare a number with text")
    return int(_CMP[op](x, y))


def _and(x, y):
    a, b = truth(x), truth(y)
    if a is False or b is False:
        return 0
    return None if a is None or b is None else 1


def _or(x, y):
    a, b = truth(x), truth(y)
    if a is True or b is True:
        return 1
    return None if a is None or b is None else 0


def _not(x):
    t = truth(x)
    return None if t is None else int(not t)


def _like_match(text, pat):
    """Linear-time wildcard match: '%' any sequence, '_' any one character."""
    t = p = 0
    star = mark = -1
    while t < len(text):
        if p < len(pat) and pat[p] == "%":
            star, mark = p, t
            p += 1
        elif p < len(pat) and (pat[p] == "_" or pat[p] == text[t]):
            p += 1
            t += 1
        elif star >= 0:
            mark += 1
            t = mark
            p = star + 1
        else:
            return False
    while p < len(pat) and pat[p] == "%":
        p += 1
    return p == len(pat)


def _like(x, p):
    for v in (x, p):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("LIKE needs text operands")
    if x is None or p is None:
        return None
    return int(_like_match(x, p))


def _in(x, items):
    found = unknown = False
    for y in items:
        c = _compare("=", x, y)
        if c is None:
            unknown = True
        elif c:
            found = True
    if x is None:
        return None
    return 1 if found else None if unknown else 0


def _text_fn(f):
    def fn(s):
        if s is None:
            return None
        if not isinstance(s, str):
            raise ExecutionError("expected text argument")
        return f(s)
    return fn


def _abs(n):
    if n is None:
        return None
    _need_nums(n)
    return abs(n)


def _coalesce(*args):
    for a in args:
        if a is not None:
            return a
    return None


# name -> (min args, max args or None, function)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_UP))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_LOW))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, type_name),
    "COALESCE": (1, None, _coalesce),
}


def _nums(values, name):
    vals = [v for v in values if v is not None]
    _need_nums(*vals)
    return vals


def _fsum(vals):
    acc = float(vals[0])
    for v in vals[1:]:
        acc += float(v)
    return _nonan(acc)


def _agg_sum(values):
    vals = _nums(values, "SUM")
    if not vals:
        return None
    if all(isinstance(v, int) for v in vals):
        return sum(vals)
    return _fsum(vals)


def _agg_avg(values):
    vals = _nums(values, "AVG")
    if not vals:
        return None
    total = _fsum(vals)
    return None if total is None else _nonan(total / len(vals))


def _agg_minmax(fn):
    def agg(values):
        vals = [v for v in values if v is not None]
        if not vals:
            return None
        if len({isinstance(v, str) for v in vals}) > 1:
            raise ExecutionError("MIN/MAX over mixed numbers and text")
        return fn(vals)
    return agg


_AGG_FUNCS = {
    "COUNT": lambda values: sum(1 for v in values if v is not None),
    "SUM": _agg_sum,
    "AVG": _agg_avg,
    "MIN": _agg_minmax(min),
    "MAX": _agg_minmax(max),
}


class Compiler:
    """Compiles expression trees against a Scope."""

    def __init__(self, scope, group=False, gcols=()):
        self.scope = scope
        self.group = group
        self.gcols = set(gcols)

    def comp(self, e, in_agg=False):
        kind = e[0]
        method = getattr(self, "_c_" + kind)
        return method(e, in_agg)

    def _c_lit(self, e, in_agg):
        v = e[1]
        return lambda r: v

    def _c_col(self, e, in_agg):
        idx, _ = self.scope.resolve(e[1], e[2])
        if self.group and not in_agg:
            if idx not in self.gcols:
                name = e[2] if e[1] is None else f"{e[1]}.{e[2]}"
                raise ExecutionError(
                    f"column {name} must appear in GROUP BY or inside an aggregate")
            return lambda g: g[0][idx]
        return lambda r: r[idx]

    def _c_neg(self, e, in_agg):
        a = self.comp(e[1], in_agg)

        def neg(r):
            v = a(r)
            _need_nums(v)
            return None if v is None else -v
        return neg

    def _c_pos(self, e, in_agg):
        a = self.comp(e[1], in_agg)

        def pos(r):
            v = a(r)
            _need_nums(v)
            return v
        return pos

    def _c_not(self, e, in_agg):
        a = self.comp(e[1], in_agg)
        return lambda r: _not(a(r))

    def _c_and(self, e, in_agg):
        a, b = self.comp(e[1], in_agg), self.comp(e[2], in_agg)
        return lambda r: _and(a(r), b(r))

    def _c_or(self, e, in_agg):
        a, b = self.comp(e[1], in_agg), self.comp(e[2], in_agg)
        return lambda r: _or(a(r), b(r))

    def _c_bin(self, e, in_agg):
        op = e[1]
        a, b = self.comp(e[2], in_agg), self.comp(e[3], in_agg)
        if op in _CMP:
            return lambda r: _compare(op, a(r), b(r))
        if op == "||":
            return lambda r: _concat(a(r), b(r))
        return lambda r: _arith(op, a(r), b(r))

    def _c_isnull(self, e, in_agg):
        a, neg = self.comp(e[1], in_agg), e[2]
        return lambda r: int((a(r) is None) != neg)

    def _c_in(self, e, in_agg):
        a = self.comp(e[1], in_agg)
        items = [self.comp(x, in_agg) for x in e[2]]
        neg = e[3]

        def fn(r):
            res = _in(a(r), [f(r) for f in items])
            return _not(res) if neg else res
        return fn

    def _c_between(self, e, in_agg):
        a, lo, hi = (self.comp(x, in_agg) for x in e[1:4])
        neg = e[4]

        def fn(r):
            x = a(r)
            res = _and(_compare(">=", x, lo(r)), _compare("<=", x, hi(r)))
            return _not(res) if neg else res
        return fn

    def _c_like(self, e, in_agg):
        a, p = self.comp(e[1], in_agg), self.comp(e[2], in_agg)
        neg = e[3]

        def fn(r):
            res = _like(a(r), p(r))
            return _not(res) if neg else res
        return fn

    def _c_func(self, e, in_agg):
        _, written, args, star = e
        name = written.upper()
        wrong = ExecutionError(f"wrong number of arguments to {name}")
        if name in AGGREGATES:
            if not self.group or in_agg:
                raise ExecutionError(f"misuse of aggregate function {name}")
            if star:
                if name != "COUNT":
                    raise wrong
                return lambda g: len(g)
            if len(args) != 1:
                raise wrong
            arg, agg = self.comp(args[0], True), _AGG_FUNCS[name]
            return lambda g: agg([arg(r) for r in g])
        if name not in SCALARS:
            raise ExecutionError(f"no such function: {written}")
        lo, hi, fn = SCALARS[name]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise wrong
        compiled = [self.comp(a, in_agg) for a in args]
        return lambda r: fn(*[c(r) for c in compiled])
