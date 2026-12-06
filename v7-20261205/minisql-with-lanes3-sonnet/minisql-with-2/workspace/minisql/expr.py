"""Compile expression ASTs into closures and implement SQL value semantics."""
import math

from .errors import ExecutionError

AGGREGATES = frozenset(["COUNT", "SUM", "AVG", "MIN", "MAX"])


def is_num(v):
    return type(v) is int or type(v) is float


def type_name(v):
    if type(v) is int:
        return "INTEGER"
    if type(v) is float:
        return "REAL"
    return "TEXT"


def truthy(v):
    """WHERE/ON/HAVING condition: only a nonzero number keeps the row."""
    if v is None:
        return False
    if not is_num(v):
        raise ExecutionError("condition must be a number, got TEXT")
    return v != 0


def _need_bool(v):
    if v is not None and not is_num(v):
        raise ExecutionError("operand must be a number or NULL, got TEXT")


def _need_num(v):
    if not is_num(v):
        raise ExecutionError("operand must be a number, got TEXT")


def compare(op, a, b):
    if a is None or b is None:
        return None
    if is_num(a) and is_num(b):
        pass
    elif type(a) is str and type(b) is str:
        pass
    else:
        raise ExecutionError("cannot compare %s with %s" % (type_name(a), type_name(b)))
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


def and3(a, b):
    _need_bool(a)
    _need_bool(b)
    if (a is not None and a == 0) or (b is not None and b == 0):
        return 0
    if a is None or b is None:
        return None
    return 1


def or3(a, b):
    _need_bool(a)
    _need_bool(b)
    if (a is not None and a != 0) or (b is not None and b != 0):
        return 1
    if a is None or b is None:
        return None
    return 0


def not3(a):
    _need_bool(a)
    if a is None:
        return None
    return 0 if a != 0 else 1


def arith(op, a, b):
    if a is None or b is None:
        return None
    _need_num(a)
    _need_num(b)
    both_int = type(a) is int and type(b) is int
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/":
        if b == 0:
            return None
        if both_int:
            q = abs(a) // abs(b)
            return q if (a < 0) == (b < 0) else -q
        return float(a) / float(b)
    if b == 0:  # '%'
        return None
    if both_int:
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    return math.fmod(float(a), float(b))


def _like_match(text, pat):
    """Wildcard match (% any sequence, _ one char) in O(len(text) * len(pat))."""
    t = p = 0
    star = mark = -1
    while t < len(text):
        if p < len(pat) and pat[p] == "%":
            star, mark = p, t
            p += 1
        elif p < len(pat) and (pat[p] == "_" or pat[p] == text[t]):
            p += 1
            t += 1
        elif star >= 0:
            mark += 1
            t = mark
            p = star + 1
        else:
            return False
    while p < len(pat) and pat[p] == "%":
        p += 1
    return p == len(pat)


def like(a, p):
    if a is None or p is None:
        return None
    if type(a) is not str or type(p) is not str:
        raise ExecutionError("LIKE needs TEXT operands")
    return 1 if _like_match(a, p) else 0


# -- scalar functions ---------------------------------------------------------
_UP = {i: i - 32 for i in range(ord("a"), ord("z") + 1)}
_LOW = {i: i + 32 for i in range(ord("A"), ord("Z") + 1)}


def _text_fn(fn):
    def impl(v):
        if v is None:
            return None
        if type(v) is not str:
            raise ExecutionError("expected TEXT argument")
        return fn(v)
    return impl


def _abs(v):
    if v is None:
        return None
    _need_num(v)
    return abs(v)


def _typeof(v):
    return "null" if v is None else type_name(v).lower()


def _coalesce(*args):
    for a in args:
        if a is not None:
            return a
    return None


# name -> (min args, max args or None, implementation)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_UP))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_LOW))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


# -- aggregates -----------------------------------------------------------------
def _agg_sum(vals):
    if not vals:
        return None
    for v in vals:
        _need_num(v)
    if all(type(v) is int for v in vals):
        return sum(vals)
    total = 0.0
    for v in vals:
        total += float(v)
    return total


def _agg_avg(vals):
    if not vals:
        return None
    for v in vals:
        _need_num(v)
    if all(type(v) is int for v in vals):
        return sum(vals) / len(vals)
    total = 0.0
    for v in vals:
        total += float(v)
    return total / len(vals)


def _agg_extreme(pick_max):
    def impl(vals):
        if not vals:
            return None
        if all(is_num(v) for v in vals) or all(type(v) is str for v in vals):
            return max(vals) if pick_max else min(vals)
        raise ExecutionError("MIN/MAX over mixed types")
    return impl


AGG_IMPL = {"SUM": _agg_sum, "AVG": _agg_avg, "MIN": _agg_extreme(False), "MAX": _agg_extreme(True)}


