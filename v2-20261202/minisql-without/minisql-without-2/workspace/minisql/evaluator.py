"""Expression compilation: AST nodes -> closures, with name resolution done up front.

A compiled expression is a function of one argument: a source row (tuple) in row mode,
or a list of source rows (a group) in group mode.
"""
import functools
import math
import re

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")


# ---------------------------------------------------------------- values

def type_name(v):
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return "INTEGER"
    if isinstance(v, float):
        return "REAL"
    return "TEXT"


def _need_numbers(op, *vals):
    for v in vals:
        if isinstance(v, str):
            raise ExecutionError(f"operator {op} needs numbers, got TEXT")


def truth(v):
    """NULL -> None; number -> bool; TEXT is an error."""
    if v is None:
        return None
    if isinstance(v, str):
        raise ExecutionError("expected a number, got TEXT")
    return v != 0


def compare(a, b):
    if a is None or b is None:
        return None
    if isinstance(a, str) != isinstance(b, str):
        raise ExecutionError("cannot compare number with text")
    return (a > b) - (a < b)


_CMP_TESTS = {
    "=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
    "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0,
}


def compare_op(op, a, b):
    c = compare(a, b)
    return None if c is None else int(_CMP_TESTS[op](c))


def arith(op, a, b):
    _need_numbers(op, a, b)
    if a is None or b is None:
        return None
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    both_int = isinstance(a, int) and isinstance(b, int)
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
    return math.fmod(a, b)


def concat(a, b):
    for v in (a, b):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("|| needs TEXT operands")
    return None if a is None or b is None else a + b


def and3(a, b):
    a, b = truth(a), truth(b)
    if a is False or b is False:
        return 0
    return None if a is None or b is None else 1


def or3(a, b):
    a, b = truth(a), truth(b)
    if a is True or b is True:
        return 1
    return None if a is None or b is None else 0


def not3(a):
    a = truth(a)
    return None if a is None else int(not a)


def negate(v):
    return None if v is None else int(not v)


@functools.lru_cache(maxsize=256)
def _like_regex(pattern):
    out = [".*" if ch == "%" else "." if ch == "_" else re.escape(ch) for ch in pattern]
    return re.compile("".join(out), re.DOTALL)


def like(s, pattern):
    for v in (s, pattern):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("LIKE needs TEXT operands")
    if s is None or pattern is None:
        return None
    return int(_like_regex(pattern).fullmatch(s) is not None)


def in_list(x, items):
    """items are already evaluated; returns 1/0/None."""
    if x is None:
        return None
    seen_null = False
    found = False
    for v in items:
        c = compare(x, v)
        if c is None:
            seen_null = True
        elif c == 0:
            found = True
    return 1 if found else None if seen_null else 0


# ---------------------------------------------------------------- functions

_ASCII_UP = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_ASCII_LOW = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def _text_fn(fn):
    def impl(v):
        if v is None:
            return None
        if not isinstance(v, str):
            raise ExecutionError("expected TEXT argument")
        return fn(v)
    return impl


def _abs(v):
    if v is None:
        return None
    if isinstance(v, str):
        raise ExecutionError("ABS needs a number")
    return abs(v)


def _typeof(v):
    return type_name(v).lower()


def _coalesce(*vals):
    return next((v for v in vals if v is not None), None)


# name -> (min args, max args or None, impl)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_UP))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_LOW))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


def _non_null(values):
    return [v for v in values if v is not None]


def _agg_count(values):
    return len(_non_null(values))


def _agg_sum(values):
    vals = _non_null(values)
    _need_numbers("SUM", *vals)
    if not vals:
        return None
    total = 0
    for v in vals:
        total += v
    return total


def _agg_avg(values):
    vals = _non_null(values)
    _need_numbers("AVG", *vals)
    if not vals:
        return None
    total = 0
    for v in vals:
        total += v
    return total / len(vals)


def _extreme(pick):
    def impl(values):
        vals = _non_null(values)
        if not vals:
            return None
        if len({isinstance(v, str) for v in vals}) > 1:
            raise ExecutionError("cannot mix numbers and text in MIN/MAX")
        return pick(vals)
    return impl


AGG_IMPLS = {"COUNT": _agg_count, "SUM": _agg_sum, "AVG": _agg_avg,
             "MIN": _extreme(min), "MAX": _extreme(max)}


# ---------------------------------------------------------------- AST helpers

def walk(node):
    if isinstance(node, tuple):
        yield node
        for child in node[1:]:
            if isinstance(child, (tuple, list)):
                yield from walk(child)
    elif isinstance(node, list):
        for child in node:
            yield from walk(child)


