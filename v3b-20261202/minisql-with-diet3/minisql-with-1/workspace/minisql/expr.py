"""Expression binding (name resolution, checked before execution) and evaluation.

Bound nodes: ('lit', v) ('slot', i) ('agg', i) ('fn', name, args) plus the parser's
operator nodes with bound children.
"""
import math

from .errors import ExecutionError

AGGREGATES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
_ASCII_UP = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
_ASCII_LOW = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def is_num(v):
    return isinstance(v, (int, float))


def type_name(v):
    if v is None:
        return "null"
    return "integer" if isinstance(v, int) else "real" if isinstance(v, float) else "text"


# ---------------------------------------------------------------------------
# scalar functions: name -> (min args, max args or None, implementation)
def _text_fn(f):
    def run(v):
        if v is None:
            return None
        if not isinstance(v, str):
            raise ExecutionError("expected TEXT argument")
        return f(v)
    return run


def _abs(v):
    if v is None:
        return None
    if not is_num(v):
        raise ExecutionError("ABS needs a number")
    return abs(v)


def _coalesce(*args):
    for a in args:
        if a is not None:
            return a
    return None


FUNCS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_UP))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_LOW))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, type_name),
    "COALESCE": (1, None, _coalesce),
}


# ---------------------------------------------------------------------------
class Ctx:
    """Binding context. ``scope`` is a list of (qualifier, column, declared) per slot."""

    def __init__(self, scope, aggs=None, group_slots=None):
        self.scope = scope
        self.aggs = aggs                # list collecting aggregate specs; None = forbidden
        self.group_slots = group_slots  # set of slots allowed outside aggregates; None = no check


def resolve(ctx, qual, name, written):
    hits = [i for i, (q, c, _d) in enumerate(ctx.scope)
            if c == name and (qual is None or q == qual)]
    if not hits:
        raise ExecutionError(f"no such column: {written}")
    if len(hits) > 1:
        raise ExecutionError(f"ambiguous column name: {written}")
    return hits[0]


def bind(node, ctx, in_agg=False):
    k = node[0]
    if k == "lit":
        return node
    if k == "col":
        i = resolve(ctx, node[1], node[2], node[3])
        if ctx.group_slots is not None and not in_agg and i not in ctx.group_slots:
            raise ExecutionError(f"column must appear in GROUP BY or an aggregate: {node[3]}")
        return ("slot", i)
    if k == "func":
        _, name, args, star, written = node
        if name in AGGREGATES:
            if ctx.aggs is None or in_agg:
                raise ExecutionError(f"misuse of aggregate function {name}")
            if star:
                if name != "COUNT":
                    raise ExecutionError(f"wrong number of arguments to {name}")
                ctx.aggs.append((name, None))
            else:
                if len(args) != 1:
                    raise ExecutionError(f"wrong number of arguments to {name}")
                ctx.aggs.append((name, bind(args[0], ctx, True)))
            return ("agg", len(ctx.aggs) - 1)
        spec = FUNCS.get(name)
        if spec is None:
            raise ExecutionError(f"no such function: {written}")
        lo, hi, _f = spec
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        return ("fn", name, [bind(a, ctx, in_agg) for a in args])
    if k == "not":
        return (k, bind(node[1], ctx, in_agg))
    if k == "un":
        return (k, node[1], bind(node[2], ctx, in_agg))
    if k == "bin":
        return (k, node[1], bind(node[2], ctx, in_agg), bind(node[3], ctx, in_agg))
    if k in ("and", "or"):
        return (k, bind(node[1], ctx, in_agg), bind(node[2], ctx, in_agg))
    if k == "isnull":
        return (k, bind(node[1], ctx, in_agg), node[2])
    if k == "in":
        return (k, bind(node[1], ctx, in_agg), [bind(a, ctx, in_agg) for a in node[2]], node[3])
    if k == "between":
        return (k, bind(node[1], ctx, in_agg), bind(node[2], ctx, in_agg),
                bind(node[3], ctx, in_agg), node[4])
    if k == "like":
        return (k, bind(node[1], ctx, in_agg), bind(node[2], ctx, in_agg), node[3])
    raise AssertionError(k)


def has_aggregate(node):
    """True if a raw (unbound) expression contains an aggregate call."""
    if not isinstance(node, tuple):
        return False
    if node[0] == "func" and node[1] in AGGREGATES:
        return True
    for part in node[1:]:
        if isinstance(part, tuple) and has_aggregate(part):
            return True
        if isinstance(part, list) and any(has_aggregate(p) for p in part):
            return True
    return False


# ---------------------------------------------------------------------------
def _need_nums(*vals):
    for v in vals:
        if v is not None and not is_num(v):
            raise ExecutionError("operand must be a number")