# -- compiler -----------------------------------------------------------------------
class Scope:
    """Maps column references onto positions in a combined row."""

    def __init__(self):
        self.entries = []  # (qualifier lower, qualifier as written, table, offset)
        self.width = 0

    def add(self, qualifier, table):
        if any(e[0] == qualifier.lower() for e in self.entries):
            raise ExecutionError("duplicate table name in FROM: %s" % qualifier)
        self.entries.append((qualifier.lower(), qualifier, table, self.width))
        self.width += len(table.columns)

    def limited(self, count):
        s = Scope()
        s.entries = self.entries[:count]
        s.width = sum(len(e[2].columns) for e in s.entries)
        return s

    def resolve(self, qualifier, name):
        low = name.lower()
        if qualifier is not None:
            ql = qualifier.lower()
            for q, _, table, off in self.entries:
                if q == ql:
                    for i, c in enumerate(table.columns):
                        if c.name.lower() == low:
                            return off + i
            raise ExecutionError("no such column: %s.%s" % (qualifier, name))
        found = []
        for _, _, table, off in self.entries:
            for i, c in enumerate(table.columns):
                if c.name.lower() == low:
                    found.append(off + i)
        if not found:
            raise ExecutionError("no such column: %s" % name)
        if len(found) > 1:
            raise ExecutionError("ambiguous column name: %s" % name)
        return found[0]


class Ctx:
    """Compilation context. ``group`` mode evaluates against a list of rows."""

    def __init__(self, scope, group_cols=None, in_agg=False):
        self.scope = scope
        self.group_cols = group_cols  # None = row mode
        self.in_agg = in_agg

    def row_ctx(self):
        return Ctx(self.scope, None, True)


def contains_aggregate(node):
    if node[0] == "func" and node[1].upper() in AGGREGATES:
        return True
    for x in node[1:]:
        if isinstance(x, tuple) and contains_aggregate(x):
            return True
        if isinstance(x, list) and any(contains_aggregate(y) for y in x):
            return True
    return False


def compile_expr(node, ctx):
    kind = node[0]
    comp = lambda n: compile_expr(n, ctx)  # noqa: E731
    if kind == "lit":
        v = node[1]
        return lambda e: v
    if kind in ("col", "colidx"):
        i = node[1] if kind == "colidx" else ctx.scope.resolve(node[1], node[2])
        if ctx.group_cols is None:
            return lambda e: e[i]
        if i not in ctx.group_cols:
            name = node[2] if kind == "col" else "column"
            raise ExecutionError("column %s must appear in GROUP BY or be used in an aggregate" % name)
        return lambda e: e[0][i]
    if kind == "neg" or kind == "pos":
        f = comp(node[1])
        sign = -1 if kind == "neg" else 1

        def unary(e):
            v = f(e)
            if v is None:
                return None
            _need_num(v)
            return -v if sign < 0 else v
        return unary
    if kind == "not":
        f = comp(node[1])
        return lambda e: not3(f(e))
    if kind in ("and", "or"):
        fa, fb = comp(node[1]), comp(node[2])
        op = and3 if kind == "and" else or3
        return lambda e: op(fa(e), fb(e))
    if kind == "bin":
        op = node[1]
        fa, fb = comp(node[2]), comp(node[3])
        if op == "||":
            def concat(e):
                a, b = fa(e), fb(e)
                if a is None or b is None:
                    return None
                if type(a) is not str or type(b) is not str:
                    raise ExecutionError("|| needs TEXT operands")
                return a + b
            return concat
        if op in ("+", "-", "*", "/", "%"):
            return lambda e: arith(op, fa(e), fb(e))
        return lambda e: compare(op, fa(e), fb(e))
    if kind == "isnull":
        f, neg = comp(node[1]), node[2]
        return lambda e: (0 if f(e) is None else 1) if neg else (1 if f(e) is None else 0)
    if kind == "in":
        f, items, neg = comp(node[1]), [comp(n) for n in node[2]], node[3]

        def in_list(e):
            x = f(e)
            vals = [g(e) for g in items]
            if x is None:
                r = None
            else:
                r, saw_null = 0, False
                for v in vals:
                    c = compare("=", x, v)
                    if c == 1:
                        r = 1
                    elif c is None:
                        saw_null = True
                if r == 0 and saw_null:
                    r = None
            return not3(r) if neg else r
        return in_list
    if kind == "between":
        f, lo, hi, neg = comp(node[1]), comp(node[2]), comp(node[3]), node[4]

        def between(e):
            x = f(e)
            r = and3(compare(">=", x, lo(e)), compare("<=", x, hi(e)))
            return not3(r) if neg else r
        return between
    if kind == "like":
        f, p, neg = comp(node[1]), comp(node[2]), node[3]

        def like_fn(e):
            r = like(f(e), p(e))
            return not3(r) if neg else r
        return like_fn
    if kind == "func":
        return _compile_func(node, ctx, comp)
    raise ExecutionError("cannot evaluate expression")  # pragma: no cover


def _compile_func(node, ctx, comp):
    written, args, star = node[1], node[2], node[3]
    name = written.upper()
    if name in AGGREGATES:
        if ctx.group_cols is None or ctx.in_agg:
            raise ExecutionError("misuse of aggregate function %s" % name)
        if star:
            if name != "COUNT":
                raise ExecutionError("wrong number of arguments to %s" % name)
            return lambda g: len(g)
        if len(args) != 1:
            raise ExecutionError("wrong number of arguments to %s" % name)
        arg = compile_expr(args[0], ctx.row_ctx())
        if name == "COUNT":
            return lambda g: sum(1 for r in g if arg(r) is not None)
        impl = AGG_IMPL[name]
        return lambda g: impl([v for v in (arg(r) for r in g) if v is not None])
    if name not in SCALARS:
        raise ExecutionError("no such function: %s" % written)
    lo, hi, impl = SCALARS[name]
    if star or len(args) < lo or (hi is not None and len(args) > hi):
        raise ExecutionError("wrong number of arguments to %s" % name)
    fs = [comp(a) for a in args]
    return lambda e: impl(*[f(e) for f in fs])
