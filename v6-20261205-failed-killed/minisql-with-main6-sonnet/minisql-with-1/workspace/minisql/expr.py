"""Compiles expression trees into closures ``f(row, group)``.

``row`` is a tuple of the joined source values, ``group`` the list of rows of the
current group (None outside aggregate evaluation).
"""
import math

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")
_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def is_num(v):
    return isinstance(v, (int, float))


def walk(node):
    yield node
    for x in node[1:]:
        if isinstance(x, tuple):
            yield from walk(x)
        elif isinstance(x, list):
            for y in x:
                yield from walk(y)


def has_aggregate(node):
    return any(n[0] == "func" and n[1].upper() in AGGREGATES for n in walk(node))


def truth(v):
    """WHERE/ON/HAVING condition: only a nonzero number keeps the row."""
    if v is None:
        return False
    if isinstance(v, str):
        raise ExecutionError("condition must be a number, got TEXT")
    return v != 0


def _tv(v):
    if v is None:
        return None
    if isinstance(v, str):
        raise ExecutionError("operand must be a number, got TEXT")
    return v != 0


def _num_operands(a, b):
    if isinstance(a, str) or isinstance(b, str):
        raise ExecutionError("arithmetic needs numbers")


def _cmp(a, b):
    if isinstance(a, str) != isinstance(b, str):
        raise ExecutionError("cannot compare number with text")
    return (a > b) - (a < b)


