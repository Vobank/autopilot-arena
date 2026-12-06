"""Expression compiler: AST nodes -> Python closures, plus SQL value semantics."""

import math

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")
_SCALARS = {"UPPER": (1, 1), "LOWER": (1, 1), "LENGTH": (1, 1), "ABS": (1, 1),
            "TYPEOF": (1, 1), "COALESCE": (2, None)}
_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def isnum(v):
    return isinstance(v, (int, float))


def type_name(v):
    return {int: "INTEGER", float: "REAL", str: "TEXT"}[type(v)]


def truth(v):
    """WHERE/ON/HAVING condition: True only for a nonzero number."""
    if v is None:
        return False
    if isinstance(v, str):
        raise ExecutionError("condition must be a number")
    return v != 0


def _boolean(v):
    if isinstance(v, str):
        raise ExecutionError("TEXT used as a boolean")
    return v


def _need_num(*vals):
    for v in vals:
        if isinstance(v, str):
            raise ExecutionError("arithmetic on TEXT")


def _compare(op, a, b):
    if a is None or b is None:
        return None
    if isinstance(a, str) != isinstance(b, str):
        raise ExecutionError("cannot compare a number with TEXT")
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


def _and(a, b):
    _boolean(a), _boolean(b)
    if a == 0 and a is not None or b == 0 and b is not None:
        return 0
    if a is None or b is None:
        return None
    return 1


def _or(a, b):
    _boolean(a), _boolean(b)
    if a is not None and a != 0 or b is not None and b != 0:
        return 1
    if a is None or b is None:
        return None
    return 0


def _not(a):
    _boolean(a)
    return None if a is None else int(a == 0)


def _arith(op, a, b):
    _need_num(a, b)
    if a is None or b is None:
        return None
    both_int = isinstance(a, int) and isinstance(b, int)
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
    return math.fmod(a, b)


def _concat(a, b):
    for v in (a, b):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("|| needs TEXT operands")
    return None if a is None or b is None else a + b


def _like_match(text, pat):
    """Glob match (% any run, _ one char) in O(len(text) * len(pat)) worst case."""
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


def _like(a, p):
    for v in (a, p):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("LIKE needs TEXT operands")
    if a is None or p is None:
        return None
    return int(_like_match(a, p))


def _scalar(name, args):
    if name == "TYPEOF":
        v = args[0]
        return "null" if v is None else type_name(v).lower()
    if name == "COALESCE":
        return next((v for v in args if v is not None), None)
    v = args[0]
    if v is None:
        return None
    if name == "ABS":
        if isinstance(v, str):
            raise ExecutionError("ABS needs a number")
        return abs(v)
    if not isinstance(v, str):
        raise ExecutionError(f"{name} needs TEXT")
    if name == "UPPER":
        return v.translate(_UPPER)
    if name == "LOWER":
        return v.translate(_LOWER)
    return len(v)


