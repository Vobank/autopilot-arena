"""Compiles expression trees into closures and implements SQL value semantics."""
import functools
import math
import re

from .errors import ExecutionError
from .table import type_name

AGGREGATES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
_CMP = {
    "=": lambda a, b: a == b, "<>": lambda a, b: a != b, "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
}
_UPPER = {i: i - 32 for i in range(97, 123)}
_LOWER = {i: i + 32 for i in range(65, 91)}


def is_num(v):
    return type(v) is int or type(v) is float


def compare(op, a, b):
    if a is None or b is None:
        return None
    if (type(a) is str) != (type(b) is str):
        raise ExecutionError(f"cannot compare {type_name(a)} with {type_name(b)}")
    return 1 if _CMP[op](a, b) else 0


def _truth_operand(v):
    if type(v) is str:
        raise ExecutionError("TEXT used as a boolean")
    return v


def and3(a, b):
    _truth_operand(a), _truth_operand(b)
    if (a is not None and a == 0) or (b is not None and b == 0):
        return 0
    return None if a is None or b is None else 1


def or3(a, b):
    _truth_operand(a), _truth_operand(b)
    if (a is not None and a != 0) or (b is not None and b != 0):
        return 1
    return None if a is None or b is None else 0


def not3(a):
    _truth_operand(a)
    return None if a is None else (1 if a == 0 else 0)


def truthy(v):
    """WHERE/ON/HAVING condition: only a nonzero number keeps the row."""
    if v is None:
        return False
    if type(v) is str:
        raise ExecutionError("TEXT used as a condition")
    return v != 0


def _num(v):
    if not is_num(v):
        raise ExecutionError(f"expected a number, got {type_name(v)}")
    return v


def arith(op, a, b):
    if a is None or b is None:
        return None
    _num(a), _num(b)
    both_int = type(a) is int and type(b) is int
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if b == 0:
        return None
    if op == "/":
        if both_int:
            q = abs(a) // abs(b)
            return q if (a < 0) == (b < 0) else -q
        return a / b
    if both_int:
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    try:
        return math.fmod(a, b)
    except ValueError:
        return math.nan


@functools.lru_cache(maxsize=256)
def _like_regex(pattern):
    out = []
    for ch in pattern:
        out.append(".*" if ch == "%" else "." if ch == "_" else re.escape(ch))
    return re.compile("".join(out), re.DOTALL)


def like(a, p):
    if a is None or p is None:
        return None
    if type(a) is not str or type(p) is not str:
        raise ExecutionError("LIKE needs TEXT operands")
    return 1 if _like_regex(p).fullmatch(a) else 0


def _text_fn(fn):
    def f(v):
        if v is None:
            return None
        if type(v) is not str:
            raise ExecutionError(f"expected TEXT, got {type_name(v)}")
        return fn(v)
    return f


def _abs(v):
    return None if v is None else abs(_num(v))


def _typeof(v):
    return "null" if v is None else type_name(v).lower()


def _coalesce(*a):
    return next((v for v in a if v is not None), None)


# name -> (min args, max args or None, function)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_UPPER))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_LOWER))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


def _sum(vals):
    total = 0
    for v in vals:
        total += _num(v)
    return total


def make_aggregate(name, star, arg):
    """Return f(rows) computing an aggregate over a group's rows."""
    if name == "COUNT":
        if star:
            return len
        return lambda g: sum(1 for r in g if arg(r) is not None)

    def values(g):
        return [v for v in map(arg, g) if v is not None]

    if name == "SUM":
        return lambda g: (_sum(vs) if (vs := values(g)) else None)
    if name == "AVG":
        return lambda g: (_sum(vs) / len(vs) if (vs := values(g)) else None)

    pick = min if name == "MIN" else max

    def minmax(g):
        vs = values(g)
        if not vs:
            return None
        if len({type(v) is str for v in vs}) > 1:
            raise ExecutionError(f"{name} over mixed TEXT and numbers")
        return pick(vs)
    return minmax


def contains_aggregate(n):
    if isinstance(n, tuple):
        if n and n[0] == "func" and n[1] in AGGREGATES:
            return True
        return any(contains_aggregate(x) for x in n)
    if isinstance(n, list):
        return any(contains_aggregate(x) for x in n)
    return False


