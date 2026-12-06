"""Expression resolution (names, functions) and evaluation.

``resolve`` rewrites parser nodes into executable ones: columns become
``('idx', i)``, scalar calls ``('scalar', NAME, args)`` and aggregates
``('agg', NAME, arg_or_None)``.
"""

import math

from .errors import ExecutionError

AGGREGATES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
SCALARS = {"UPPER": 1, "LOWER": 1, "LENGTH": 1, "ABS": 1, "TYPEOF": 1, "COALESCE": None}


class Scope:
    """Columns visible to an expression: a list of (qualifier, column names)."""

    def __init__(self):
        self.sources = []   # (qualifier lower, [declared names], offset)
        self.width = 0

    def add(self, qualifier, names):
        self.sources.append((qualifier.lower(), list(names), self.width))
        self.width += len(names)

    def names(self):
        return [n for _, ns, _ in self.sources for n in ns]

    def lookup(self, qual, name):
        written = name if qual is None else "%s.%s" % (qual, name)
        low = name.lower()
        found = []
        for q, names, off in self.sources:
            if qual is not None and q != qual.lower():
                continue
            for k, n in enumerate(names):
                if n.lower() == low:
                    found.append(off + k)
        if not found:
            raise ExecutionError("no such column: " + written)
        if len(found) > 1:
            raise ExecutionError("ambiguous column name: " + written)
        return found[0]


def resolve(node, scope, agg_ok=False, in_agg=False):
    tag = node[0]
    if tag == "lit":
        return node
    if tag == "col":
        if scope is None:
            raise ExecutionError("no such column: " + (node[2] if node[1] is None else "%s.%s" % (node[1], node[2])))
        return ("idx", scope.lookup(node[1], node[2]))
    if tag == "func":
        _, name, args, star = node
        up = name.upper()
        if up in AGGREGATES:
            if not agg_ok or in_agg:
                raise ExecutionError("misuse of aggregate function " + up)
            if star:
                if up != "COUNT":
                    raise ExecutionError("wrong number of arguments to " + up)
                return ("agg", up, None)
            if len(args) != 1:
                raise ExecutionError("wrong number of arguments to " + up)
            return ("agg", up, resolve(args[0], scope, agg_ok, True))
        if up in SCALARS:
            need = SCALARS[up]
            if star or (len(args) != need if need else len(args) < 1):
                raise ExecutionError("wrong number of arguments to " + up)
            return ("scalar", up, [resolve(a, scope, agg_ok, in_agg) for a in args])
        raise ExecutionError("no such function: " + name)
    if tag in ("neg", "pos", "not"):
        return (tag, resolve(node[1], scope, agg_ok, in_agg))
    if tag == "isnull":
        return ("isnull", resolve(node[1], scope, agg_ok, in_agg), node[2])
    if tag == "bin":
        return ("bin", node[1], resolve(node[2], scope, agg_ok, in_agg), resolve(node[3], scope, agg_ok, in_agg))
    if tag in ("and", "or"):
        return (tag, resolve(node[1], scope, agg_ok, in_agg), resolve(node[2], scope, agg_ok, in_agg))
    if tag == "in":
        return ("in", resolve(node[1], scope, agg_ok, in_agg),
                [resolve(x, scope, agg_ok, in_agg) for x in node[2]], node[3])
    if tag == "between":
        return ("between",) + tuple(resolve(x, scope, agg_ok, in_agg) for x in node[1:4]) + (node[4],)
    if tag == "like":
        return ("like", resolve(node[1], scope, agg_ok, in_agg), resolve(node[2], scope, agg_ok, in_agg), node[3])
    raise AssertionError(tag)


def walk(node, into_agg=True):
    """Yield every resolved node (optionally not descending into aggregates)."""
    yield node
    tag = node[0]
    if tag == "agg":
        if into_agg and node[2] is not None:
            yield from walk(node[2], into_agg)
        return
    kids = []
    if tag in ("neg", "pos", "not", "isnull"):
        kids = [node[1]]
    elif tag == "bin":
        kids = node[2:4]
    elif tag in ("and", "or"):
        kids = node[1:3]
    elif tag == "scalar":
        kids = node[2]
    elif tag == "in":
        kids = [node[1]] + node[2]
    elif tag == "between":
        kids = node[1:4]
    elif tag == "like":
        kids = node[1:3]
    for k in kids:
        yield from walk(k, into_agg)


def has_agg(node):
    return any(n[0] == "agg" for n in walk(node))


# -- evaluation --------------------------------------------------------------

def is_num(v):
    return isinstance(v, (int, float))


def type_name(v):
    if v is None:
        return "null"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "real"
    return "text"


def truthy(v):
    if v is None:
        return False
    if isinstance(v, str):
        raise ExecutionError("condition must be a number, got text")
    return v != 0


def _bool3(v):
    if v is None:
        return None
    if isinstance(v, str):
        raise ExecutionError("expected a number, got text")
    return v != 0


def compare(op, a, b):
    if a is None or b is None:
        return None
    if is_num(a) != is_num(b):
        raise ExecutionError("cannot compare number with text")
    if op == "=":
        r = a == b
    elif op == "<>":
        r = a != b
    elif op == "<":
        r = a < b
    elif op == "<=":
        r = a <= b
    elif op == ">":
        r = a > b
    else:
        r = a >= b
    return 1 if r else 0


def _and(a, b):
    if a is False or b is False:
        return 0
    if a is None or b is None:
        return None
    return 1


