"""Compile expression trees into closures and evaluate them.

A compiled expression is ``f(env)``. In row mode ``env`` is a row tuple; in group
mode (aggregate queries) ``env`` is the list of rows of one group.
"""

import math

from .errors import ExecutionError
from .parser import AGGREGATES

_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}
_SCALARS = {"UPPER": (1, 1), "LOWER": (1, 1), "LENGTH": (1, 1), "ABS": (1, 1),
            "TYPEOF": (1, 1), "COALESCE": (1, None)}


def type_name(v):
    """SQL type name of a Python value (NULL -> 'NULL')."""
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return "INTEGER"
    if isinstance(v, float):
        return "REAL"
    return "TEXT"


def is_num(v):
    return isinstance(v, (int, float))


def truth(v):
    """Truth value for AND/OR/NOT: None, True or False."""
    if v is None:
        return None
    if is_num(v):
        return v != 0
    raise ExecutionError("expected a number, got TEXT")


def is_true(v):
    """WHERE/ON/HAVING condition: only a nonzero number keeps the row."""
    if v is None:
        return False
    if is_num(v):
        return v != 0
    raise ExecutionError("condition must be a number, got TEXT")


def compare(a, b):
    """Three-way comparison; None if either side is NULL."""
    if a is None or b is None:
        return None
    if is_num(a) and is_num(b) or isinstance(a, str) and isinstance(b, str):
        return (a > b) - (a < b)
    raise ExecutionError(f"cannot compare {type_name(a)} with {type_name(b)}")


def _arith_operands(a, b):
    for v in (a, b):
        if v is not None and not is_num(v):
            raise ExecutionError("arithmetic needs numbers")
    return a is None or b is None


