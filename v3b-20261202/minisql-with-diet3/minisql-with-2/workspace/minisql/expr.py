"""Expression binding (name resolution) and evaluation.

``bind`` rewrites a parsed expression: column references become ``('slot', i)``
and aggregate calls become ``('agg', NAME, arg)``; all name/function errors are
raised there, before any row is processed. ``evaluate`` runs a bound tree
against a row (a tuple) and, for aggregate queries, a group (list of rows).
"""

import math
import re

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")
SCALAR_ARITY = {"UPPER": 1, "LOWER": 1, "LENGTH": 1, "ABS": 1, "TYPEOF": 1}
_LOWER_TO_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_UPPER_TO_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def is_number(v):
    return isinstance(v, (int, float))


def type_name(v):
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return "INTEGER"
    if isinstance(v, float):
        return "REAL"
    return "TEXT"


# -- binding -------------------------------------------------------------
def contains_aggregate(node):
    """True if the parsed expression calls an aggregate function."""
    kind = node[0]
    if kind == "func":
        return node[1].upper() in AGGREGATES or any(contains_aggregate(a) for a in node[2])
    if kind in ("lit", "col"):
        return False
    return any(contains_aggregate(c) for c in _children(node))


def _children(node):
    kind = node[0]
    if kind in ("un", "not"):
        return [node[-1]] if kind == "not" else [node[2]]
    if kind == "bin":
        return [node[2], node[3]]
    if kind in ("and", "or"):
        return [node[1], node[2]]
    if kind == "isnull":
        return [node[1]]
    if kind == "in":
        return [node[1]] + list(node[2])
    if kind == "between":
        return [node[1], node[2], node[3]]
    if kind == "like":
        return [node[1], node[2]]
    if kind == "agg":
        return [] if node[2] is None else [node[2]]
    if kind == "func":
        return list(node[2])
    return []


def resolve_column(scope, qual, name):
    """Index of a column in ``scope`` (list of (qualifier, column, declared))."""
    full = name if qual is None else f"{qual}.{name}"
    found = [i for i, (q, c, _) in enumerate(scope)
             if c == name.lower() and (qual is None or q == qual.lower())]
    if not found:
        raise ExecutionError(f"no such column: {full}")
    if len(found) > 1:
        raise ExecutionError(f"ambiguous column name: {full}")
    return found[0]


def bind(node, scope, allow_agg=False, in_agg=False):
    kind = node[0]
    if kind == "lit":
        return node
    if kind == "col":
        return ("slot", resolve_column(scope, node[1], node[2]))
    if kind == "func":
        return _bind_func(node, scope, allow_agg, in_agg)
    if kind == "un":
        return ("un", node[1], bind(node[2], scope, allow_agg, in_agg))
    if kind == "bin":
        return ("bin", node[1], bind(node[2], scope, allow_agg, in_agg),
                bind(node[3], scope, allow_agg, in_agg))
    if kind in ("and", "or"):
        return (kind, bind(node[1], scope, allow_agg, in_agg), bind(node[2], scope, allow_agg, in_agg))
    if kind == "not":
        return ("not", bind(node[1], scope, allow_agg, in_agg))
    if kind == "isnull":
        return ("isnull", bind(node[1], scope, allow_agg, in_agg), node[2])
    if kind == "in":
        return ("in", bind(node[1], scope, allow_agg, in_agg),
                [bind(i, scope, allow_agg, in_agg) for i in node[2]], node[3])
    if kind == "between":
        return ("between",) + tuple(bind(c, scope, allow_agg, in_agg) for c in node[1:4]) + (node[4],)
    if kind == "like":
        return ("like", bind(node[1], scope, allow_agg, in_agg),
                bind(node[2], scope, allow_agg, in_agg), node[3])
    raise AssertionError(kind)


def _bind_func(node, scope, allow_agg, in_agg):
    _, name, args, star = node
    upper = name.upper()
    if upper in AGGREGATES:
        if not allow_agg or in_agg:
            raise ExecutionError(f"misuse of aggregate function {upper}")
        if star:
            if upper != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {upper}")
            return ("agg", upper, None)
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {upper}")
        return ("agg", upper, bind(args[0], scope, allow_agg, True))
    if upper not in SCALAR_ARITY and upper != "COALESCE":
        raise ExecutionError(f"no such function: {name}")
    if star or (len(args) != SCALAR_ARITY[upper] if upper != "COALESCE" else not args):
        raise ExecutionError(f"wrong number of arguments to {upper}")
    return ("func", upper, [bind(a, scope, allow_agg, in_agg) for a in args])


def slots_outside_aggregates(node, out):
    """Collect slot indexes used outside aggregate calls into ``out``."""
    if node[0] == "slot":
        out.add(node[1])
    elif node[0] != "agg":
        for child in _children(node):
            slots_outside_aggregates(child, out)
    return out


# -- evaluation ----------------------------------------------------------
def truth(v):
    """Three-valued truth of an AND/OR/NOT operand: True, False or None."""
    if v is None:
        return None
    if isinstance(v, str):
        raise ExecutionError("expected a number, got TEXT")
    return v != 0


def keep(v):
    """WHERE/ON/HAVING: True only for a nonzero number."""
    return truth(v) is True


def _bool(b):
    return None if b is None else (1 if b else 0)


