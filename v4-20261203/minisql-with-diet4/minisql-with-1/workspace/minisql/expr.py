"""Expression semantics: name resolution and compilation of AST nodes into closures.

A compiled expression is a function of one argument: a row (list of values), or, for
the non-aggregate parts of an aggregate query, a group (list of rows).
"""
import math
import operator

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")
_CMP_OPS = {"=": operator.eq, "<>": operator.ne, "<": operator.lt, "<=": operator.le,
            ">": operator.gt, ">=": operator.ge}
_UP = {i: i - 32 for i in range(ord("a"), ord("z") + 1)}
_LOW = {i: i + 32 for i in range(ord("A"), ord("Z") + 1)}


def is_num(v):
    return type(v) in (int, float)


def type_name(v):
    return {int: "INTEGER", float: "REAL", str: "TEXT"}[type(v)]


def truthy(v):
    """Condition test for WHERE / ON / HAVING."""
    if v is None:
        return False
    if is_num(v):
        return v != 0
    raise ExecutionError("condition must be a number")


def _bool(b):
    return 1 if b else 0


def compare(op, a, b):
    if a is None or b is None:
        return None
    if not ((is_num(a) and is_num(b)) or (type(a) is str and type(b) is str)):
        raise ExecutionError(f"cannot compare {type_name(a)} with {type_name(b)}")
    return _bool(_CMP_OPS[op](a, b))


def _logic_operand(v):
    if v is not None and not is_num(v):
        raise ExecutionError("AND/OR/NOT operands must be numbers")
    return None if v is None else v != 0


def logic_and(a, b):
    a, b = _logic_operand(a), _logic_operand(b)
    if a is False or b is False:
        return 0
    return None if a is None or b is None else 1


def logic_or(a, b):
    a, b = _logic_operand(a), _logic_operand(b)
    if a is True or b is True:
        return 1
    return None if a is None or b is None else 0


def logic_not(a):
    a = _logic_operand(a)
    return None if a is None else _bool(not a)


def arith(op, a, b):
    if a is None or b is None:
        return None
    if not (is_num(a) and is_num(b)):
        raise ExecutionError(f"operator {op} needs numbers")
    both_int = type(a) is int and type(b) is int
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


def concat(a, b):
    if a is None or b is None:
        return None
    if type(a) is not str or type(b) is not str:
        raise ExecutionError("|| needs text operands")
    return a + b


def _glob(s, p):
    """Linear-space LIKE matcher: % any sequence, _ one character, no regex backtracking blow-up."""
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


def like(a, p):
    if a is None or p is None:
        return None
    if type(a) is not str or type(p) is not str:
        raise ExecutionError("LIKE needs text operands")
    return _bool(_glob(a, p))


def in_list(x, items):
    found = saw_null = False
    for e in items:
        r = compare("=", x, e)
        found = found or r == 1
        saw_null = saw_null or r is None
    if x is None:
        return None
    return 1 if found else None if saw_null else 0


def between(x, a, b):
    return logic_and(compare(">=", x, a), compare("<=", x, b))


# -- scalar functions --------------------------------------------------
def _text_fn(f):
    def run(s):
        if s is None:
            return None
        if type(s) is not str:
            raise ExecutionError("function needs a text argument")
        return f(s)
    return run


def _abs(n):
    if n is None:
        return None
    if not is_num(n):
        raise ExecutionError("ABS needs a number")
    return abs(n)


def _typeof(v):
    return "null" if v is None else type_name(v).lower()


def _coalesce(*args):
    return next((a for a in args if a is not None), None)


SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_UP))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_LOW))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


