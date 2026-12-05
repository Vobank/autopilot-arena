"""Expression compilation: AST -> closures f(row, group_rows)."""
import math
import re
import string

from .errors import ExecutionError

AGGS = ("COUNT", "SUM", "AVG", "MIN", "MAX")
_UP = str.maketrans(string.ascii_lowercase, string.ascii_uppercase)
_LOW = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def is_num(v):
    return isinstance(v, (int, float))


def type_name(v):
    return "INTEGER" if isinstance(v, int) else "REAL" if isinstance(v, float) else "TEXT"


def truth(v):
    """Condition test for WHERE/ON/HAVING."""
    if v is None:
        return False
    if is_num(v):
        return v != 0
    raise ExecutionError("condition must be a number")


def _bool_operand(v):
    if v is not None and not is_num(v):
        raise ExecutionError("boolean operand must be a number")
    return v


def and3(a, b):
    _bool_operand(a), _bool_operand(b)
    if a == 0 and a is not None or b == 0 and b is not None:
        return 0
    return None if a is None or b is None else 1


def or3(a, b):
    _bool_operand(a), _bool_operand(b)
    if a is not None and a != 0 or b is not None and b != 0:
        return 1
    return None if a is None or b is None else 0


def not3(a):
    _bool_operand(a)
    return None if a is None else int(a == 0)


def compare(a, b):
    if a is None or b is None:
        return None
    if is_num(a) != is_num(b):
        raise ExecutionError("cannot compare number with text")
    return (a > b) - (a < b)


_CMP = {"=": lambda c: c == 0, "<>": lambda c: c != 0, "!=": lambda c: c != 0,
        "<": lambda c: c < 0, "<=": lambda c: c <= 0, ">": lambda c: c > 0,
        ">=": lambda c: c >= 0}


def cmp_op(op, a, b):
    c = compare(a, b)
    return None if c is None else int(_CMP[op](c))


def arith(op, a, b):
    if a is None or b is None:
        return None
    if not (is_num(a) and is_num(b)):
        raise ExecutionError(f"operator {op} needs numbers")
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


def concat(a, b):
    if a is None or b is None:
        return None
    if not (isinstance(a, str) and isinstance(b, str)):
        raise ExecutionError("|| needs text")
    return a + b


_like_cache = {}


def like(s, p):
    if s is None or p is None:
        return None
    if not (isinstance(s, str) and isinstance(p, str)):
        raise ExecutionError("LIKE needs text")
    rx = _like_cache.get(p)
    if rx is None:
        rx = re.compile("".join(".*" if c == "%" else "." if c == "_" else re.escape(c)
                                for c in p), re.DOTALL)
        _like_cache[p] = rx
    return int(rx.fullmatch(s) is not None)


def _text_fn(f):
    def g(v):
        if v is None:
            return None
        if not isinstance(v, str):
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
    return ("null" if v is None else "integer" if isinstance(v, int)
            else "real" if isinstance(v, float) else "text")


def _coalesce(*vals):
    return next((v for v in vals if v is not None), None)


# name -> (min args, max args or None, callable)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_UP))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_LOW))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


def _sum(vals):
    total = 0
    for v in vals:
        if not is_num(v):
            raise ExecutionError("SUM needs numbers")
        total += v
    return total


def _extreme(vals, want_max):
    best = None
    for v in vals:
        if best is None:
            best = v
            continue
        c = compare(v, best)
        if (c > 0) == want_max and c != 0:
            best = v
    return best


def aggregate(name, vals):
    """vals: list of non-NULL inputs."""
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name == "SUM":
        return _sum(vals)
    if name == "AVG":
        return _sum(vals) / len(vals)
    return _extreme(vals, name == "MAX")


def has_agg(n):
    if isinstance(n, tuple):
        if n and n[0] == "func" and n[1].upper() in AGGS:
            return True
        return any(has_agg(c) for c in n[1:])
    if isinstance(n, list):
        return any(has_agg(c) for c in n)
    return False