def compare(a, b):
    """-1/0/1, or None if either side is NULL."""
    if a is None or b is None:
        return None
    if is_number(a) and is_number(b) or isinstance(a, str) and isinstance(b, str):
        return (a > b) - (a < b)
    raise ExecutionError(f"cannot compare {type_name(a)} with {type_name(b)}")


_LIKE_CACHE = {}


def like_regex(pattern):
    rx = _LIKE_CACHE.get(pattern)
    if rx is None:
        parts = ["%" == c and ".*" or "_" == c and "." or re.escape(c) for c in pattern]
        rx = _LIKE_CACHE[pattern] = re.compile("".join(parts), re.DOTALL)
    return rx


def _arith(op, a, b):
    if a is None or b is None:
        return None
    if not (is_number(a) and is_number(b)):
        raise ExecutionError(f"operator {op} needs numbers")
    both_int = isinstance(a, int) and isinstance(b, int)
    if op in "/%" and b == 0:
        return None
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if both_int:
        q = abs(a) // abs(b)
        if op == "/":
            return q if (a < 0) == (b < 0) else -q
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    if op == "/":
        return float(a) / float(b)
    return math.fmod(float(a), float(b))


def evaluate(node, row, group=None):
    kind = node[0]
    if kind == "lit":
        return node[1]
    if kind == "slot":
        return row[node[1]]
    if kind == "bin":
        op = node[1]
        a = evaluate(node[2], row, group)
        b = evaluate(node[3], row, group)
        if op in "+-*/%":
            return _arith(op, a, b)
        if op == "||":
            if a is None or b is None:
                return None
            if not (isinstance(a, str) and isinstance(b, str)):
                raise ExecutionError("|| needs TEXT operands")
            return a + b
        c = compare(a, b)
        if c is None:
            return None
        return int({"=": c == 0, "<>": c != 0, "<": c < 0, "<=": c <= 0,
                    ">": c > 0, ">=": c >= 0}[op])
    if kind == "and":
        a = truth(evaluate(node[1], row, group))
        b = truth(evaluate(node[2], row, group))
        if a is False or b is False:
            return 0
        return None if a is None or b is None else 1
    if kind == "or":
        a = truth(evaluate(node[1], row, group))
        b = truth(evaluate(node[2], row, group))
        if a is True or b is True:
            return 1
        return None if a is None or b is None else 0
    if kind == "not":
        t = truth(evaluate(node[1], row, group))
        return None if t is None else int(not t)
    if kind == "un":
        v = evaluate(node[2], row, group)
        if v is None:
            return None
        if not is_number(v):
            raise ExecutionError("unary operator needs a number")
        return -v if node[1] == "-" else v
    if kind == "isnull":
        return int((evaluate(node[1], row, group) is None) != node[2])
    if kind == "in":
        x = evaluate(node[1], row, group)
        found = saw_null = False
        for item in node[2]:
            c = compare(x, evaluate(item, row, group))
            if c is None:
                saw_null = True
            elif c == 0:
                found = True
        if x is None:
            result = None
        elif found:
            result = 1
        else:
            result = None if saw_null else 0
        return _negate(result, node[3])
    if kind == "between":
        x = evaluate(node[1], row, group)
        lo = compare(x, evaluate(node[2], row, group))
        hi = compare(x, evaluate(node[3], row, group))
        ge = _bool(None if lo is None else lo >= 0)
        le = _bool(None if hi is None else hi <= 0)
        if ge == 0 or le == 0:
            result = 0
        else:
            result = None if ge is None or le is None else 1
        return _negate(result, node[4])
    if kind == "like":
        s = evaluate(node[1], row, group)
        p = evaluate(node[2], row, group)
        if s is None or p is None:
            return None
        if not (isinstance(s, str) and isinstance(p, str)):
            raise ExecutionError("LIKE needs TEXT operands")
        return _negate(int(like_regex(p).fullmatch(s) is not None), node[3])
    if kind == "func":
        return _scalar(node[1], [evaluate(a, row, group) for a in node[2]])
    if kind == "agg":
        return _aggregate(node, group)
    raise AssertionError(kind)


def _negate(result, neg):
    if neg and result is not None:
        return 1 - result
    return result


def _scalar(name, args):
    if name == "COALESCE":
        return next((a for a in args if a is not None), None)
    v = args[0]
    if name == "TYPEOF":
        return type_name(v).lower() if v is not None else "null"
    if v is None:
        return None
    if name == "ABS":
        if not is_number(v):
            raise ExecutionError("ABS needs a number")
        return abs(v)
    if not isinstance(v, str):
        raise ExecutionError(f"{name} needs TEXT")
    if name == "UPPER":
        return v.translate(_LOWER_TO_UPPER)
    if name == "LOWER":
        return v.translate(_UPPER_TO_LOWER)
    return len(v)


def _aggregate(node, group):
    _, name, arg = node
    if arg is None:
        return len(group)
    values = [v for v in (evaluate(arg, row) for row in group) if v is not None]
    if name == "COUNT":
        return len(values)
    if not values:
        return None
    if name in ("MIN", "MAX"):
        if not (all(is_number(v) for v in values) or all(isinstance(v, str) for v in values)):
            raise ExecutionError(f"{name} needs all numbers or all text")
        return min(values) if name == "MIN" else max(values)
    if not all(is_number(v) for v in values):
        raise ExecutionError(f"{name} needs numbers")
    total = sum(values)
    if name == "SUM":
        return total if all(isinstance(v, int) for v in values) else float(total)
    return total / len(values)
