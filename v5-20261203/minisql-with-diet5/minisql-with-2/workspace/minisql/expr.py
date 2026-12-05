"""Expression compilation and evaluation, plus table/scope model.

``Compiler.compile`` turns an expression tuple into a closure ``f(env)``.
All name resolution happens at compile time (before any row is processed).
In ``row`` mode ``env`` is a flat row; in ``agg`` mode it is ``(rows, rep_row)``.
"""
import math

from .errors import ExecutionError

AGGREGATES = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX"})
_SCALAR_ARITY = {"UPPER": (1, 1), "LOWER": (1, 1), "LENGTH": (1, 1), "ABS": (1, 1),
                 "TYPEOF": (1, 1), "COALESCE": (1, None)}
_TYPE_NAMES = {int: "INTEGER", float: "REAL", str: "TEXT"}


class Column:
    def __init__(self, name, type_, primary_key=False, not_null=False, unique=False,
                 default=None):
        self.name = name
        self.type = type_
        self.primary_key = primary_key
        self.not_null = not_null or primary_key
        self.unique = unique or primary_key
        self.default = default


class Table:
    """A table value; never mutated after construction (statements build new ones)."""

    def __init__(self, name, columns, rows):
        self.name = name
        self.columns = tuple(columns)
        self.rows = rows
        self.index = {c.name.lower(): i for i, c in enumerate(self.columns)}

    def with_rows(self, rows):
        return Table(self.name, self.columns, rows)


class Scope:
    """The tables visible to an expression, laid out as one flat row."""

    def __init__(self):
        self.entries = []  # (qualifier, table, offset)
        self.width = 0

    def add(self, qualifier, table):
        self.entries.append((qualifier, table, self.width))
        self.width += len(table.columns)

    def entry(self, qualifier):
        for e in self.entries:
            if e[0].lower() == qualifier.lower():
                return e
        return None

    def column(self, idx):
        for _, table, off in self.entries:
            if off <= idx < off + len(table.columns):
                return table.columns[idx - off]
        raise IndexError(idx)

    def resolve(self, qualifier, name, written):
        if qualifier is not None:
            e = self.entry(qualifier)
            i = e[1].index.get(name.lower()) if e else None
            if i is None:
                raise ExecutionError(f"no such column: {written}")
            return e[2] + i
        found = [off + t.index[name.lower()] for _, t, off in self.entries
                 if name.lower() in t.index]
        if not found:
            raise ExecutionError(f"no such column: {written}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {written}")
        return found[0]


# -- value semantics --------------------------------------------------------
def isnum(v):
    return type(v) in (int, float)


def kind_name(v):
    return _TYPE_NAMES[type(v)]


def truthy(v):
    """WHERE/ON/HAVING condition: only a nonzero number keeps the row."""
    if v is None:
        return False
    if isnum(v):
        return v != 0
    raise ExecutionError("condition must be a number")


def compare(a, b):
    if a is None or b is None:
        return None
    if (isnum(a) and isnum(b)) or (type(a) is str and type(b) is str):
        return (a > b) - (a < b)
    raise ExecutionError("cannot compare a number with text")


def _need_bool(v):
    if v is not None and not isnum(v):
        raise ExecutionError("operand of AND/OR/NOT must be a number")


def and3(a, b):
    _need_bool(a)
    _need_bool(b)
    if (a is not None and a == 0) or (b is not None and b == 0):
        return 0
    return None if a is None or b is None else 1


def or3(a, b):
    _need_bool(a)
    _need_bool(b)
    if (a is not None and a != 0) or (b is not None and b != 0):
        return 1
    return None if a is None or b is None else 0


def not3(a):
    _need_bool(a)
    return None if a is None else (1 if a == 0 else 0)


def _num(v):
    if v is None or isnum(v):
        return v
    raise ExecutionError("arithmetic needs numbers")


def _negate(v):
    return None if _num(v) is None else -v


def arith(op, a, b):
    _num(a), _num(b)
    if a is None or b is None:
        return None
    if type(a) is int and type(b) is int:
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if b == 0:
            return None
        if op == "/":
            q = abs(a) // abs(b)
            return q if (a < 0) == (b < 0) else -q
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    a, b = float(a), float(b)
    if op in "+-*":
        r = a + b if op == "+" else a - b if op == "-" else a * b
    elif b == 0:
        return None
    else:
        r = a / b if op == "/" else math.fmod(a, b)
    return None if r != r else r  # NaN (e.g. inf - inf) is NULL


def like_match(s, p):
    """SQL LIKE: ``%`` any sequence, ``_`` one character (iterative, no regex backtracking)."""
    si = pi = 0
    star, mark = -1, 0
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


def _text_arg(v):
    if v is not None and type(v) is not str:
        raise ExecutionError("expected text")
    return v


_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def _abs(v):
    if v is None:
        return None
    if not isnum(v):
        raise ExecutionError("ABS needs a number")
    return abs(v)


def _typeof(v):
    return "null" if v is None else {int: "integer", float: "real", str: "text"}[type(v)]


def _coalesce(*args):
    for a in args:
        if a is not None:
            return a
    return None


def _text_fn(fn):
    def run(v):
        return None if _text_arg(v) is None else fn(v)
    return run


_SCALARS = {
    "UPPER": _text_fn(lambda v: v.translate(_UPPER)),
    "LOWER": _text_fn(lambda v: v.translate(_LOWER)),
    "LENGTH": _text_fn(len),
    "ABS": _abs,
    "TYPEOF": _typeof,
    "COALESCE": _coalesce,
}


