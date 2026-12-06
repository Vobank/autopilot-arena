"""Expression compiler: AST tuples -> closures ``f(row, group_rows)``.

Name resolution, function checks and aggregate-misuse checks happen at compile
time, before any row is processed.
"""
import math

from .errors import ExecutionError

AGGS = ("COUNT", "SUM", "AVG", "MIN", "MAX")


def is_num(v):
    return type(v) is int or type(v) is float


def tri(v):
    """Operand of AND/OR/NOT: None / True / False."""
    if v is None:
        return None
    if type(v) is str:
        raise ExecutionError("boolean operand must be a number")
    return v != 0


def truth(v):
    """WHERE/ON/HAVING condition."""
    if v is None:
        return False
    if type(v) is str:
        raise ExecutionError("condition must be a number")
    return v != 0


def compare(a, b):
    """-1/0/1, or None if either side is NULL."""
    if a is None or b is None:
        return None
    if (is_num(a) and is_num(b)) or (type(a) is str and type(b) is str):
        return -1 if a < b else (1 if a > b else 0)
    raise ExecutionError("cannot compare number with text")


def _and3(a, b):
    a, b = tri(a), tri(b)
    if a is False or b is False:
        return 0
    if a is None or b is None:
        return None
    return 1


def _not3(v):
    v = tri(v)
    return None if v is None else (0 if v else 1)


def _arith(op, a, b):
    if a is None or b is None:
        return None
    if not (is_num(a) and is_num(b)):
        raise ExecutionError("arithmetic needs numbers")
    both_int = type(a) is int and type(b) is int
    if op == "+":
        return a + b if both_int else float(a) + float(b)
    if op == "-":
        return a - b if both_int else float(a) - float(b)
    if op == "*":
        return a * b if both_int else float(a) * float(b)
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
    try:
        return math.fmod(a, b)
    except ValueError:
        return None


_CMP = {"=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
        "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0}


def _like_match(s, p):
    """Linear-space wildcard match: % any sequence, _ one character."""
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


_UP = {i: i - 32 for i in range(97, 123)}
_LOW = {i: i + 32 for i in range(65, 91)}


def _text_fn(f):
    def g(v):
        if v is None:
            return None
        if type(v) is not str:
            raise ExecutionError("argument must be text")
        return f(v)
    return g


def _abs(v):
    if v is None:
        return None
    if not is_num(v):
        raise ExecutionError("ABS needs a number")
    return abs(v)


def _typeof(v):
    return {type(None): "null", int: "integer", float: "real", str: "text"}[type(v)]


def _coalesce(*vs):
    for v in vs:
        if v is not None:
            return v
    return None


SCALARS = {
    "UPPER": (1, _text_fn(lambda s: s.translate(_UP))),
    "LOWER": (1, _text_fn(lambda s: s.translate(_LOW))),
    "LENGTH": (1, _text_fn(len)),
    "ABS": (1, _abs),
    "TYPEOF": (1, _typeof),
    "COALESCE": (None, _coalesce),
}


def run_agg(name, vals):
    nn = [v for v in vals if v is not None]
    if name == "COUNT":
        return len(nn)
    if not nn:
        return None
    if name in ("SUM", "AVG"):
        if not all(is_num(v) for v in nn):
            raise ExecutionError(f"{name} needs numbers")
        if all(type(v) is int for v in nn):
            total = sum(nn)
        else:
            total = float(nn[0])
            for v in nn[1:]:
                total += float(v)
        return total if name == "SUM" else total / len(nn)
    if all(is_num(v) for v in nn) or all(type(v) is str for v in nn):
        best = nn[0]
        for v in nn[1:]:
            if (v < best) if name == "MIN" else (v > best):
                best = v
        return best
    raise ExecutionError(f"{name} over mixed types")


class Scope:
    """Visible tables: entries of (qualifier_lower, Table, column offset)."""

    def __init__(self, entries=()):
        self.entries = list(entries)

    def resolve(self, qual, name):
        lname = name.lower()
        if qual is None:
            hits = [off + t.index[lname] for _, t, off in self.entries if lname in t.index]
            if not hits:
                raise ExecutionError(f"no such column: {name}")
            if len(hits) > 1:
                raise ExecutionError(f"ambiguous column name: {name}")
            return hits[0]
        lq = qual.lower()
        for q, t, off in self.entries:
            if q == lq and lname in t.index:
                return off + t.index[lname]
        raise ExecutionError(f"no such column: {qual}.{name}")


class Cx:
    """Compile context. group_idx is None unless compiling for an aggregate query."""

    def __init__(self, scope, allow_agg=False, group_idx=None, in_agg=False):
        self.scope, self.allow_agg, self.group_idx, self.in_agg = \
            scope, allow_agg, group_idx, in_agg


def has_agg(node):
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, tuple):
            if n and n[0] == "func" and n[1].upper() in AGGS:
                return True
            stack.extend(n)
        elif isinstance(n, list):
            stack.extend(n)
    return False