def aggregate(name, vals):
    """Aggregate a list of already-evaluated inputs (NULLs ignored)."""
    vals = [v for v in vals if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("SUM", "AVG"):
        if not all(is_num(v) for v in vals):
            raise ExecutionError(f"{name} needs numbers")
        if all(type(v) is int for v in vals):
            total = sum(vals)
        else:
            total = 0.0
            for v in vals:
                total += v
        return total if name == "SUM" else total / len(vals)
    if all(is_num(v) for v in vals) or all(type(v) is str for v in vals):
        return min(vals) if name == "MIN" else max(vals)
    raise ExecutionError(f"{name} needs all numbers or all text")


def has_aggregate(node):
    if isinstance(node, tuple):
        if node and node[0] == "func" and node[1].upper() in AGGREGATES:
            return True
        return any(has_aggregate(x) for x in node if isinstance(x, (tuple, list)))
    if isinstance(node, list):
        return any(has_aggregate(x) for x in node)
    return False


class Scope:
    """Flat list of visible columns across the FROM tables."""

    def __init__(self):
        self.cols = []     # (qualifier_lower, column_lower, declared_name)
        self.quals = {}    # qualifier_lower -> (table, offset)

    def add(self, qual, table):
        q = qual.lower()
        if q in self.quals:
            raise ExecutionError(f"table name specified more than once: {qual}")
        self.quals[q] = (table, len(self.cols))
        self.cols.extend((q, c.name.lower(), c.name) for c in table.columns)

    def resolve(self, qual, name):
        n = name.lower()
        q = qual.lower() if qual else None
        hits = [i for i, c in enumerate(self.cols) if c[1] == n and (q is None or c[0] == q)]
        shown = f"{qual}.{name}" if qual else name
        if not hits:
            raise ExecutionError(f"no such column: {shown}")
        if len(hits) > 1:
            raise ExecutionError(f"ambiguous column name: {shown}")
        return hits[0]


class Compiler:
    """Compiles AST nodes. With ``group`` set, closures take a group (list of rows)
    and bare columns must be in ``gb`` (indices of GROUP BY columns)."""

    def __init__(self, scope, group=False, gb=frozenset()):
        self.scope, self.group, self.gb = scope, group, gb

    def comp(self, n, in_agg=False):
        grp = self.group and not in_agg
        k = n[0]
        if k == "lit":
            v = n[1]
            return lambda c: v
        if k in ("col", "colidx"):
            idx = n[1] if k == "colidx" else self.scope.resolve(n[1], n[2])
            if grp:
                if idx not in self.gb:
                    raise ExecutionError(
                        f"column {self.scope.cols[idx][2]} must appear in GROUP BY or an aggregate")
                return lambda g: g[0][idx]
            return lambda r: r[idx]
        if k == "func":
            return self.func(n, in_agg)
        if k in ("neg", "pos"):
            f = self.comp(n[1], in_agg)
            sign = -1 if k == "neg" else 1

            def unary(c):
                v = f(c)
                if v is None:
                    return None
                if not is_num(v):
                    raise ExecutionError("unary operator needs a number")
                return -v if sign < 0 else v
            return unary
        if k in ("bin", "cmp"):
            op, fa, fb = n[1], self.comp(n[2], in_agg), self.comp(n[3], in_agg)
            fn = (concat if op == "||" else lambda a, b: arith(op, a, b)) if k == "bin" \
                else (lambda a, b: compare(op, a, b))
            return lambda c: fn(fa(c), fb(c))
        if k in ("and", "or"):
            fa, fb = self.comp(n[1], in_agg), self.comp(n[2], in_agg)
            fn = logic_and if k == "and" else logic_or
            return lambda c: fn(fa(c), fb(c))
        if k == "not":
            f = self.comp(n[1], in_agg)
            return lambda c: logic_not(f(c))
        if k == "isnull":
            f, neg = self.comp(n[1], in_agg), n[2]
            return lambda c: _bool((f(c) is None) != neg)
        if k == "in":
            fx = self.comp(n[1], in_agg)
            fs = [self.comp(e, in_agg) for e in n[2]]
            neg = n[3]

            def in_expr(c):
                r = in_list(fx(c), [f(c) for f in fs])
                return logic_not(r) if neg else r
            return in_expr
        if k == "between":
            fx, fa, fb = (self.comp(e, in_agg) for e in n[1:4])
            neg = n[4]

            def between_expr(c):
                r = between(fx(c), fa(c), fb(c))
                return logic_not(r) if neg else r
            return between_expr
        if k == "like":
            fa, fp = self.comp(n[1], in_agg), self.comp(n[2], in_agg)
            neg = n[3]

            def like_expr(c):
                r = like(fa(c), fp(c))
                return logic_not(r) if neg else r
            return like_expr
        raise AssertionError(k)

    def func(self, n, in_agg):
        _, name, args, star = n
        up = name.upper()
        if up in AGGREGATES:
            if not ((star and up == "COUNT" and not args) or (not star and len(args) == 1)):
                raise ExecutionError(f"wrong number of arguments to {up}")
            if not self.group or in_agg:
                raise ExecutionError(f"misuse of aggregate function {up}")
            if star:
                return lambda g: len(g)
            f = self.comp(args[0], True)
            return lambda g: aggregate(up, [f(r) for r in g])
        if up not in SCALARS:
            raise ExecutionError(f"no such function: {name}")
        lo, hi, fn = SCALARS[up]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {up}")
        fs = [self.comp(a, in_agg) for a in args]
        return lambda c: fn(*[f(c) for f in fs])
