"""Expression resolution (names -> column indexes, checks) and evaluation.

Resolved nodes differ from parser nodes: ('col', index), ('func', NAME, args)
for scalar functions and ('agg', NAME, arg | None) for aggregates.
"""

import math
import re

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")
SCALAR_ARITY = {"UPPER": 1, "LOWER": 1, "LENGTH": 1, "ABS": 1, "TYPEOF": 1,
                "COALESCE": None}  # None: one or more

_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


class Source:
    """One table in a FROM clause: qualifier, table and offset in the row."""

    def __init__(self, qual, table, offset):
        self.qual = qual
        self.table = table
        self.offset = offset


class Scope:
    def __init__(self, sources=()):
        self.sources = list(sources)

    def column_names(self):
        return [c.name for s in self.sources for c in s.table.columns]

    def find(self, qual, name):
        """Index of a column in the combined row, or ExecutionError."""
        if qual is not None:
            for s in self.sources:
                if s.qual.lower() == qual.lower():
                    i = s.table.index.get(name.lower())
                    if i is not None:
                        return s.offset + i
                    break
            raise ExecutionError(f"no such column: {qual}.{name}")
        found = [s.offset + s.table.index[name.lower()]
                 for s in self.sources if name.lower() in s.table.index]
        if not found:
            raise ExecutionError(f"no such column: {name}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {name}")
        return found[0]


def type_name(v):
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return "INTEGER"
    if isinstance(v, float):
        return "REAL"
    return "TEXT"


def is_num(v):
    return isinstance(v, (int, float))


# -- resolution ----------------------------------------------------------

def resolve(node, scope, allow_agg=False, in_agg=False):
    t = node[0]
    if t == "lit":
        return node
    if t == "col":
        return ("col", scope.find(node[1], node[2]))
    if t == "func":
        return _resolve_func(node, scope, allow_agg, in_agg)
    rs = lambda n: resolve(n, scope, allow_agg, in_agg)  # noqa: E731
    if t == "un":
        return ("un", node[1], rs(node[2]))
    if t == "not":
        return ("not", rs(node[1]))
    if t == "bin":
        return ("bin", node[1], rs(node[2]), rs(node[3]))
    if t == "isnull":
        return ("isnull", rs(node[1]), node[2])
    if t == "in":
        return ("in", rs(node[1]), [rs(i) for i in node[2]], node[3])
    if t == "between":
        return ("between", rs(node[1]), rs(node[2]), rs(node[3]), node[4])
    if t == "like":
        return ("like", rs(node[1]), rs(node[2]), node[3])
    raise AssertionError(t)


def _resolve_func(node, scope, allow_agg, in_agg):
    written, args = node[1], node[2]
    name = written.upper()
    if name in AGGREGATES:
        if not allow_agg or in_agg:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if args is None:
            if name != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {name}")
            return ("agg", name, None)
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {name}")
        return ("agg", name, resolve(args[0], scope, allow_agg, True))
    if name not in SCALAR_ARITY:
        raise ExecutionError(f"no such function: {written}")
    if args is None:
        raise ExecutionError(f"wrong number of arguments to {name}")
    arity = SCALAR_ARITY[name]
    if (arity is None and not args) or (arity is not None and len(args) != arity):
        raise ExecutionError(f"wrong number of arguments to {name}")
    return ("func", name, [resolve(a, scope, allow_agg, in_agg) for a in args])


def contains_agg(node):
    t = node[0]
    if t == "agg":
        return True
    if t in ("lit", "col"):
        return False
    return any(contains_agg(c) for c in _children(node))


def _children(node):
    t = node[0]
    if t == "un":
        return [node[2]]
    if t == "not" or t == "isnull":
        return [node[1]]
    if t == "bin":
        return [node[2], node[3]]
    if t == "in":
        return [node[1]] + node[2]
    if t == "between":
        return [node[1], node[2], node[3]]
    if t == "like":
        return [node[1], node[2]]
    if t == "func":
        return node[2]
    return []


def column_refs_outside_agg(node):
    """Indexes of columns referenced outside aggregate arguments."""
    t = node[0]
    if t == "col":
        return [node[1]]
    if t in ("lit", "agg"):
        return []
    return [i for c in _children(node) for i in column_refs_outside_agg(c)]


# -- evaluation ----------------------------------------------------------

def truth(v):
    """Three-valued truth of an AND/OR/NOT/WHERE operand: True/False/None."""
    if v is None:
        return None
    if is_num(v):
        return v != 0
    raise ExecutionError("expected a number, got TEXT")


def keep(v):
    """WHERE/ON/HAVING: only TRUE keeps the row."""
    return truth(v) is True


def _bool(b):
    return None if b is None else (1 if b else 0)


def compare(op, a, b):
    if a is None or b is None:
        return None
    if is_num(a) and is_num(b):
        pass
    elif isinstance(a, str) and isinstance(b, str):
        pass
    else:
        raise ExecutionError(f"cannot compare {type_name(a)} with {type_name(b)}")
    if op == "=":
        return 1 if a == b else 0
    if op == "<>":
        return 1 if a != b else 0
    if op == "<":
        return 1 if a < b else 0
    if op == "<=":
        return 1 if a <= b else 0
    if op == ">":
        return 1 if a > b else 0
    return 1 if a >= b else 0


