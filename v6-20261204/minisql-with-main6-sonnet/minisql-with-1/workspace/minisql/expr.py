"""Expression resolution (names, functions, aggregates) and evaluation."""
import math
import re

from .errors import ExecutionError

AGGREGATES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
SCALARS = {"UPPER": 1, "LOWER": 1, "LENGTH": 1, "ABS": 1, "TYPEOF": 1, "COALESCE": None}


def is_num(v):
    return isinstance(v, (int, float))


class Scope:
    """Columns visible to an expression: entries are (qualifier, column, declared name)."""

    def __init__(self, entries=()):
        self.entries = list(entries)

    def lookup(self, qual, name):
        written = f"{qual}.{name}" if qual else name
        hits = [i for i, (q, c, _) in enumerate(self.entries)
                if c == name.lower() and (qual is None or q == qual.lower())]
        if not hits:
            raise ExecutionError(f"no such column: {written}")
        if len(hits) > 1:
            raise ExecutionError(f"ambiguous column name: {written}")
        return hits[0]


def resolve(node, scope, allow_agg=False, in_agg=False):
    """Return a copy of ``node`` with columns as ('ref', i), functions checked."""
    k = node[0]
    r = lambda n, **kw: resolve(n, scope, allow_agg, kw.get("in_agg", in_agg))  # noqa: E731
    if k == "lit":
        return node
    if k == "col":
        return ("ref", scope.lookup(node[1], node[2]))
    if k == "func":
        _, name, args, star, written = node
        if name in AGGREGATES:
            if not allow_agg or in_agg:
                raise ExecutionError(f"misuse of aggregate function {name}")
            if len(args) + star != 1:
                raise ExecutionError(f"wrong number of arguments to {name}")
            return ("agg", name, None if star else r(args[0], in_agg=True))
        if name not in SCALARS:
            raise ExecutionError(f"no such function: {written}")
        want = SCALARS[name]
        if (want is not None and len(args) != want) or not args:
            raise ExecutionError(f"wrong number of arguments to {name}")
        return ("fn", name, [r(a) for a in args])
    if k in ("un", "not"):
        return node[:-1] + (r(node[-1]),)
    if k == "bin":
        return ("bin", node[1], r(node[2]), r(node[3]))
    if k in ("and", "or"):
        return (k, r(node[1]), r(node[2]))
    if k == "isnull":
        return ("isnull", r(node[1]), node[2])
    if k == "in":
        return ("in", r(node[1]), [r(a) for a in node[2]], node[3])
    if k == "between":
        return ("between", r(node[1]), r(node[2]), r(node[3]), node[4])
    if k == "like":
        return ("like", r(node[1]), r(node[2]), node[3])
    raise AssertionError(k)


def refs_outside_agg(node, out):
    """Collect column indexes referenced outside aggregates; True if any aggregate is present."""
    k = node[0]
    if k == "ref":
        out.add(node[1])
        return False
    if k == "agg":
        return True
    if k == "lit":
        return False
    found = False
    for c in node[1:]:
        if isinstance(c, tuple):
            found |= refs_outside_agg(c, out)
        elif isinstance(c, list):
            for x in c:
                found |= refs_outside_agg(x, out)
    return found


def has_agg(node):
    return refs_outside_agg(node, set())


def truth(v):
    """Three-valued truth of a condition operand: True, False or None."""
    if v is None:
        return None
    if not is_num(v):
        raise ExecutionError("condition must be a number")
    return v != 0


def keep(v):
    return truth(v) is True


def compare(op, a, b):
    if a is None or b is None:
        return None
    if is_num(a) != is_num(b):
        raise ExecutionError("cannot compare number with text")
    return int({"=": a == b, "<>": a != b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op])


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


def _num(v):
    if not is_num(v):
        raise ExecutionError("arithmetic requires numbers")
    return v


