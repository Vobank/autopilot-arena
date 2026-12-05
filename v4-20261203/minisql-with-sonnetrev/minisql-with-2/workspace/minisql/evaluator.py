"""Name resolution (binding) and evaluation of expression trees.

``bind`` turns parser nodes into bound nodes: ``('col', q, n)`` becomes ``('slot', i)``
(an index into the combined row) and aggregate calls become ``('agg', NAME, arg)``.
``ev`` evaluates a bound node against a row (and, for aggregates, a list of rows).
"""
import math
import string

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")
_UPPER = str.maketrans(string.ascii_lowercase, string.ascii_uppercase)
_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
# scalar function name -> (min args, max args or None)
SCALARS = {"UPPER": (1, 1), "LOWER": (1, 1), "LENGTH": (1, 1), "ABS": (1, 1),
           "TYPEOF": (1, 1), "COALESCE": (1, None)}


def is_number(v):
    return isinstance(v, (int, float))


def type_name(v):
    return {int: "INTEGER", float: "REAL", str: "TEXT"}[type(v)]


# -- scopes ------------------------------------------------------------
class Scope:
    """FROM-clause tables as (qualifier_lower, table, slot_offset) entries."""

    def __init__(self, entries):
        self.entries = entries
        self.flat = [c for _, t, _ in entries for c in t.columns]

    def resolve(self, qualifier, name):
        key = name.lower()
        if qualifier is None:
            text = name
            hits = [off + i for _, t, off in self.entries
                    for i, c in enumerate(t.columns) if c.key == key]
        else:
            text = f"{qualifier}.{name}"
            q = qualifier.lower()
            hits = [off + i for qq, t, off in self.entries if qq == q
                    for i, c in enumerate(t.columns) if c.key == key]
        if not hits:
            raise ExecutionError(f"no such column: {text}")
        if len(hits) > 1:
            raise ExecutionError(f"ambiguous column name: {text}")
        return hits[0]


# -- binding -----------------------------------------------------------
def bind(n, scope, agg_ok=False, in_agg=False):
    t = n[0]
    if t == "lit":
        return n
    if t == "col":
        return ("slot", scope.resolve(n[1], n[2]))
    if t == "func":
        return _bind_func(n, scope, agg_ok, in_agg)

    def b(x):
        return bind(x, scope, agg_ok, in_agg)

    if t in ("neg", "pos", "not"):
        return (t, b(n[1]))
    if t == "bin":
        return (t, n[1], b(n[2]), b(n[3]))
    if t == "isnull":
        return (t, b(n[1]), n[2])
    if t == "in":
        return (t, b(n[1]), [b(x) for x in n[2]], n[3])
    if t == "between":
        return (t, b(n[1]), b(n[2]), b(n[3]), n[4])
    if t == "like":
        return (t, b(n[1]), b(n[2]), n[3])
    raise AssertionError(t)


def _bind_func(n, scope, agg_ok, in_agg):
    _, name, args, star = n
    up = name.upper()
    count = len(args) + (1 if star else 0)
    if up in AGGREGATES:
        if count != 1 or (star and up != "COUNT"):
            raise ExecutionError(f"wrong number of arguments to {up}")
        if not agg_ok or in_agg:
            raise ExecutionError(f"misuse of aggregate function {up}")
        return ("agg", up, None if star else bind(args[0], scope, agg_ok, True))
    if up not in SCALARS:
        raise ExecutionError(f"no such function: {name}")
    lo, hi = SCALARS[up]
    if star or count < lo or (hi is not None and count > hi):
        raise ExecutionError(f"wrong number of arguments to {up}")
    return ("func", up, [bind(a, scope, agg_ok, in_agg) for a in args])


def children(n):
    t = n[0]
    if t in ("neg", "pos", "not", "isnull"):
        return [n[1]]
    if t == "bin":
        return [n[2], n[3]]
    if t == "in":
        return [n[1]] + n[2]
    if t == "between":
        return [n[1], n[2], n[3]]
    if t == "like":
        return [n[1], n[2]]
    if t == "func":
        return n[2]
    return []


def contains_agg(n):
    return n[0] == "agg" or any(contains_agg(c) for c in children(n))


def check_grouped(n, allowed):
    """Raise unless every column outside an aggregate is a bare GROUP BY column."""
    if n[0] == "agg":
        return
    if n[0] == "slot" and n[1] not in allowed:
        raise ExecutionError("column must appear in GROUP BY or inside an aggregate")
    for c in children(n):
        check_grouped(c, allowed)


# -- operators ---------------------------------------------------------
def _need_numbers(*vals):
    for v in vals:
        if v is not None and not is_number(v):
            raise ExecutionError("arithmetic requires numbers")


def _both(f):
    def op(a, b):
        _need_numbers(a, b)
        if a is None or b is None:
            return None
        return f(a, b)
    return op


def _div(a, b):
    if b == 0:
        return None
    if isinstance(a, int) and isinstance(b, int):
        q = abs(a) // abs(b)
        return q if (a < 0) == (b < 0) else -q
    return a / b


def _mod(a, b):
    if b == 0:
        return None
    if isinstance(a, int) and isinstance(b, int):
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    return math.fmod(a, b)