def aggregate(name, vals):
    """Compute aggregate ``name`` over already-evaluated input values."""
    vals = [v for v in vals if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("MIN", "MAX"):
        if len({isinstance(v, str) for v in vals}) > 1:
            raise ExecutionError(f"{name} over mixed types")
        return min(vals) if name == "MIN" else max(vals)
    _need_num(*vals)
    if all(isinstance(v, int) for v in vals):
        total = sum(vals)
    else:
        total = float(vals[0])
        for v in vals[1:]:
            total += float(v)
    return total if name == "SUM" else total / len(vals)


def walk(node):
    """Yield every expression node under (and including) ``node``."""
    yield node
    for part in node[1:]:
        if isinstance(part, tuple) and part and isinstance(part[0], str):
            yield from walk(part)
        elif isinstance(part, list):
            for p in part:
                if isinstance(p, tuple):
                    yield from walk(p)


def is_aggregate_call(node):
    return node[0] == "func" and node[1].upper() in AGGREGATES


def contains_aggregate(node):
    return any(is_aggregate_call(n) for n in walk(node))


class Scope:
    """Columns visible to an expression: entries are (qualifier, table, offset)."""

    def __init__(self, entries=()):
        self.entries = list(entries)

    def limited(self, k):
        return Scope(self.entries[:k])

    def resolve(self, qual, name):
        low = name.lower()
        if qual is not None:
            for q, table, off in self.entries:
                if q == qual.lower() and low in table.index:
                    return off + table.index[low]
            raise ExecutionError(f"no such column: {qual}.{name}")
        found = [off + table.index[low] for _, table, off in self.entries if low in table.index]
        if not found:
            raise ExecutionError(f"no such column: {name}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {name}")
        return found[0]

    def declared(self, idx):
        for _, table, off in self.entries:
            if off <= idx < off + len(table.columns):
                return table.columns[idx - off].name
        raise IndexError(idx)


class Compiler:
    """Compile expressions in row mode, or group mode when ``group_cols`` is a set.

    A row-mode closure takes a flat row; a group-mode closure takes a list of rows.
    """

    def __init__(self, scope, group_cols=None):
        self.scope = scope
        self.group_cols = group_cols

    def compile(self, node):
        return getattr(self, "c_" + node[0])(node)

    def c_lit(self, n):
        v = n[1]
        return lambda e: v

    def c_col(self, n):
        return self._index(self.scope.resolve(n[1], n[2]))

    def c_colidx(self, n):
        return self._index(n[1])

    def _index(self, i):
        if self.group_cols is None:
            return lambda r: r[i]
        if i not in self.group_cols:
            raise ExecutionError(f"column {self.scope.declared(i)} must appear in GROUP BY")
        return lambda g: g[0][i]

    def c_neg(self, n):
        f = self.compile(n[1])

        def neg(e):
            v = f(e)
            _need_num(v)
            return None if v is None else -v
        return neg

    def c_pos(self, n):
        f = self.compile(n[1])

        def pos(e):
            v = f(e)
            _need_num(v)
            return v
        return pos

    def c_not(self, n):
        f = self.compile(n[1])
        return lambda e: _not(f(e))

    def _pair(self, n, fn):
        a, b = self.compile(n[-2]), self.compile(n[-1])
        return lambda e: fn(a(e), b(e))

    def c_and(self, n):
        return self._pair(n, _and)

    def c_or(self, n):
        return self._pair(n, _or)

    def c_concat(self, n):
        return self._pair(n, _concat)

    def c_cmp(self, n):
        op = n[1]
        return self._pair(n, lambda a, b: _compare(op, a, b))

    def c_bin(self, n):
        op = n[1]
        return self._pair(n, lambda a, b: _arith(op, a, b))

    def c_isnull(self, n):
        f, neg = self.compile(n[1]), n[2]
        return lambda e: int((f(e) is None) != neg)

    def c_in(self, n):
        f = self.compile(n[1])
        items = [self.compile(x) for x in n[2]]
        neg = n[3]

        def in_(e):
            x = f(e)
            results = [_compare("=", x, i(e)) for i in items]
            if x is None:
                r = None
            elif 1 in results:
                r = 1
            else:
                r = None if any(i is None for i in results) else 0
            return _not(r) if neg else r
        return in_

    def c_between(self, n):
        f, lo, hi, neg = self.compile(n[1]), self.compile(n[2]), self.compile(n[3]), n[4]

        def between(e):
            x, a, b = f(e), lo(e), hi(e)
            r = _and(_compare(">=", x, a), _compare("<=", x, b))
            return _not(r) if neg else r
        return between

    def c_like(self, n):
        f, p, neg = self.compile(n[1]), self.compile(n[2]), n[3]

        def like(e):
            r = _like(f(e), p(e))
            return _not(r) if neg else r
        return like

    def c_func(self, n):
        name, args, star = n[1].upper(), n[2], n[3]
        if name in AGGREGATES:
            return self._aggregate(n, name, args, star)
        if name not in _SCALARS:
            raise ExecutionError(f"no such function: {n[1]}")
        lo, hi = _SCALARS[name]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        fs = [self.compile(a) for a in args]
        return lambda e: _scalar(name, [f(e) for f in fs])

    def _aggregate(self, n, name, args, star):
        if self.group_cols is None:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if star:
            if name != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {name}")
            return lambda g: len(g)
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {name}")
        inner = Compiler(self.scope)  # row mode: nested aggregates are misuse
        f = inner.compile(args[0])
        return lambda g: aggregate(name, [f(r) for r in g])