_CMP_OPS = {"=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
            "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0}


def compare(op, a, b):
    if a is None or b is None:
        return None
    return 1 if _CMP_OPS[op](_cmp(a, b)) else 0


def _and(a, b):
    if a is False or b is False:
        return 0
    return None if a is None or b is None else 1


def arith(op, a, b):
    if op == "||":
        for v in (a, b):
            if v is not None and not isinstance(v, str):
                raise ExecutionError("|| needs TEXT operands")
        return None if a is None or b is None else a + b
    _num_operands(a, b)
    if a is None or b is None:
        return None
    ints = isinstance(a, int) and isinstance(b, int)
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if b == 0:
        return None
    if ints:
        if op == "/":
            q = abs(a) // abs(b)
            return q if (a < 0) == (b < 0) else -q
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    a, b = float(a), float(b)
    return a / b if op == "/" else math.fmod(a, b)


def like_match(s, pattern):
    """Linear-space wildcard match (no regex backtracking): % any run, _ one char."""
    i = j = 0
    star = mark = -1
    while i < len(s):
        if j < len(pattern) and pattern[j] == "%":
            star, mark = j, i
            j += 1
        elif j < len(pattern) and (pattern[j] == "_" or pattern[j] == s[i]):
            i += 1
            j += 1
        elif star >= 0:
            mark += 1
            i, j = mark, star + 1
        else:
            return 0
    while j < len(pattern) and pattern[j] == "%":
        j += 1
    return 1 if j == len(pattern) else 0


def _text_fn(fn):
    def f(v):
        if v is None:
            return None
        if not isinstance(v, str):
            raise ExecutionError("argument must be TEXT")
        return fn(v)
    return f


def _abs(v):
    if v is None:
        return None
    if not is_num(v):
        raise ExecutionError("ABS needs a number")
    return abs(v)


def _typeof(v):
    return ("null" if v is None else "text" if isinstance(v, str)
            else "real" if isinstance(v, float) else "integer")


def _coalesce(*args):
    return next((a for a in args if a is not None), None)


# name -> (min args, max args, implementation)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_UPPER))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_LOWER))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


def aggregate(name, values):
    """Compute an aggregate over the non-NULL ``values``."""
    if name == "COUNT":
        return len(values)
    if not values:
        return None
    if name in ("SUM", "AVG"):
        if any(isinstance(v, str) for v in values):
            raise ExecutionError(f"{name} needs numbers")
        total = values[0]
        if not all(isinstance(v, int) for v in values):
            total = float(total)
        for v in values[1:]:
            total += v
        return total if name == "SUM" else total / len(values)
    texts = sum(isinstance(v, str) for v in values)
    if texts and texts != len(values):
        raise ExecutionError(f"{name} over mixed types")
    return min(values) if name == "MIN" else max(values)


class Compiler:
    """Compiles expressions against a Scope.

    ``group_cols`` (a set of column indexes) switches on group mode, where bare
    columns must be grouped and aggregates are allowed (``allow_agg``).
    """

    def __init__(self, scope, group_cols=None):
        self.scope = scope
        self.group_cols = group_cols

    def compile(self, node):
        return getattr(self, "c_" + node[0])(node)

    def c_lit(self, node):
        v = node[1]
        return lambda r, g: v

    def c_paren(self, node):
        return self.compile(node[1])

    def c_col(self, node):
        idx = self.scope.resolve(node[1], node[2])
        if self.group_cols is not None and idx not in self.group_cols:
            raise ExecutionError(
                f"column {node[2]} must appear in GROUP BY or inside an aggregate")
        return lambda r, g: r[idx]

    def _sign(self, node, negate):
        f = self.compile(node[1])

        def run(r, g):
            v = f(r, g)
            if v is None:
                return None
            if isinstance(v, str):
                raise ExecutionError("unary sign needs a number")
            return -v if negate else v
        return run

    def c_neg(self, node):
        return self._sign(node, True)

    def c_pos(self, node):
        return self._sign(node, False)

    def c_not(self, node):
        f = self.compile(node[1])

        def run(r, g):
            v = _tv(f(r, g))
            return None if v is None else int(not v)
        return run

    def c_and(self, node):
        a, b = self.compile(node[1]), self.compile(node[2])
        return lambda r, g: _and(_tv(a(r, g)), _tv(b(r, g)))

    def c_or(self, node):
        a, b = self.compile(node[1]), self.compile(node[2])

        def run(r, g):
            x, y = _tv(a(r, g)), _tv(b(r, g))
            if x is True or y is True:
                return 1
            return None if x is None or y is None else 0
        return run

    def c_bin(self, node):
        op = node[1]
        a, b = self.compile(node[2]), self.compile(node[3])
        if op in _CMP_OPS:
            return lambda r, g: compare(op, a(r, g), b(r, g))
        return lambda r, g: arith(op, a(r, g), b(r, g))

    def c_isnull(self, node):
        f, neg = self.compile(node[1]), node[2]
        return lambda r, g: int((f(r, g) is None) != neg)

    def c_in(self, node):
        x = self.compile(node[1])
        items = [self.compile(i) for i in node[2]]
        neg = node[3]

        def run(r, g):
            v = x(r, g)
            vals = [i(r, g) for i in items]
            found = saw_null = False
            for w in vals:
                if w is None:
                    saw_null = True
                elif v is not None and _cmp(v, w) == 0:
                    found = True
            if v is None:
                res = None
            elif found:
                res = 1
            else:
                res = None if saw_null else 0
            return res if not neg or res is None else 1 - res
        return run

    def c_between(self, node):
        x, lo, hi = (self.compile(n) for n in node[1:4])
        neg = node[4]

        def run(r, g):
            v, a, b = x(r, g), lo(r, g), hi(r, g)
            res = _and(_tv(compare(">=", v, a)), _tv(compare("<=", v, b)))
            return res if not neg or res is None else 1 - res
        return run

    def c_like(self, node):
        x, p = self.compile(node[1]), self.compile(node[2])
        neg = node[3]

        def run(r, g):
            v, pat = x(r, g), p(r, g)
            for w in (v, pat):
                if w is not None and not isinstance(w, str):
                    raise ExecutionError("LIKE needs TEXT operands")
            if v is None or pat is None:
                return None
            res = like_match(v, pat)
            return 1 - res if neg else res
        return run

    def c_func(self, node):
        _, name, args, star = node
        up = name.upper()
        if up in AGGREGATES:
            return self._aggregate(up, args, star)
        if up not in SCALARS:
            raise ExecutionError(f"no such function: {name}")
        lo, hi, fn = SCALARS[up]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {up}")
        fs = [self.compile(a) for a in args]
        return lambda r, g: fn(*[f(r, g) for f in fs])

    def _aggregate(self, name, args, star):
        if self.group_cols is None:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if len(args) + star != 1 or (star and name != "COUNT"):
            raise ExecutionError(f"wrong number of arguments to {name}")
        if star:
            return lambda r, g: len(g)
        if has_aggregate(args[0]):
            raise ExecutionError(f"misuse of aggregate function {name}")
        f = Compiler(self.scope).compile(args[0])

        def run(r, g):
            vals = [v for v in (f(row, None) for row in g) if v is not None]
            return aggregate(name, vals)
        return run