def aggregate(name, values):
    """Compute aggregate ``name`` over the non-NULL ``values``."""
    if name == "COUNT":
        return len(values)
    if not values:
        return None
    if name in ("SUM", "AVG"):
        if not all(isnum(v) for v in values):
            raise ExecutionError(f"{name} needs numbers")
        total = values[0]
        for v in values[1:]:
            total += v
        if name == "SUM":
            return total
        return total / len(values)
    if all(isnum(v) for v in values) or all(type(v) is str for v in values):
        return min(values) if name == "MIN" else max(values)
    raise ExecutionError(f"{name} cannot mix numbers and text")


def contains_aggregate(node):
    tag = node[0]
    if tag == "func":
        return node[1].upper() in AGGREGATES or any(contains_aggregate(a) for a in node[2])
    return any(contains_aggregate(c) for c in children(node))


def children(node):
    tag = node[0]
    if tag in ("neg", "pos", "not", "isnull"):
        return [node[1]]
    if tag in ("arith", "cmp"):
        return [node[2], node[3]]
    if tag in ("and", "or", "concat"):
        return [node[1], node[2]]
    if tag == "in":
        return [node[1]] + list(node[2])
    if tag == "between":
        return [node[1], node[2], node[3]]
    if tag == "like":
        return [node[1], node[2]]
    if tag == "func":
        return list(node[2])
    return []


class Compiler:
    def __init__(self, scope, mode="row", group_idx=frozenset()):
        self.scope = scope
        self.mode = mode
        self.group_idx = group_idx

    def compile(self, node):
        return getattr(self, "_" + node[0])(node)

    def _lit(self, n):
        v = n[1]
        return lambda env: v

    def _column(self, idx, written):
        if self.mode == "agg":
            if idx not in self.group_idx:
                raise ExecutionError(
                    f"column {written} must appear in GROUP BY or inside an aggregate")
            return lambda env: env[1][idx]
        return lambda env: env[idx]

    def _col(self, n):
        return self._column(self.scope.resolve(n[1], n[2], n[3]), n[3])

    def _colidx(self, n):
        return self._column(n[1], n[2])

    def _neg(self, n):
        f = self.compile(n[1])
        return lambda env: _negate(f(env))

    def _pos(self, n):
        f = self.compile(n[1])
        return lambda env: _num(f(env))

    def _not(self, n):
        f = self.compile(n[1])
        return lambda env: not3(f(env))

    def _arith(self, n):
        op, a, b = n[1], self.compile(n[2]), self.compile(n[3])
        return lambda env: arith(op, a(env), b(env))

    def _concat(self, n):
        a, b = self.compile(n[1]), self.compile(n[2])

        def run(env):
            x, y = _text_arg(a(env)), _text_arg(b(env))
            return None if x is None or y is None else x + y
        return run

    _CMP = {"=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
            "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0}

    def _cmp(self, n):
        test, a, b = self._CMP[n[1]], self.compile(n[2]), self.compile(n[3])

        def run(env):
            c = compare(a(env), b(env))
            return None if c is None else int(test(c))
        return run

    def _and(self, n):
        a, b = self.compile(n[1]), self.compile(n[2])
        return lambda env: and3(a(env), b(env))

    def _or(self, n):
        a, b = self.compile(n[1]), self.compile(n[2])
        return lambda env: or3(a(env), b(env))

    def _isnull(self, n):
        f, neg = self.compile(n[1]), n[2]
        return lambda env: int((f(env) is None) != neg)

    def _in(self, n):
        x, items, neg = self.compile(n[1]), [self.compile(i) for i in n[2]], n[3]

        def run(env):
            v = x(env)
            cmps = [compare(v, f(env)) for f in items]
            if v is None:
                res = None
            elif 0 in cmps:
                res = 1
            else:
                res = None if None in cmps else 0
            return not3(res) if neg else res
        return run

    def _between(self, n):
        x, lo, hi, neg = (self.compile(n[1]), self.compile(n[2]), self.compile(n[3]), n[4])

        def run(env):
            v = x(env)
            c1, c2 = compare(v, lo(env)), compare(v, hi(env))
            res = and3(None if c1 is None else int(c1 >= 0),
                       None if c2 is None else int(c2 <= 0))
            return not3(res) if neg else res
        return run

    def _like(self, n):
        x, p, neg = self.compile(n[1]), self.compile(n[2]), n[3]

        def run(env):
            v, pat = _text_arg(x(env)), _text_arg(p(env))
            if v is None or pat is None:
                return None
            res = int(like_match(v, pat))
            return 1 - res if neg else res
        return run

    def _func(self, n):
        written, args, star = n[1], n[2], n[3]
        name = written.upper()
        if name in AGGREGATES:
            return self._aggregate(name, args, star)
        if name not in _SCALARS:
            raise ExecutionError(f"no such function: {written}")
        lo, hi = _SCALAR_ARITY[name]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        fns, impl = [self.compile(a) for a in args], _SCALARS[name]
        return lambda env: impl(*[f(env) for f in fns])

    def _aggregate(self, name, args, star):
        if self.mode != "agg":
            raise ExecutionError(f"misuse of aggregate function {name}")
        if star:
            if name != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {name}")
            return lambda env: len(env[0])
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {name}")
        f = Compiler(self.scope, "row").compile(args[0])

        def run(env):
            vals = [v for v in (f(r) for r in env[0]) if v is not None]
            return aggregate(name, vals)
        return run