class Scope:
    """FROM tables as (qualifier, table, column offset) over a flat joined row."""

    def __init__(self, entries):
        self.entries = entries

    def resolve(self, qual, name):
        if qual is not None:
            for q, t, off in self.entries:
                if q.lower() == qual.lower():
                    i = t.index(name)
                    if i is not None:
                        return off + i
                    break
            raise ExecutionError(f"no such column: {qual}.{name}")
        found = [off + t.index(name) for _, t, off in self.entries if t.index(name) is not None]
        if not found:
            raise ExecutionError(f"no such column: {name}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {name}")
        return found[0]

    def declared(self, idx):
        for _, t, off in self.entries:
            if off <= idx < off + len(t.columns):
                return t.columns[idx - off].name


class Compiler:
    def __init__(self, scope, allow_agg=False, group_idxs=None):
        self.scope = scope
        self.allow_agg = allow_agg
        self.group_idxs = group_idxs  # set of flat indexes, or None when not grouping

    def compile(self, n, inagg=False):
        c = lambda x: self.compile(x, inagg)  # noqa: E731
        kind = n[0]
        if kind == "lit":
            v = n[1]
            return lambda row, grp: v
        if kind == "col":
            idx = self.scope.resolve(n[1], n[2])
            if self.group_idxs is not None and not inagg and idx not in self.group_idxs:
                raise ExecutionError(f"column {n[2]} must appear in GROUP BY or an aggregate")
            return lambda row, grp: row[idx]
        if kind == "un":
            op, f = n[1], c(n[2])

            def un(row, grp):
                v = f(row, grp)
                if v is None:
                    return None
                if not is_num(v):
                    raise ExecutionError(f"unary {op} needs a number")
                return -v if op == "-" else v
            return un
        if kind in ("bin", "cmp", "and", "or"):
            l, r = c(n[-2]), c(n[-1])
            if kind == "bin":
                op = n[1]
                fn = concat if op == "||" else (lambda a, b: arith(op, a, b))
            elif kind == "cmp":
                op = n[1]
                fn = lambda a, b: cmp_op(op, a, b)  # noqa: E731
            else:
                fn = and3 if kind == "and" else or3
            return lambda row, grp: fn(l(row, grp), r(row, grp))
        if kind == "not":
            f = c(n[1])
            return lambda row, grp: not3(f(row, grp))
        if kind == "isnull":
            f, neg = c(n[1]), n[2]
            return lambda row, grp: int((f(row, grp) is None) != neg)
        if kind == "in":
            f, items, neg = c(n[1]), [c(i) for i in n[2]], n[3]

            def in_(row, grp):
                x = f(row, grp)
                vals = [i(row, grp) for i in items]
                cs = [compare(x, v) for v in vals]
                if x is None:
                    res = None
                elif 0 in cs:
                    res = 1
                else:
                    res = None if None in cs else 0
                return not3(res) if neg else res
            return in_
        if kind == "between":
            f, lo, hi, neg = c(n[1]), c(n[2]), c(n[3]), n[4]

            def between(row, grp):
                x, a, b = f(row, grp), lo(row, grp), hi(row, grp)
                res = and3(cmp_op(">=", x, a), cmp_op("<=", x, b))
                return not3(res) if neg else res
            return between
        if kind == "like":
            f, p, neg = c(n[1]), c(n[2]), n[3]

            def like_(row, grp):
                res = like(f(row, grp), p(row, grp))
                return not3(res) if neg else res
            return like_
        if kind == "func":
            return self._func(n, inagg)
        raise AssertionError(kind)

    def _func(self, n, inagg):
        _, name, args, star = n
        up = name.upper()
        if up in AGGS:
            if not self.allow_agg or inagg:
                raise ExecutionError(f"misuse of aggregate function {up}")
            if star and up != "COUNT" or (star and args) or (not star and len(args) != 1):
                raise ExecutionError(f"wrong number of arguments to {up}")
            if star:
                return lambda row, grp: len(grp)
            arg = self.compile(args[0], True)

            def agg(row, grp):
                vals = [v for v in (arg(r, None) for r in grp) if v is not None]
                return aggregate(up, vals)
            return agg
        if up not in SCALARS:
            raise ExecutionError(f"no such function: {name}")
        lo, hi, fn = SCALARS[up]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {up}")
        fs = [self.compile(a, inagg) for a in args]
        return lambda row, grp: fn(*[f(row, grp) for f in fs])
