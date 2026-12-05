"""Value semantics: three-valued logic, comparison, arithmetic, LIKE and scalar functions."""
import functools
import math
import operator
import re

from .errors import ExecutionError

_CMP = {"=": operator.eq, "<>": operator.ne, "<": operator.lt, "<=": operator.le,
        ">": operator.gt, ">=": operator.ge}
_ASCII_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_ASCII_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def type_name(v):
    """SQL type name of a value: INTEGER, REAL, TEXT or NULL."""
    if v is None:
        return "NULL"
    if isinstance(v, str):
        return "TEXT"
    return "REAL" if isinstance(v, float) else "INTEGER"


def truth(v):
    """True / False / None (NULL) for a condition value; TEXT is an error."""
    if v is None:
        return None
    if isinstance(v, str):
        raise ExecutionError("expected a number, got TEXT")
    return v != 0


def condition(v):
    """WHERE/ON/HAVING rule: only a TRUE value keeps the row."""
    return truth(v) is True


def logic_and(a, b):
    x, y = truth(a), truth(b)
    if x is False or y is False:
        return 0
    return None if x is None or y is None else 1


def logic_or(a, b):
    x, y = truth(a), truth(b)
    if x is True or y is True:
        return 1
    return None if x is None or y is None else 0


def logic_not(a):
    x = truth(a)
    return None if x is None else int(not x)


def compare(op, a, b):
    if a is None or b is None:
        return None
    if isinstance(a, str) != isinstance(b, str):
        raise ExecutionError("cannot compare TEXT with a number")
    return 1 if _CMP[op](a, b) else 0


def _num(v):
    if isinstance(v, str):
        raise ExecutionError("expected a number, got TEXT")
    return v


def _arith(a, b, int_op, float_op):
    _num(a)
    _num(b)
    if a is None or b is None:
        return None
    if isinstance(a, int) and isinstance(b, int):
        return int_op(a, b)
    return float_op(float(a), float(b))


def add(a, b):
    return _arith(a, b, operator.add, operator.add)


def sub(a, b):
    return _arith(a, b, operator.sub, operator.sub)


def mul(a, b):
    return _arith(a, b, operator.mul, operator.mul)


def _int_div(a, b):
    if b == 0:
        return None
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def _int_mod(a, b):
    if b == 0:
        return None
    r = abs(a) % abs(b)
    return -r if a < 0 else r


def div(a, b):
    return _arith(a, b, _int_div, lambda x, y: None if y == 0 else x / y)


def mod(a, b):
    return _arith(a, b, _int_mod, lambda x, y: None if y == 0 else math.fmod(x, y))


def concat(a, b):
    for v in (a, b):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("|| needs TEXT operands")
    return None if a is None or b is None else a + b


def negate(a):
    return None if _num(a) is None else -a


def plus(a):
    return _num(a)


BINARY = {"+": add, "-": sub, "*": mul, "/": div, "%": mod, "||": concat}


@functools.lru_cache(maxsize=256)
def _like_regex(pattern):
    out = []
    for ch in pattern:
        out.append(".*" if ch == "%" else "." if ch == "_" else re.escape(ch))
    return re.compile("".join(out), re.DOTALL)


def like(value, pattern):
    for v in (value, pattern):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("LIKE needs TEXT operands")
    if value is None or pattern is None:
        return None
    return 1 if _like_regex(pattern).fullmatch(value) else 0


def in_list(x, items):
    """``items`` are all evaluated; every one is compared (type errors surface)."""
    result = 0
    for item in items:
        eq = compare("=", x, item)
        if eq == 1:
            result = 1
        elif eq is None and result == 0:
            result = None
    return None if x is None else result


# -- scalar functions: name -> (min args, max args or None, implementation)
def _text_fn(fn):
    def impl(args):
        v = args[0]
        if v is None:
            return None
        if not isinstance(v, str):
            raise ExecutionError("expected TEXT argument")
        return fn(v)
    return impl


def _abs(args):
    v = args[0]
    return None if _num(v) is None else abs(v)


def _typeof(args):
    return type_name(args[0]).lower()


def _coalesce(args):
    return next((v for v in args if v is not None), None)


SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_UPPER))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_LOWER))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


# -- aggregates: each takes the list of non-NULL inputs
def _sum_values(vals):
    for v in vals:
        _num(v)
    if all(isinstance(v, int) for v in vals):
        return sum(vals)
    total = 0.0
    for v in vals:
        total += v
    return total


def agg_sum(vals):
    return _sum_values(vals) if vals else None


def agg_avg(vals):
    return _sum_values(vals) / len(vals) if vals else None


def _extreme(vals, pick):
    if not vals:
        return None
    if len({isinstance(v, str) for v in vals}) > 1:
        raise ExecutionError("MIN/MAX over mixed TEXT and numbers")
    return pick(vals)


AGGREGATE_FUNCS = {
    "SUM": agg_sum,
    "AVG": agg_avg,
    "MIN": lambda vals: _extreme(vals, min),
    "MAX": lambda vals: _extreme(vals, max),
    "COUNT": len,
}