def arith(op, a, b):
    if a is None or b is None:
        _num(a if a is not None else 0), _num(b if b is not None else 0)
        return None
    _num(a), _num(b)
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if b == 0:
        return None
    both_int = isinstance(a, int) and isinstance(b, int)
    if op == "/":
        if both_int:
            q = abs(a) // abs(b)
            return q if (a >= 0) == (b >= 0) else -q
        return a / b
    if both_int:
        r = abs(a) % abs(b)
        return r if a >= 0 else -r
    return math.fmod(a, b)


def like(s, pat):
    if s is None or pat is None:
        return None
    if not isinstance(s, str) or not isinstance(pat, str):
        raise ExecutionError("LIKE requires text")
    rx = "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pat)
    return int(re.fullmatch(rx, s, re.S) is not None)


def _typename(v):
    return {int: "integer", float: "real", str: "text", type(None): "null"}[type(v)]


def scalar(name, args):
    if name == "TYPEOF":
        return _typename(args[0])
    if name == "COALESCE":
        return next((a for a in args if a is not None), None)
    v = args[0]
    if v is None:
        return None
    if name in ("UPPER", "LOWER", "LENGTH"):
        if not isinstance(v, str):
            raise ExecutionError(f"{name} requires text")
        if name == "LENGTH":
            return len(v)
        tr = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        return v.translate(tr) if name == "UPPER" else v.translate({v: k for k, v in tr.items()})
    return abs(_num(v))


def aggregate(name, vals):
    """Compute an aggregate over a list of argument values (None for COUNT(*) rows is fine)."""
    if name == "COUNT":
        return sum(v is not None for v in vals)
    vals = [v for v in vals if v is not None]
    if name in ("MIN", "MAX"):
        if not vals:
            return None
        if len({is_num(v) for v in vals}) > 1:
            raise ExecutionError("MIN/MAX over mixed types")
        return min(vals) if name == "MIN" else max(vals)
    if not vals:
        return None
    total = 0
    for v in vals:
        total += _num(v)
    return total if name == "SUM" else total / len(vals)


def evaluate(node, row, group=None):
    """Evaluate a resolved node. ``group`` is the list of rows when inside an aggregate query."""
    k = node[0]
    ev = lambda n: evaluate(n, row, group)  # noqa: E731
    if k == "lit":
        return node[1]
    if k == "ref":
        return row[node[1]]
    if k == "agg":
        if node[2] is None:
            return len(group)
        return aggregate(node[1], [evaluate(node[2], g) for g in group])
    if k == "fn":
        return scalar(node[1], [ev(a) for a in node[2]])
    if k == "un":
        v = ev(node[2])
        if v is None:
            return None
        return -_num(v) if node[1] == "-" else _num(v)
    if k == "not":
        t = truth(ev(node[1]))
        return None if t is None else int(not t)
    if k == "and":
        return _and(ev(node[1]), ev(node[2]))
    if k == "or":
        return _or(ev(node[1]), ev(node[2]))
    if k == "isnull":
        return int((ev(node[1]) is None) != node[2])
    if k == "bin":
        op, a, b = node[1], ev(node[2]), ev(node[3])
        if op in ("=", "<>", "<", "<=", ">", ">="):
            return compare(op, a, b)
        if op == "||":
            if a is not None and not isinstance(a, str) or b is not None and not isinstance(b, str):
                raise ExecutionError("|| requires text")
            return None if a is None or b is None else a + b
        return arith(op, a, b)
    if k == "in":
        x = ev(node[1])
        res = [compare("=", x, ev(i)) for i in node[2]] if x is not None else [ev(i) for i in node[2]] and []
        out = None if x is None else 1 if 1 in res else None if None in res else 0
        return out if out is None or not node[3] else 1 - out
    if k == "between":
        x, lo, hi = ev(node[1]), ev(node[2]), ev(node[3])
        out = _and(compare(">=", x, lo), compare("<=", x, hi))
        return out if out is None or not node[4] else 1 - out
    if k == "like":
        out = like(ev(node[1]), ev(node[2]))
        return out if out is None or not node[3] else 1 - out
    raise AssertionError(k)