def contains_aggregate(node):
    return any(n[0] == "func" and n[1].upper() in AGGREGATES for n in walk(node))


# ---------------------------------------------------------------- scope & compiler

class Scope:
    """Columns visible to an expression, indexed into the combined source row."""

    def __init__(self):
        self.entries = []   # (qualifier lower, column lower, declared name)
        self.tables = []    # (qualifier as written, qualifier lower, offset, width)

    def add_table(self, qual, table):
        offset = len(self.entries)
        for col in table.columns:
            self.entries.append((qual.lower(), col.name.lower(), col.name))
        self.tables.append((qual, qual.lower(), offset, len(table.columns)))

    def resolve(self, qual, name):
        found = [i for i, (q, c, _) in enumerate(self.entries)
                 if c == name.lower() and (qual is None or q == qual.lower())]
        written = f"{qual}.{name}" if qual else name
        if not found:
            raise ExecutionError(f"no such column: {written}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {written}")
        return found[0]

    def declared(self, index):
        return self.entries[index][2]


class Compiler:
    def __init__(self, scope, group_cols=None):
        self.scope = scope
        self.group_cols = group_cols  # None: row mode; set of source indexes: group mode

    def compile(self, node):
        kind = node[0]
        method = getattr(self, "_" + kind)
        return method(*node[1:])

    def _lit(self, v):
        return lambda r: v

    def _idx(self, i):
        if self.group_cols is None:
            return lambda r: r[i]
        if i not in self.group_cols:
            raise ExecutionError(
                f"column {self.scope.declared(i)} must appear in GROUP BY or inside an aggregate")
        return lambda g: g[0][i]

    def _col(self, qual, name):
        return self._idx(self.scope.resolve(qual, name))

    def _neg(self, e):
        f = self.compile(e)

        def run(r):
            v = f(r)
            if isinstance(v, str):
                raise ExecutionError("unary minus needs a number")
            return None if v is None else -v
        return run

    def _pos(self, e):
        f = self.compile(e)

        def run(r):
            v = f(r)
            if isinstance(v, str):
                raise ExecutionError("unary plus needs a number")
            return v
        return run

    def _bin(self, op, a, b):
        fa, fb = self.compile(a), self.compile(b)
        if op in _CMP_TESTS:
            return lambda r: compare_op(op, fa(r), fb(r))
        if op == "||":
            return lambda r: concat(fa(r), fb(r))
        return lambda r: arith(op, fa(r), fb(r))

    def _and(self, a, b):
        fa, fb = self.compile(a), self.compile(b)
        return lambda r: and3(fa(r), fb(r))

    def _or(self, a, b):
        fa, fb = self.compile(a), self.compile(b)
        return lambda r: or3(fa(r), fb(r))

    def _not(self, a):
        fa = self.compile(a)
        return lambda r: not3(fa(r))

    def _isnull(self, e, neg):
        f = self.compile(e)
        return lambda r: int((f(r) is None) != neg)

    def _in(self, e, items, neg):
        f = self.compile(e)
        fs = [self.compile(i) for i in items]

        def run(r):
            x = f(r)
            res = in_list(x, [g(r) for g in fs])
            return negate(res) if neg else res
        return run

    def _between(self, e, lo, hi, neg):
        f, flo, fhi = self.compile(e), self.compile(lo), self.compile(hi)

        def run(r):
            x = f(r)
            res = and3(compare_op(">=", x, flo(r)), compare_op("<=", x, fhi(r)))
            return negate(res) if neg else res
        return run

    def _like(self, e, pat, neg):
        f, fp = self.compile(e), self.compile(pat)

        def run(r):
            res = like(f(r), fp(r))
            return negate(res) if neg else res
        return run

    def _func(self, name, args, star):
        up = name.upper()
        if up in AGGREGATES:
            return self._aggregate(up, args, star)
        if up not in SCALARS:
            raise ExecutionError(f"no such function: {name}")
        lo, hi, impl = SCALARS[up]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {up}")
        fs = [self.compile(a) for a in args]
        return lambda r: impl(*[f(r) for f in fs])

    def _aggregate(self, name, args, star):
        if self.group_cols is None:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if star:
            if name != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {name}")
            return len
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {name}")
        f = Compiler(self.scope).compile(args[0])  # row mode: nested aggregates are misuse
        impl = AGG_IMPLS[name]
        return lambda g: impl([f(r) for r in g])