def arith(op, a, b):
    if (a is not None and not is_num(a)) or (b is not None and not is_num(b)):
        raise ExecutionError("arithmetic needs numbers")
    if a is None or b is None:
        return None
    try:
        ints = isinstance(a, int) and isinstance(b, int)
        if op == "+":
            return a + b if ints else float(a) + float(b)
        if op == "-":
            return a - b if ints else float(a) - float(b)
        if op == "*":
            return a * b if ints else float(a) * float(b)
        if b == 0:
            return None
        if op == "/":
            if ints:
                q = abs(a) // abs(b)
                return q if (a < 0) == (b < 0) else -q
            return float(a) / float(b)
        if ints:
            r = abs(a) % abs(b)
            return -r if a < 0 else r
        return math.fmod(a, b)
    except (OverflowError, ValueError):
        raise ExecutionError("numeric overflow")


def like(s, pattern):
    """SQL LIKE: ``%`` any sequence, ``_`` one character (linear-ish, no regex backtracking)."""
    si = pi = 0
    star = -1
    mark = 0
    while si < len(s):
        if pi < len(pattern) and pattern[pi] == "%":
            star, mark = pi, si
            pi += 1
        elif pi < len(pattern) and (pattern[pi] == "_" or pattern[pi] == s[si]):
            pi += 1
            si += 1
        elif star >= 0:
            mark += 1
            si = mark
            pi = star + 1
        else:
            return False
    while pi < len(pattern) and pattern[pi] == "%":
        pi += 1
    return pi == len(pattern)


_UP = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_LOW = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def scalar(name, args):
    if name == "TYPEOF":
        return type_name(args[0])
    if name == "COALESCE":
        return next((a for a in args if a is not None), None)
    v = args[0]
    if v is None:
        return None
    if name == "ABS":
        if not is_num(v):
            raise ExecutionError("ABS needs a number")
        return abs(v)
    if not isinstance(v, str):
        raise ExecutionError("%s needs text" % name)
    if name == "UPPER":
        return v.translate(_UP)
    if name == "LOWER":
        return v.translate(_LOW)
    return len(v)


def aggregate(name, argnode, rows):
    if argnode is None:
        return len(rows)
    vals = [v for v in (ev(argnode, r, None) for r in rows) if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("MIN", "MAX"):
        if len({is_num(v) for v in vals}) > 1:
            raise ExecutionError("%s over mixed types" % name)
        return min(vals) if name == "MIN" else max(vals)
    if not all(is_num(v) for v in vals):
        raise ExecutionError("%s needs numbers" % name)
    try:
        if all(isinstance(v, int) for v in vals):
            total = sum(vals)
        else:
            total = 0.0
            for v in vals:
                total += float(v)
        return total if name == "SUM" else total / len(vals)
    except OverflowError:
        raise ExecutionError("numeric overflow")


def ev(node, row, grp):
    """Evaluate a resolved node. ``grp`` is the list of group rows in
    aggregate mode (``row`` is then the representative row), else None."""
    tag = node[0]
    if tag == "lit":
        return node[1]
    if tag == "idx":
        return row[node[1]]
    if tag == "agg":
        return aggregate(node[1], node[2], grp)
    if tag == "bin":
        op = node[1]
        a, b = ev(node[2], row, grp), ev(node[3], row, grp)
        if op == "||":
            for v in (a, b):
                if v is not None and not isinstance(v, str):
                    raise ExecutionError("|| needs text")
            return None if a is None or b is None else a + b
        if op in ("+", "-", "*", "/", "%"):
            return arith(op, a, b)
        return compare(op, a, b)
    if tag == "and":
        a, b = _bool3(ev(node[1], row, grp)), _bool3(ev(node[2], row, grp))
        return _and(a, b)
    if tag == "or":
        a, b = _bool3(ev(node[1], row, grp)), _bool3(ev(node[2], row, grp))
        if a is True or b is True:
            return 1
        return None if a is None or b is None else 0
    if tag == "not":
        a = _bool3(ev(node[1], row, grp))
        return None if a is None else (0 if a else 1)
    if tag in ("neg", "pos"):
        v = ev(node[1], row, grp)
        if v is not None and not is_num(v):
            raise ExecutionError("unary operator needs a number")
        return -v if tag == "neg" and v is not None else v
    if tag == "isnull":
        r = ev(node[1], row, grp) is None
        return 1 if r != node[2] else 0
    if tag == "scalar":
        return scalar(node[1], [ev(a, row, grp) for a in node[2]])
    if tag == "in":
        x = ev(node[1], row, grp)
        results = [compare("=", x, ev(i, row, grp)) for i in node[2]]
        if 1 in results:
            r = 1
        elif None in results:
            r = None
        else:
            r = 0
        if node[3] and r is not None:
            r = 1 - r
        return r
    if tag == "between":
        x, lo, hi = (ev(n, row, grp) for n in node[1:4])
        a, b = compare(">=", x, lo), compare("<=", x, hi)
        r = _and(None if a is None else bool(a), None if b is None else bool(b))
        if node[4] and r is not None:
            r = 1 - r
        return r
    if tag == "like":
        s, p = ev(node[1], row, grp), ev(node[2], row, grp)
        for v in (s, p):
            if v is not None and not isinstance(v, str):
                raise ExecutionError("LIKE needs text")
        if s is None or p is None:
            return None
        r = 1 if like(s, p) else 0
        return 1 - r if node[3] else r
    raise AssertionError(tag)