def _concat(a, b):
    for v in (a, b):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("|| requires text")
    return None if a is None or b is None else a + b


def compare(a, b):
    """Three-way comparison (-1/0/1), or None when either side is NULL."""
    if a is None or b is None:
        return None
    if isinstance(a, str) != isinstance(b, str):
        raise ExecutionError("cannot compare number with text")
    return (a > b) - (a < b)


def _cmp_op(test):
    def op(a, b):
        c = compare(a, b)
        return None if c is None else int(test(c))
    return op


def _truth(v):
    if v is not None and not is_number(v):
        raise ExecutionError("boolean operand must be a number")
    return v


def and3(a, b):
    _truth(a), _truth(b)
    if a == 0 and a is not None or b == 0 and b is not None:
        return 0
    return None if a is None or b is None else 1


def or3(a, b):
    _truth(a), _truth(b)
    if a is not None and a != 0 or b is not None and b != 0:
        return 1
    return None if a is None or b is None else 0


def not3(a):
    _truth(a)
    return None if a is None else int(a == 0)


def truthy(v):
    """WHERE/ON/HAVING semantics: keep only a nonzero number."""
    if v is None:
        return False
    if not is_number(v):
        raise ExecutionError("condition must be a number")
    return v != 0


BINOPS = {
    "+": _both(lambda a, b: a + b),
    "-": _both(lambda a, b: a - b),
    "*": _both(lambda a, b: a * b),
    "/": _both(_div),
    "%": _both(_mod),
    "||": _concat,
    "=": _cmp_op(lambda c: c == 0),
    "<>": _cmp_op(lambda c: c != 0),
    "<": _cmp_op(lambda c: c < 0),
    "<=": _cmp_op(lambda c: c <= 0),
    ">": _cmp_op(lambda c: c > 0),
    ">=": _cmp_op(lambda c: c >= 0),
    "and": and3,
    "or": or3,
}

def _like_match(s, p):
    """Linear-memory wildcard match (% any run, _ one char) without regex backtracking."""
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
            si, pi = mark, star + 1
        else:
            return False
    while pi < len(p) and p[pi] == "%":
        pi += 1
    return pi == len(p)


def _like(s, p):
    for v in (s, p):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("LIKE requires text")
    if s is None or p is None:
        return None
    return int(_like_match(s, p))


def _text_fn(f):
    def fn(v):
        if v is None:
            return None
        if not isinstance(v, str):
            raise ExecutionError("function requires text")
        return f(v)
    return fn


def _abs(v):
    _need_numbers(v)
    return None if v is None else abs(v)


def _typeof(v):
    return "null" if v is None else {int: "integer", float: "real", str: "text"}[type(v)]


_SCALAR_FUNCS = {
    "UPPER": _text_fn(lambda s: s.translate(_UPPER)),
    "LOWER": _text_fn(lambda s: s.translate(_LOWER)),
    "LENGTH": _text_fn(len),
    "ABS": _abs,
    "TYPEOF": _typeof,
}


def _aggregate(name, arg, rows):
    if arg is None:
        return len(rows)
    vals = [v for v in (ev(arg, r, None) for r in rows) if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("SUM", "AVG"):
        _need_numbers(*vals)
        total = 0
        for v in vals:
            total += v
        if name == "AVG":
            return float(total / len(vals))
        return float(total) if any(isinstance(v, float) for v in vals) else total
    texts = sum(isinstance(v, str) for v in vals)
    if 0 < texts < len(vals):
        raise ExecutionError("cannot mix numbers and text in " + name)
    return min(vals) if name == "MIN" else max(vals)


def ev(n, row, group):
    """Evaluate bound node ``n``; ``group`` is the list of rows for aggregates."""
    t = n[0]
    if t == "lit":
        return n[1]
    if t == "slot":
        return row[n[1]]
    if t == "bin":
        return BINOPS[n[1]](ev(n[2], row, group), ev(n[3], row, group))
    if t in ("neg", "pos"):
        v = ev(n[1], row, group)
        _need_numbers(v)
        return -v if t == "neg" and v is not None else v
    if t == "not":
        return not3(ev(n[1], row, group))
    if t == "isnull":
        return int((ev(n[1], row, group) is None) != n[2])
    if t == "in":
        x = ev(n[1], row, group)
        cmps = [compare(x, ev(i, row, group)) for i in n[2]]
        if x is None:
            result = None
        elif 0 in cmps:
            result = 1
        else:
            result = None if None in cmps else 0
        return not3(result) if n[3] else result
    if t == "between":
        x, lo, hi = (ev(c, row, group) for c in n[1:4])
        result = and3(BINOPS[">="](x, lo), BINOPS["<="](x, hi))
        return not3(result) if n[4] else result
    if t == "like":
        result = _like(ev(n[1], row, group), ev(n[2], row, group))
        return not3(result) if n[3] else result
    if t == "func":
        args = [ev(a, row, group) for a in n[2]]
        if n[1] == "COALESCE":
            return next((a for a in args if a is not None), None)
        return _SCALAR_FUNCS[n[1]](args[0])
    if t == "agg":
        return _aggregate(n[1], n[2], group)
    raise AssertionError(t)