def _and(a, b):
    ta, tb = truth(a), truth(b)
    if ta is False or tb is False:
        return 0
    if ta is None or tb is None:
        return None
    return 1


def _or(a, b):
    ta, tb = truth(a), truth(b)
    if ta is True or tb is True:
        return 1
    if ta is None or tb is None:
        return None
    return 0


def _not(a):
    t = truth(a)
    return None if t is None else (0 if t else 1)


def _arith(op, a, b):
    if (a is not None and not is_num(a)) or (b is not None and not is_num(b)):
        raise ExecutionError(f"operator {op} needs numbers")
    if a is None or b is None:
        return None
    r = _arith_raw(op, a, b)
    if isinstance(r, float) and not math.isfinite(r):
        raise ExecutionError("numeric overflow")
    return r


def _arith_raw(op, a, b):
    both_int = isinstance(a, int) and isinstance(b, int)
    try:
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
            return float(a) / float(b)
        if both_int:
            r = abs(a) % abs(b)
            return -r if a < 0 else r
        return math.fmod(float(a), float(b))
    except OverflowError:
        raise ExecutionError("numeric overflow")


def _like_regex(pattern):
    out = []
    for ch in pattern:
        out.append(".*" if ch == "%" else "." if ch == "_" else re.escape(ch))
    return re.compile("".join(out), re.DOTALL)


def _require_text(*vals):
    for v in vals:
        if v is not None and not isinstance(v, str):
            raise ExecutionError(f"expected TEXT, got {type_name(v)}")


def evaluate(n, row, grp=None):
    """Evaluate a resolved node on a row (and group rows for aggregates)."""
    t = n[0]
    if t == "lit":
        return n[1]
    if t == "col":
        return row[n[1]]
    if t == "bin":
        op = n[1]
        a, b = evaluate(n[2], row, grp), evaluate(n[3], row, grp)
        if op == "AND":
            return _and(a, b)
        if op == "OR":
            return _or(a, b)
        if op == "||":
            _require_text(a, b)
            return None if a is None or b is None else a + b
        if op in ("+", "-", "*", "/", "%"):
            return _arith(op, a, b)
        return compare(op, a, b)
    if t == "un":
        v = evaluate(n[2], row, grp)
        if v is not None and not is_num(v):
            raise ExecutionError(f"unary {n[1]} needs a number")
        return v if v is None or n[1] == "+" else -v
    if t == "not":
        return _not(evaluate(n[1], row, grp))
    if t == "isnull":
        v = evaluate(n[1], row, grp)
        return 1 if (v is None) != n[2] else 0
    if t == "in":
        x = evaluate(n[1], row, grp)
        results = [compare("=", x, evaluate(i, row, grp)) for i in n[2]]
        if x is None:
            r = None
        elif 1 in results:
            r = 1
        elif None in results:
            r = None
        else:
            r = 0
        return _not(r) if n[3] else r
    if t == "between":
        x, lo, hi = (evaluate(c, row, grp) for c in n[1:4])
        r = _and(compare(">=", x, lo), compare("<=", x, hi))
        return _not(r) if n[4] else r
    if t == "like":
        s, p = evaluate(n[1], row, grp), evaluate(n[2], row, grp)
        _require_text(s, p)
        if s is None or p is None:
            return None
        r = 1 if _like_regex(p).fullmatch(s) else 0
        return (1 - r) if n[3] else r
    if t == "func":
        return _scalar(n[1], [evaluate(a, row, grp) for a in n[2]])
    if t == "agg":
        return _aggregate(n[1], n[2], grp)
    raise AssertionError(t)


def _scalar(name, args):
    if name == "COALESCE":
        return next((a for a in args if a is not None), None)
    v = args[0]
    if name == "TYPEOF":
        return type_name(v).lower() if v is not None else "null"
    if v is None:
        return None
    if name in ("UPPER", "LOWER", "LENGTH"):
        _require_text(v)
        if name == "LENGTH":
            return len(v)
        return v.translate(_UPPER if name == "UPPER" else _LOWER)
    if not is_num(v):
        raise ExecutionError(f"ABS needs a number, got {type_name(v)}")
    return abs(v)


def _aggregate(name, arg, grp):
    if arg is None:
        return len(grp)
    vals = [v for v in (evaluate(arg, r, None) for r in grp) if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("SUM", "AVG"):
        if not all(is_num(v) for v in vals):
            raise ExecutionError(f"{name} needs numbers")
        try:
            total = 0
            for v in vals:
                total += v
            if name == "SUM":
                return total
            return total / len(vals)
        except OverflowError:
            raise ExecutionError("numeric overflow")
    if all(is_num(v) for v in vals) or all(isinstance(v, str) for v in vals):
        return min(vals) if name == "MIN" else max(vals)
    raise ExecutionError(f"{name} over mixed types")