def _int_div(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def arith(op, a, b):
    if _arith_operands(a, b):
        return None
    both_int = isinstance(a, int) and isinstance(b, int)
    res = _arith(op, a, b, both_int)
    return None if res != res else res  # NaN becomes NULL


def _arith(op, a, b, both_int):
    try:
        if op == "+":
            return a + b if both_int else float(a) + float(b)
        if op == "-":
            return a - b if both_int else float(a) - float(b)
        if op == "*":
            return a * b if both_int else float(a) * float(b)
        if b == 0:
            return None
        if op == "/":
            return _int_div(a, b) if both_int else float(a) / float(b)
        if both_int:
            return a - b * _int_div(a, b)
        return math.fmod(float(a), float(b))
    except (OverflowError, ValueError) as e:
        raise ExecutionError(f"arithmetic error: {e}") from None


def like_match(s, p):
    """Linear-space wildcard match: '%' any sequence, '_' any one character."""
    si = pi = 0
    star = mark = -1
    while si < len(s):
        if pi < len(p) and p[pi] != "%" and (p[pi] == "_" or p[pi] == s[si]):
            si += 1
            pi += 1
        elif pi < len(p) and p[pi] == "%":
            star, mark = pi, si
            pi += 1
        elif star >= 0:
            mark += 1
            si, pi = mark, star + 1
        else:
            return False
    while pi < len(p) and p[pi] == "%":
        pi += 1
    return pi == len(p)


def not3(v):
    return None if v is None else int(not v)


def _cmp_result(op, c):
    if c is None:
        return None
    return int({"=": c == 0, "<>": c != 0, "<": c < 0, "<=": c <= 0, ">": c > 0, ">=": c >= 0}[op])


def sort_key(v):
    return (0, 0) if v is None else (1, v)


class Compiler:
    """Compiles expressions against ``scope`` (``scope.resolve(qual, name) -> index``).

    ``group_cols`` is None in row mode, else the set of column indices that may
    appear outside aggregates (group mode).
    """

    def __init__(self, scope, group_cols=None):
        self.scope = scope
        self.group_cols = group_cols

    def compile(self, e):
        return getattr(self, "c_" + e[0])(e)

    def c_lit(self, e):
        v = e[1]
        return lambda env: v

    def c_col(self, e):
        idx = self.scope.resolve(e[1], e[2])
        if self.group_cols is None:
            return lambda env: env[idx]
        if idx not in self.group_cols:
            name = e[2] if e[1] is None else f"{e[1]}.{e[2]}"
            raise ExecutionError(f"column {name} must appear in GROUP BY or in an aggregate")
        return lambda env: env[0][idx]

    def c_un(self, e):
        f, op = self.compile(e[2]), e[1]

        def run(env):
            v = f(env)
            if v is None:
                return None
            if not is_num(v):
                raise ExecutionError("arithmetic needs numbers")
            return -v if op == "-" else v
        return run

    def c_bin(self, e):
        op = e[1]
        fa, fb = self.compile(e[2]), self.compile(e[3])
        if op in ("+", "-", "*", "/", "%"):
            return lambda env: arith(op, fa(env), fb(env))
        if op == "||":
            def concat(env):
                a, b = fa(env), fb(env)
                for v in (a, b):
                    if v is not None and not isinstance(v, str):
                        raise ExecutionError("|| needs TEXT operands")
                return None if a is None or b is None else a + b
            return concat
        return lambda env: _cmp_result(op, compare(fa(env), fb(env)))

    def c_and(self, e):
        fa, fb = self.compile(e[1]), self.compile(e[2])

        def run(env):
            a, b = truth(fa(env)), truth(fb(env))
            if a is False or b is False:
                return 0
            return None if a is None or b is None else 1
        return run

    def c_or(self, e):
        fa, fb = self.compile(e[1]), self.compile(e[2])

        def run(env):
            a, b = truth(fa(env)), truth(fb(env))
            if a is True or b is True:
                return 1
            return None if a is None or b is None else 0
        return run

    def c_not(self, e):
        f = self.compile(e[1])
        return lambda env: not3(truth(f(env)))

    def c_isnull(self, e):
        f, neg = self.compile(e[1]), e[2]
        return lambda env: int((f(env) is None) != neg)

    def c_in(self, e):
        fx = self.compile(e[1])
        fs = [self.compile(i) for i in e[2]]
        neg = e[3]

        def run(env):
            x = fx(env)
            found = saw_null = False
            for f in fs:
                c = compare(x, f(env))
                if c is None:
                    saw_null = True
                elif c == 0:
                    found = True
            if x is None:
                res = None
            elif found:
                res = 1
            else:
                res = None if saw_null else 0
            return not3(res) if neg else res
        return run

    def c_between(self, e):
        fx, flo, fhi, neg = self.compile(e[1]), self.compile(e[2]), self.compile(e[3]), e[4]

        def run(env):
            x = fx(env)
            a = _cmp_result(">=", compare(x, flo(env)))
            b = _cmp_result("<=", compare(x, fhi(env)))
            if a == 0 or b == 0:
                res = 0
            else:
                res = None if a is None or b is None else 1
            return not3(res) if neg else res
        return run

    def c_like(self, e):
        fx, fp, neg = self.compile(e[1]), self.compile(e[2]), e[3]

        def run(env):
            x, p = fx(env), fp(env)
            for v in (x, p):
                if v is not None and not isinstance(v, str):
                    raise ExecutionError("LIKE needs TEXT operands")
            if x is None or p is None:
                return None
            res = int(like_match(x, p))
            return not3(res) if neg else res
        return run

    def c_func(self, e):
        _, name, args, star, written = e
        if name in AGGREGATES:
            return self.aggregate(name, args, star)
        if name not in _SCALARS:
            raise ExecutionError(f"no such function: {written}")
        lo, hi = _SCALARS[name]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        fs = [self.compile(a) for a in args]
        if name == "COALESCE":
            def coalesce(env):
                vals = [f(env) for f in fs]
                return next((v for v in vals if v is not None), None)
            return coalesce
        f = fs[0]
        if name == "TYPEOF":
            return lambda env: type_name(f(env)).lower()

        def scalar(env):
            v = f(env)
            if v is None:
                return None
            if name == "ABS":
                if not is_num(v):
                    raise ExecutionError("ABS needs a number")
                return abs(v)
            if not isinstance(v, str):
                raise ExecutionError(f"{name} needs TEXT")
            if name == "UPPER":
                return v.translate(_UPPER)
            if name == "LOWER":
                return v.translate(_LOWER)
            return len(v)
        return scalar

    def aggregate(self, name, args, star):
        if self.group_cols is None:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if star:
            if name != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {name}")
            return lambda rows: len(rows)
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {name}")
        inner = Compiler(self.scope, None).compile(args[0])
        return lambda rows: _aggregate(name, [v for v in map(inner, rows) if v is not None])


def _aggregate(name, vals):
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("SUM", "AVG"):
        if not all(is_num(v) for v in vals):
            raise ExecutionError(f"{name} needs numbers")
        if name == "SUM" and all(isinstance(v, int) for v in vals):
            return sum(vals)
        try:
            total = 0.0
            for v in vals:
                total += float(v)
            res = total if name == "SUM" else total / len(vals)
            return None if res != res else res
        except OverflowError as e:
            raise ExecutionError(f"arithmetic error: {e}") from None
    if all(is_num(v) for v in vals) or all(isinstance(v, str) for v in vals):
        return min(vals) if name == "MIN" else max(vals)
    raise ExecutionError(f"{name} needs all numbers or all text")


def has_aggregate(e):
    """True if the tree contains an aggregate call."""
    if not isinstance(e, tuple):
        return False
    if e[0] == "func" and e[1] in AGGREGATES:
        return True
    return any(has_aggregate(x) for part in e[1:] for x in (part if isinstance(part, list) else [part]))
