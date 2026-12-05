"""Expression resolution (names -> row slots) and evaluation."""

import math
import re
from functools import lru_cache

from .errors import ExecutionError

AGGREGATES = frozenset(["COUNT", "SUM", "AVG", "MIN", "MAX"])


# -- value helpers -----------------------------------------------------------
def is_num(v):
    return type(v) is int or type(v) is float


def sql_type(v):
    """Upper-case SQL type name of a non-NULL value."""
    return {int: "INTEGER", float: "REAL", str: "TEXT"}[type(v)]


def truth(v):
    """True/False for numbers, None for NULL; TEXT is an error."""
    if v is None:
        return None
    if is_num(v):
        return v != 0
    raise ExecutionError("text value used as a boolean")


def compare(a, b):
    """-1/0/1, or None if either side is NULL."""
    if a is None or b is None:
        return None
    if is_num(a) and is_num(b) or (type(a) is str and type(b) is str):
        return (a > b) - (a < b)
    raise ExecutionError(f"cannot compare {sql_type(a)} with {sql_type(b)}")


def _and(a, b):
    ta, tb = truth(a), truth(b)
    if ta is False or tb is False:
        return 0
    return None if ta is None or tb is None else 1


def _or(a, b):
    ta, tb = truth(a), truth(b)
    if ta is True or tb is True:
        return 1
    return None if ta is None or tb is None else 0


def _not(a):
    t = truth(a)
    return None if t is None else int(not t)


def _need_num(*vals):
    for v in vals:
        if v is not None and not is_num(v):
            raise ExecutionError("arithmetic on a non-numeric value")


def _need_text(*vals):
    for v in vals:
        if v is not None and type(v) is not str:
            raise ExecutionError("expected TEXT operand")


def _arith(op, a, b):
    _need_num(a, b)
    if a is None or b is None:
        return None
    ints = type(a) is int and type(b) is int
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if b == 0:
        return None
    if op == "/":
        if ints:
            q = abs(a) // abs(b)
            return q if (a < 0) == (b < 0) else -q
        return a / b
    if ints:
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    return math.fmod(a, b)


_CMP = {
    "=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
    "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0,
}


def _binop(op, a, b):
    if op == "AND":
        return _and(a, b)
    if op == "OR":
        return _or(a, b)
    if op in _CMP:
        c = compare(a, b)
        return None if c is None else int(_CMP[op](c))
    if op == "||":
        _need_text(a, b)
        return None if a is None or b is None else a + b
    return _arith(op, a, b)


@lru_cache(maxsize=256)
def _like_regex(pattern):
    out = []
    for ch in pattern:
        out.append(".*" if ch == "%" else "." if ch == "_" else re.escape(ch))
    return re.compile("".join(out), re.S)


def _like(v, p):
    _need_text(v, p)
    if v is None or p is None:
        return None
    return int(_like_regex(p).fullmatch(v) is not None)


# -- scalar functions --------------------------------------------------------
_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def _text_fn(f):
    def run(v):
        if v is None:
            return None
        if type(v) is not str:
            raise ExecutionError("expected TEXT argument")
        return f(v)
    return run


def _abs(v):
    if v is None:
        return None
    if not is_num(v):
        raise ExecutionError("expected a numeric argument")
    return abs(v)


def _typeof(v):
    return "null" if v is None else sql_type(v).lower()


def _coalesce(*vals):
    for v in vals:
        if v is not None:
            return v
    return None


# name -> (min args, max args or None, implementation)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_UPPER))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_LOWER))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


# -- resolution --------------------------------------------------------------
class Scope:
    """Column namespace: list of (qualifier, table, slot offset)."""

    def __init__(self, sources=()):
        self.sources = list(sources)

    def lookup(self, qual, name):
        """Return (slot, Column) for a column reference."""
        lname = name.lower()
        found = []
        for q, table, off in self.sources:
            if qual is not None and q.lower() != qual.lower():
                continue
            for i, col in enumerate(table.columns):
                if col.name.lower() == lname:
                    found.append((off + i, col))
        text = name if qual is None else f"{qual}.{name}"
        if not found:
            raise ExecutionError(f"no such column: {text}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {text}")
        return found[0]


def contains_agg(node):
    """True if an AST node contains an aggregate function call."""
    if isinstance(node, tuple):
        if node and node[0] == "func" and node[1] in AGGREGATES:
            return True
        return any(contains_agg(c) for c in node)
    if isinstance(node, list):
        return any(contains_agg(c) for c in node)
    return False


