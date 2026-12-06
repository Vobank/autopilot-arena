"""Name resolution and evaluation of expression trees (see parser.py).

``Resolver.resolve`` turns column nodes into ('ref', index) nodes and aggregate
calls into ('agg', NAME, arg|None); ``evaluate`` runs a resolved tree.
"""

import math

from .errors import ExecutionError

SCALARS = {"UPPER": (1, 1), "LOWER": (1, 1), "LENGTH": (1, 1), "ABS": (1, 1),
           "TYPEOF": (1, 1), "COALESCE": (1, None)}
AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")


def is_num(v):
    return isinstance(v, (int, float))


def type_name(v):
    return "INTEGER" if isinstance(v, int) else "REAL" if isinstance(v, float) else "TEXT"


class Resolver:
    """Resolves names against ``scope``: a list of (qualifier_lower, name, index)."""

    def __init__(self, scope):
        self.scope = scope
        self.aggregates = 0  # number of aggregate calls resolved so far

    def column(self, qual, name):
        if qual is not None:
            hits = [e for e in self.scope if e[0] == qual.lower() and e[1].lower() == name.lower()]
            written = f"{qual}.{name}"
        else:
            hits = [e for e in self.scope if e[1].lower() == name.lower()]
            written = name
        if not hits:
            raise ExecutionError(f"no such column: {written}")
        if len(hits) > 1:
            raise ExecutionError(f"ambiguous column name: {written}")
        return hits[0]

    def resolve(self, node, allow_agg=False, in_agg=False):
        k = node[0]
        rs = lambda n: self.resolve(n, allow_agg, in_agg)  # noqa: E731
        if k == "lit":
            return node
        if k == "col":
            return ("ref", self.column(node[1], node[2])[2])
        if k in ("neg", "pos", "not"):
            return (k, rs(node[1]))
        if k == "bin":
            return (k, node[1], rs(node[2]), rs(node[3]))
        if k in ("and", "or"):
            return (k, rs(node[1]), rs(node[2]))
        if k == "isnull":
            return (k, rs(node[1]), node[2])
        if k == "in":
            return (k, rs(node[1]), [rs(n) for n in node[2]], node[3])
        if k == "between":
            return (k, rs(node[1]), rs(node[2]), rs(node[3]), node[4])
        if k == "like":
            return (k, rs(node[1]), rs(node[2]), node[3])
        if k == "call":
            return self.call(node, allow_agg, in_agg)
        raise AssertionError(k)

    def call(self, node, allow_agg, in_agg):
        _, written, args, star = node
        name = written.upper()
        if name in AGGREGATES:
            if not allow_agg or in_agg:
                raise ExecutionError(f"misuse of aggregate function {name}")
            if star:
                if name != "COUNT":
                    raise ExecutionError(f"wrong number of arguments to {name}")
                self.aggregates += 1
                return ("agg", name, None)
            if len(args) != 1:
                raise ExecutionError(f"wrong number of arguments to {name}")
            arg = self.resolve(args[0], allow_agg, True)
            self.aggregates += 1
            return ("agg", name, arg)
        if name not in SCALARS:
            raise ExecutionError(f"no such function: {written}")
        lo, hi = SCALARS[name]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        return ("call", name, [self.resolve(a, allow_agg, in_agg) for a in args])


def check_grouped(node, group_refs):
    """Reject column references outside aggregates that are not GROUP BY columns."""
    k = node[0]
    if k == "ref":
        if node[1] not in group_refs:
            raise ExecutionError("column must appear in GROUP BY or be used in an aggregate")
    elif k == "agg" or k == "lit":
        return
    elif k == "call":
        for a in node[2]:
            check_grouped(a, group_refs)
    elif k == "in":
        for n in [node[1]] + node[2]:
            check_grouped(n, group_refs)
    else:
        for n in node[1:]:
            if isinstance(n, tuple):
                check_grouped(n, group_refs)


# -- evaluation ----------------------------------------------------------

def truth(v):
    """Interpret a WHERE/ON/HAVING value: True only for a nonzero number."""
    if v is None:
        return False
    if isinstance(v, str):
        raise ExecutionError("condition must be a number")
    return v != 0


def _bool_operand(v):
    if v is None or is_num(v):
        return v
    raise ExecutionError("boolean operand must be a number")


def _compare(a, b):
    """Three-way compare of non-NULL values."""
    if is_num(a) and is_num(b) or (isinstance(a, str) and isinstance(b, str)):
        return (a > b) - (a < b)
    raise ExecutionError("cannot compare a number with text")


def _cmp_op(op, a, b):
    if a is None or b is None:
        return None
    c = _compare(a, b)
    return int({"=": c == 0, "<>": c != 0, "<": c < 0, "<=": c <= 0, ">": c > 0, ">=": c >= 0}[op])