def compile_expr(node, cx):
    kind = node[0]
    if kind == "lit":
        v = node[1]
        return lambda row, grp: v
    if kind == "paren":
        return compile_expr(node[1], cx)
    if kind == "idx":
        return _column(node[1], cx, node[2] if len(node) > 2 else "*")
    if kind == "col":
        label = node[2] if node[1] is None else f"{node[1]}.{node[2]}"
        if cx.scope is None:
            raise ExecutionError(f"no such column: {label}")
        return _column(cx.scope.resolve(node[1], node[2]), cx, label)
    if kind in ("neg", "pos"):
        f, neg = compile_expr(node[1], cx), kind == "neg"

        def unary(row, grp):
            v = f(row, grp)
            if v is None:
                return None
            if not is_num(v):
                raise ExecutionError("arithmetic needs numbers")
            return -v if neg else v
        return unary
    if kind == "bin":
        return _binary(node, cx)
    if kind in ("and", "or"):
        a, b = compile_expr(node[1], cx), compile_expr(node[2], cx)
        if kind == "and":
            return lambda row, grp: _and3(a(row, grp), b(row, grp))

        def or_(row, grp):
            x, y = tri(a(row, grp)), tri(b(row, grp))
            if x is True or y is True:
                return 1
            return None if x is None or y is None else 0
        return or_
    if kind == "not":
        f = compile_expr(node[1], cx)
        return lambda row, grp: _not3(f(row, grp))
    if kind == "isnull":
        f, neg = compile_expr(node[1], cx), node[2]
        return lambda row, grp: int((f(row, grp) is None) != neg)
    if kind == "in":
        f = compile_expr(node[1], cx)
        items = [compile_expr(x, cx) for x in node[2]]
        neg = node[3]

        def in_(row, grp):
            x = f(row, grp)
            found = saw_null = False
            for it in items:
                c = compare(x, it(row, grp))
                if c is None:
                    saw_null = True
                elif c == 0:
                    found = True
            if x is None:
                return None
            r = 1 if found else (None if saw_null else 0)
            return _not3(r) if neg else r
        return in_
    if kind == "between":
        f, lo, hi = (compile_expr(x, cx) for x in node[1:4])
        neg = node[4]

        def between(row, grp):
            x = f(row, grp)
            a, b = compare(x, lo(row, grp)), compare(x, hi(row, grp))
            r = _and3(None if a is None else int(a >= 0), None if b is None else int(b <= 0))
            return _not3(r) if neg else r
        return between
    if kind == "like":
        f, p = compile_expr(node[1], cx), compile_expr(node[2], cx)
        neg = node[3]

        def like(row, grp):
            s, pat = f(row, grp), p(row, grp)
            for v in (s, pat):
                if v is not None and type(v) is not str:
                    raise ExecutionError("LIKE needs text")
            if s is None or pat is None:
                return None
            r = int(_like_match(s, pat))
            return 1 - r if neg else r
        return like
    if kind == "func":
        return _func(node, cx)
    raise ExecutionError(f"bad expression {kind}")


def _column(idx, cx, label):
    if cx.group_idx is not None and not cx.in_agg and idx not in cx.group_idx:
        raise ExecutionError(f"column {label} must appear in GROUP BY or be aggregated")
    return lambda row, grp: row[idx]


def _binary(node, cx):
    op = node[1]
    a, b = compile_expr(node[2], cx), compile_expr(node[3], cx)
    if op in _CMP:
        test = _CMP[op]

        def cmp(row, grp):
            c = compare(a(row, grp), b(row, grp))
            return None if c is None else int(test(c))
        return cmp
    if op == "||":
        def concat(row, grp):
            x, y = a(row, grp), b(row, grp)
            if x is None or y is None:
                for v in (x, y):
                    if v is not None and type(v) is not str:
                        raise ExecutionError("|| needs text")
                return None
            if type(x) is not str or type(y) is not str:
                raise ExecutionError("|| needs text")
            return x + y
        return concat
    return lambda row, grp: _arith(op, a(row, grp), b(row, grp))


def _func(node, cx):
    written, args, star = node[1], node[2], node[3]
    name = written.upper()
    if name in AGGS:
        if not cx.allow_agg or cx.in_agg:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if star:
            if name != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {name}")
            return lambda row, grp: len(grp)
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {name}")
        inner = Cx(cx.scope, cx.allow_agg, cx.group_idx, True)
        f = compile_expr(args[0], inner)
        return lambda row, grp: run_agg(name, [f(r, None) for r in grp])
    if name not in SCALARS:
        raise ExecutionError(f"no such function: {written}")
    arity, fn = SCALARS[name]
    if star or (len(args) != arity if arity else len(args) < 1):
        raise ExecutionError(f"wrong number of arguments to {name}")
    fs = [compile_expr(x, cx) for x in args]
    return lambda row, grp: fn(*[f(row, grp) for f in fs])