class Resolver:
    """Rewrites an AST: columns become slots, aggregates become agg refs."""

    def __init__(self, scope, allow_aggs=False, group_slots=None):
        self.scope = scope
        self.aggs = [] if allow_aggs else None  # list of (NAME, arg node | None)
        self.group_slots = group_slots

    def resolve(self, n, in_agg=False):
        k = n[0]
        r = lambda x: self.resolve(x, in_agg)  # noqa: E731
        if k == "lit":
            return n
        if k == "col":
            slot, _ = self.scope.lookup(n[1], n[2])
            if (self.group_slots is not None and not in_agg
                    and slot not in self.group_slots):
                raise ExecutionError(
                    f"column {n[3]} must appear in GROUP BY or inside an aggregate")
            return ("slot", slot)
        if k in ("neg", "pos", "not"):
            return (k, r(n[1]))
        if k == "bin":
            return (k, n[1], r(n[2]), r(n[3]))
        if k == "isnull":
            return (k, r(n[1]), n[2])
        if k == "in":
            return (k, r(n[1]), [r(x) for x in n[2]], n[3])
        if k == "between":
            return (k, r(n[1]), r(n[2]), r(n[3]), n[4])
        if k == "like":
            return (k, r(n[1]), r(n[2]), n[3])
        if k == "func":
            return self._func(n, in_agg)
        raise AssertionError(k)

    def _func(self, n, in_agg):
        _, name, written, args, star = n
        if name in AGGREGATES:
            if self.aggs is None or in_agg:
                raise ExecutionError(f"misuse of aggregate function {name}")
            if star:
                if name != "COUNT":
                    raise ExecutionError(f"wrong number of arguments to {name}")
                self.aggs.append((name, None))
            else:
                if len(args) != 1:
                    raise ExecutionError(f"wrong number of arguments to {name}")
                self.aggs.append((name, self.resolve(args[0], True)))
            return ("agg", len(self.aggs) - 1)
        spec = SCALARS.get(name)
        if spec is None:
            raise ExecutionError(f"no such function: {written}")
        lo, hi, impl = spec
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        return ("call", impl, [self.resolve(a, in_agg) for a in args])


# -- evaluation --------------------------------------------------------------
def ev(n, row, aggs=None):
    """Evaluate a resolved node against a row (and aggregate values)."""
    k = n[0]
    if k == "lit":
        return n[1]
    if k == "slot":
        return row[n[1]]
    if k == "agg":
        return aggs[n[1]]
    if k == "bin":
        return _binop(n[1], ev(n[2], row, aggs), ev(n[3], row, aggs))
    if k == "call":
        return n[1](*[ev(a, row, aggs) for a in n[2]])
    if k == "not":
        return _not(ev(n[1], row, aggs))
    if k in ("neg", "pos"):
        v = ev(n[1], row, aggs)
        _need_num(v)
        return -v if k == "neg" and v is not None else v
    if k == "isnull":
        return int((ev(n[1], row, aggs) is None) != n[2])
    if k == "in":
        x = ev(n[1], row, aggs)
        items = [ev(i, row, aggs) for i in n[2]]
        res = _in(x, items)
        return _not(res) if n[3] else res
    if k == "between":
        x, lo, hi = ev(n[1], row, aggs), ev(n[2], row, aggs), ev(n[3], row, aggs)
        c1, c2 = compare(x, lo), compare(x, hi)
        res = _and(None if c1 is None else int(c1 >= 0), None if c2 is None else int(c2 <= 0))
        return _not(res) if n[4] else res
    if k == "like":
        res = _like(ev(n[1], row, aggs), ev(n[2], row, aggs))
        return _not(res) if n[3] else res
    raise AssertionError(k)


def _in(x, items):
    saw_null = False
    found = False
    for item in items:
        c = compare(x, item)
        if item is None:
            saw_null = True
        elif c == 0:
            found = True
    if x is None:
        return None
    if found:
        return 1
    return None if saw_null else 0


def compute_aggregate(name, arg, rows):
    """Evaluate one aggregate over a group's rows."""
    if arg is None:
        return len(rows)
    vals = [v for v in (ev(arg, r) for r in rows) if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("SUM", "AVG"):
        if not all(is_num(v) for v in vals):
            raise ExecutionError(f"{name} requires numeric values")
        if all(type(v) is int for v in vals):
            total = sum(vals)
        else:
            total = 0.0
            for v in vals:
                total += v
        return total / len(vals) if name == "AVG" else total
    if all(is_num(v) for v in vals) or all(type(v) is str for v in vals):
        return min(vals) if name == "MIN" else max(vals)
    raise ExecutionError(f"{name} over mixed types")