def _and(a, b):
    a, b = _bool_operand(a), _bool_operand(b)
    if (a is not None and a == 0) or (b is not None and b == 0):
        return 0
    return None if a is None or b is None else 1


def _or(a, b):
    a, b = _bool_operand(a), _bool_operand(b)
    if (a is not None and a != 0) or (b is not None and b != 0):
        return 1
    return None if a is None or b is None else 0


def _not(a):
    a = _bool_operand(a)
    return None if a is None else int(a == 0)


def _like(s, p):
    """LIKE match without regex backtracking blow-up (two-pointer wildcard match)."""
    si = pi = 0
    star = mark = -1
    while si < len(s):
        if pi < len(p) and p[pi] == "%":
            star, mark = pi, si
            pi += 1
        elif pi < len(p) and (p[pi] == "_" or p[pi] == s[si]):
            si += 1
            pi += 1
        elif star >= 0:
            mark += 1
            si = mark
            pi = star + 1
        else:
            return False
    while pi < len(p) and p[pi] == "%":
        pi += 1
    return pi == len(p)


def _arith(op, a, b):
    for v in (a, b):
        if v is not None and not is_num(v):
            raise ExecutionError("arithmetic requires numbers")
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
    if op == "/":
        if both_int:
            q = abs(a) // abs(b)
            return q if (a < 0) == (b < 0) else -q
        return a / b
    if both_int:
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    return math.fmod(a, b)


def _ascii_case(s, upper):
    lo, hi = ("a", "z") if upper else ("A", "Z")
    delta = -32 if upper else 32
    return "".join(chr(ord(c) + delta) if lo <= c <= hi else c for c in s)


def _call(name, args):
    if name == "TYPEOF":
        v = args[0]
        return "null" if v is None else type_name(v).lower()
    if name == "COALESCE":
        return next((v for v in args if v is not None), None)
    v = args[0]
    if v is None:
        return None
    if name in ("UPPER", "LOWER", "LENGTH"):
        if not isinstance(v, str):
            raise ExecutionError(f"{name} requires text")
        return len(v) if name == "LENGTH" else _ascii_case(v, name == "UPPER")
    if not is_num(v):  # ABS
        raise ExecutionError("ABS requires a number")
    return abs(v)


def _aggregate(name, arg, group):
    if arg is None:
        return len(group)
    vals = [v for v in (evaluate(arg, r, None) for r in group) if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("SUM", "AVG"):
        if not all(is_num(v) for v in vals):
            raise ExecutionError(f"{name} requires numbers")
        total = sum(vals)
        return total if name == "SUM" else total / len(vals)
    if not (all(is_num(v) for v in vals) or all(isinstance(v, str) for v in vals)):
        raise ExecutionError(f"{name} requires all numbers or all text")
    return min(vals) if name == "MIN" else max(vals)


def evaluate(node, row, group=None):
    """Evaluate a resolved node on ``row``; aggregates range over ``group``."""
    k = node[0]
    if k == "lit":
        return node[1]
    if k == "ref":
        return row[node[1]]
    if k == "agg":
        return _aggregate(node[1], node[2], group)
    ev = lambda n: evaluate(n, row, group)  # noqa: E731
    if k == "bin":
        op, a, b = node[1], ev(node[2]), ev(node[3])
        if op in ("=", "<>", "<", "<=", ">", ">="):
            return _cmp_op(op, a, b)
        if op == "||":
            for v in (a, b):
                if v is not None and not isinstance(v, str):
                    raise ExecutionError("|| requires text")
            return None if a is None or b is None else a + b
        return _arith(op, a, b)
    if k == "and":
        return _and(ev(node[1]), ev(node[2]))
    if k == "or":
        return _or(ev(node[1]), ev(node[2]))
    if k == "not":
        return _not(ev(node[1]))
    if k in ("neg", "pos"):
        v = ev(node[1])
        if v is not None and not is_num(v):
            raise ExecutionError("unary sign requires a number")
        return v if v is None or k == "pos" else -v
    if k == "isnull":
        return int((ev(node[1]) is None) != node[2])
    if k == "call":
        return _call(node[1], [ev(a) for a in node[2]])
    if k == "in":
        x = ev(node[1])
        results = [_cmp_op("=", x, ev(n)) for n in node[2]]
        if x is None:
            r = None
        elif 1 in results:
            r = 1
        else:
            r = None if None in results else 0
        return _not(r) if node[3] else r
    if k == "between":
        x, lo, hi = ev(node[1]), ev(node[2]), ev(node[3])
        r = _and(_cmp_op(">=", x, lo), _cmp_op("<=", x, hi))
        return _not(r) if node[4] else r
    if k == "like":
        s, p = ev(node[1]), ev(node[2])
        for v in (s, p):
            if v is not None and not isinstance(v, str):
                raise ExecutionError("LIKE requires text")
        if s is None or p is None:
            return None
        r = int(_like(s, p))
        return int(not r) if node[3] else r
    raise AssertionError(k)