class Scope:
    """Visible tables: list of (qualifier, Table, column offset) in FROM order."""

    def __init__(self, entries=()):
        self.entries = list(entries)

    def resolve(self, qual, name, written):
        lname = name.lower()
        if qual is not None:
            for q, t, off in self.entries:
                if q == qual.lower():
                    i = t.colmap.get(lname)
                    if i is None:
                        break
                    return off + i
            raise ExecutionError(f"no such column: {written}")
        found = [off + t.colmap[lname] for _, t, off in self.entries if lname in t.colmap]
        if not found:
            raise ExecutionError(f"no such column: {written}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {written}")
        return found[0]

    def column(self, idx):
        for _, t, off in reversed(self.entries):
            if idx >= off:
                return t.columns[idx - off]


class Compiler:
    """Compile expression nodes. ``group`` is None for row mode, else the set of column
    indices usable outside aggregates (group mode: closures take a list of rows)."""

    def __init__(self, scope=None, group=None, agg_ok=False):
        self.scope = scope
        self.group = group
        self.agg_ok = agg_ok

    def compile(self, n):
        return getattr(self, "_" + n[0])(n)

    def _lit(self, n):
        v = n[1]
        return lambda r: v

    def _idx(self, n):  # pre-resolved column (from * expansion)
        return self._column(n[1], n[2])

    def _col(self, n):
        if self.scope is None:
            raise ExecutionError(f"no such column: {n[3]}")
        return self._column(self.scope.resolve(n[1], n[2], n[3]), n[3])

    def _column(self, i, written):
        if self.group is None:
            return lambda r: r[i]
        if i not in self.group:
            raise ExecutionError(f"column {written} must appear in GROUP BY or inside an aggregate")
        return lambda g: g[0][i]

    def _neg(self, n):
        f, neg = self.compile(n[2]), n[1] == "-"

        def run(r):
            v = f(r)
            if v is None:
                return None
            _num(v)
            return -v if neg else v
        return run

    def _arith(self, n):
        op, a, b = n[1], self.compile(n[2]), self.compile(n[3])
        return lambda r: arith(op, a(r), b(r))

    def _cat(self, n):
        a, b = self.compile(n[1]), self.compile(n[2])

        def run(r):
            x, y = a(r), b(r)
            if x is None or y is None:
                return None
            if type(x) is not str or type(y) is not str:
                raise ExecutionError("|| needs TEXT operands")
            return x + y
        return run

    def _cmp(self, n):
        op, a, b = n[1], self.compile(n[2]), self.compile(n[3])
        return lambda r: compare(op, a(r), b(r))

    def _and(self, n):
        a, b = self.compile(n[1]), self.compile(n[2])
        return lambda r: and3(a(r), b(r))

    def _or(self, n):
        a, b = self.compile(n[1]), self.compile(n[2])
        return lambda r: or3(a(r), b(r))

    def _not(self, n):
        a = self.compile(n[1])
        return lambda r: not3(a(r))

    def _isnull(self, n):
        a, want = self.compile(n[1]), 0 if n[2] else 1
        return lambda r: want if a(r) is None else 1 - want

    def _in(self, n):
        x, items, neg = self.compile(n[1]), [self.compile(i) for i in n[2]], n[3]

        def run(r):
            v = x(r)
            vals = [f(r) for f in items]
            if v is None:
                res = None
            else:
                res = 0
                for w in vals:
                    c = compare("=", v, w)
                    if c == 1:
                        res = 1
                    elif c is None and res == 0:
                        res = None
            return not3(res) if neg else res
        return run

    def _between(self, n):
        x, lo, hi, neg = (self.compile(n[1]), self.compile(n[2]), self.compile(n[3]), n[4])

        def run(r):
            v, a, b = x(r), lo(r), hi(r)
            res = and3(compare(">=", v, a), compare("<=", v, b))
            return not3(res) if neg else res
        return run

    def _like(self, n):
        a, p, neg = self.compile(n[1]), self.compile(n[2]), n[3]

        def run(r):
            res = like(a(r), p(r))
            return not3(res) if neg else res
        return run

    def _func(self, n):
        _, name, written, args, star = n
        if name in AGGREGATES:
            if not self.agg_ok:
                raise ExecutionError(f"misuse of aggregate function {name}")
            if (star and name != "COUNT") or (not star and len(args) != 1):
                raise ExecutionError(f"wrong number of arguments to {name}")
            inner = Compiler(self.scope)
            arg = None if star else inner.compile(args[0])
            return make_aggregate(name, star, arg)
        spec = SCALARS.get(name)
        if spec is None:
            raise ExecutionError(f"no such function: {written}")
        lo, hi, fn = spec
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        fs = [self.compile(a) for a in args]
        return lambda r: fn(*[f(r) for f in fs])