def compare(op, a, b):
    if a is None or b is None:
        return None
    if is_num(a) != is_num(b):
        raise ExecutionError("cannot compare number with text")
    if op == "=":
        return int(a == b)
    if op == "<>":
        return int(a != b)
    if op == "<":
        return int(a < b)
    if op == "<=":
        return int(a <= b)
    if op == ">":
        return int(a > b)
    return int(a >= b)


def arith(op, a, b):
    _need_nums(a, b)
    if a is None or b is None:
        return None
    ints = isinstance(a, int) and isinstance(b, int)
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


def like_match(s, p):
    """SQL LIKE: ``%`` any sequence, ``_`` one character; iterative, no regex backtracking blowup."""
    i = j = 0
    star = mark = -1
    while i < len(s):
        if j < len(p) and p[j] == "%":
            star, mark = j, i
            j += 1
        elif j < len(p) and (p[j] == "_" or p[j] == s[i]):
            i += 1
            j += 1
        elif star >= 0:
            mark += 1
            i, j = mark, star + 1
        else:
            return False
    while j < len(p) and p[j] == "%":
        j += 1
    return j == len(p)


def truth(v):
    """Three-valued truth of a condition operand: None / True / False."""
    if v is None:
        return None
    if not is_num(v):
        raise ExecutionError("condition operands must be numbers")
    return v != 0


def keep(v):
    """WHERE/ON/HAVING filter semantics."""
    return truth(v) is True


def ev(n, row, aggs):
    k = n[0]
    if k == "lit":
        return n[1]
    if k == "slot":
        return row[n[1]]
    if k == "agg":
        return aggs[n[1]]
    if k == "bin":
        op = n[1]
        a, b = ev(n[2], row, aggs), ev(n[3], row, aggs)
        if op == "||":
            for v in (a, b):
                if v is not None and not isinstance(v, str):
                    raise ExecutionError("|| needs TEXT operands")
            return None if a is None or b is None else a + b
        if op in ("+", "-", "*", "/", "%"):
            return arith(op, a, b)
        return compare(op, a, b)
    if k == "un":
        v = ev(n[2], row, aggs)
        _need_nums(v)
        return -v if n[1] == "-" and v is not None else v
    if k in ("and", "or"):
        a, b = truth(ev(n[1], row, aggs)), truth(ev(n[2], row, aggs))
        if k == "and":
            if a is False or b is False:
                return 0
            return None if a is None or b is None else 1
        if a is True or b is True:
            return 1
        return None if a is None or b is None else 0
    if k == "not":
        t = truth(ev(n[1], row, aggs))
        return None if t is None else int(not t)
    if k == "isnull":
        return int((ev(n[1], row, aggs) is None) != n[2])
    if k == "in":
        x = ev(n[1], row, aggs)
        items = [ev(i, row, aggs) for i in n[2]]
        res = _in(x, items)
        return res if res is None or not n[3] else 1 - res
    if k == "between":
        x, lo, hi = ev(n[1], row, aggs), ev(n[2], row, aggs), ev(n[3], row, aggs)
        a, b = truth(compare(">=", x, lo)), truth(compare("<=", x, hi))
        if a is False or b is False:
            res = 0
        else:
            res = None if a is None or b is None else 1
        return res if res is None or not n[4] else 1 - res
    if k == "like":
        s, p = ev(n[1], row, aggs), ev(n[2], row, aggs)
        for v in (s, p):
            if v is not None and not isinstance(v, str):
                raise ExecutionError("LIKE needs TEXT operands")
        if s is None or p is None:
            return None
        res = int(like_match(s, p))
        return 1 - res if n[3] else res
    if k == "fn":
        return FUNCS[n[1]][2](*[ev(a, row, aggs) for a in n[2]])
    raise AssertionError(k)


def _in(x, items):
    if x is None:
        return None
    found = saw_null = False
    for it in items:
        c = compare("=", x, it)
        if c is None:
            saw_null = True
        elif c:
            found = True
    if found:
        return 1
    return None if saw_null else 0


def aggregate(name, vals):
    """Fold the argument values of one group (COUNT(*) passes one non-NULL per row)."""
    if name == "COUNT":
        return sum(1 for v in vals if v is not None)
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    if name in ("SUM", "AVG"):
        _need_nums(*vals)
        if all(isinstance(v, int) for v in vals):
            total = sum(vals)
        else:
            total = 0.0
            for v in vals:
                total += v
        return total if name == "SUM" else total / len(vals)
    texts = [isinstance(v, str) for v in vals]
    if any(texts) and not all(texts):
        raise ExecutionError("cannot mix numbers and text in MIN/MAX")
    return min(vals) if name == "MIN" else max(vals)
