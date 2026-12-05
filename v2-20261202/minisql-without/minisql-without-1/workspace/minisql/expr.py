"""Expression compilation: name resolution up front, closures `f(row, grp)` after.

`row` is the concatenated tuple of all FROM tables; `grp` is the list of rows of the
current group (aggregate queries only).
"""
import math
import re
import string
from functools import lru_cache

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")


# -- helpers -----------------------------------------------------------------

def is_num(v):
    return type(v) is int or type(v) is float


def _need_num(v):
    if v is not None and not is_num(v):
        raise ExecutionError("expected a number")


def _need_text(v):
    if v is not None and not isinstance(v, str):
        raise ExecutionError("expected text")


def tri(v):
    """Three-valued truth of an operand: None, True or False."""
    if v is None:
        return None
    if not is_num(v):
        raise ExecutionError("expected a number")
    return v != 0


def keep(v):
    """WHERE/ON/HAVING semantics: only a TRUE condition keeps the row."""
    return tri(v) is True


def compare(a, b):
    if a is None or b is None:
        return None
    if is_num(a) and is_num(b) or isinstance(a, str) and isinstance(b, str):
        return (a > b) - (a < b)
    raise ExecutionError("cannot compare a number with text")


_CMP = {
    "=": lambda x: x == 0, "<>": lambda x: x != 0, "<": lambda x: x < 0,
    "<=": lambda x: x <= 0, ">": lambda x: x > 0, ">=": lambda x: x >= 0,
}


def _cmp_value(op, a, b):
    x = compare(a, b)
    return None if x is None else int(_CMP[op](x))


def _and(a, b):
    if a is False or b is False:
        return 0
    return None if a is None or b is None else 1


def _or(a, b):
    if a is True or b is True:
        return 1
    return None if a is None or b is None else 0


def _arith(op, a, b):
    _need_num(a)
    _need_num(b)
    if a is None or b is None:
        return None
    both_int = type(a) is int and type(b) is int
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if both_int:
        if b == 0:
            return None
        if op == "/":
            q = abs(a) // abs(b)
            return q if (a < 0) == (b < 0) else -q
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    if b == 0:
        return None
    if op == "/":
        return float(a) / float(b)
    return math.fmod(float(a), float(b))


def _concat(a, b):
    _need_text(a)
    _need_text(b)
    return None if a is None or b is None else a + b


@lru_cache(maxsize=256)
def _like_regex(pattern):
    out = []
    for ch in pattern:
        out.append(".*" if ch == "%" else "." if ch == "_" else re.escape(ch))
    return re.compile("".join(out), re.DOTALL)


def _like(s, p):
    _need_text(s)
    _need_text(p)
    if s is None or p is None:
        return None
    return int(_like_regex(p).fullmatch(s) is not None)


# -- scalar functions ----------------------------------------------------------

_UPPER = str.maketrans(string.ascii_lowercase, string.ascii_uppercase)
_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def _text_fn(fn):
    def run(args):
        _need_text(args[0])
        return None if args[0] is None else fn(args[0])
    return run


def _abs(args):
    _need_num(args[0])
    return None if args[0] is None else abs(args[0])


def _typeof(args):
    v = args[0]
    return "null" if v is None else "integer" if type(v) is int else \
        "real" if type(v) is float else "text"


def _coalesce(args):
    return next((v for v in args if v is not None), None)


# name -> (argument count or None for "at least one", implementation)
SCALARS = {
    "UPPER": (1, _text_fn(lambda s: s.translate(_UPPER))),
    "LOWER": (1, _text_fn(lambda s: s.translate(_LOWER))),
    "LENGTH": (1, _text_fn(len)),
    "ABS": (1, _abs),
    "TYPEOF": (1, _typeof),
    "COALESCE": (None, _coalesce),
}


# -- aggregates ----------------------------------------------------------------

def _aggregate(name, vals):
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("SUM", "AVG"):
        for v in vals:
            _need_num(v)
        if name == "SUM" and all(type(v) is int for v in vals):
            return sum(vals)
        total = 0.0
        for v in vals:
            total += v
        return total if name == "SUM" else total / len(vals)
    if len({isinstance(v, str) for v in vals}) > 1:
        raise ExecutionError(f"{name} over mixed text and numbers")
    return min(vals) if name == "MIN" else max(vals)


# -- scope ---------------------------------------------------------------------

class Scope:
    """The tables visible to an expression and where their columns sit in a row."""

    def __init__(self):
        self.tables = []      # (qualifier lowercase, Table, offset)
        self.width = 0

    def add(self, qualifier, table):
        q = qualifier.lower()
        if any(q == t[0] for t in self.tables):
            raise ExecutionError(f"table name specified more than once: {qualifier}")
        self.tables.append((q, table, self.width))
        self.width += len(table.columns)

    def resolve(self, qualifier, name):
        """Return (row index, declared column name)."""
        found = []
        for q, table, offset in self.tables:
            if qualifier is not None and q != qualifier.lower():
                continue
            for i, c in enumerate(table.columns):
                if c.name.lower() == name.lower():
                    found.append((offset + i, c.name))
        written = name if qualifier is None else f"{qualifier}.{name}"
        if not found:
            raise ExecutionError(f"no such column: {written}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {written}")
        return found[0]


def walk(node):
    """Yield every expression node in the tree."""
    if isinstance(node, tuple) and node and isinstance(node[0], str):
        yield node
        children = node[1:]
    elif isinstance(node, list):
        children = node
    else:
        return
    for child in children:
        yield from walk(child)


def has_aggregate(node):
    return any(n[0] == "func" and n[1].upper() in AGGREGATES for n in walk(node))


class Compiler:
    """Compile expression nodes into closures, resolving every name immediately.

    allow_agg: aggregate calls permitted (select list, HAVING, ORDER BY).
    group_cols: None for non-aggregate queries, else the set of row indices that may
    appear outside aggregates.
    """

    def __init__(self, scope, allow_agg=False, group_cols=None):
        self.scope, self.allow_agg, self.group_cols = scope, allow_agg, group_cols

    def c(self, node, in_agg=False):
        return getattr(self, "_" + node[0])(node, in_agg)

    def _lit(self, node, in_agg):
        v = node[1]
        return lambda row, grp: v

    def _col(self, node, in_agg):
        return self.column(self.scope.resolve(node[1], node[2])[0], in_agg)

    def _ci(self, node, in_agg):
        return self.column(node[1], in_agg)

    def column(self, idx, in_agg=False):
        if self.group_cols is not None and not in_agg and idx not in self.group_cols:
            raise ExecutionError("column must appear in GROUP BY or inside an aggregate")
        return lambda row, grp: row[idx]

    def _un(self, node, in_agg):
        f, neg = self.c(node[2], in_agg), node[1] == "-"

        def run(row, grp):
            v = f(row, grp)
            _need_num(v)
            return -v if neg and v is not None else v
        return run

    def _bin(self, node, in_agg):
        op = node[1]
        l, r = self.c(node[2], in_agg), self.c(node[3], in_agg)
        fn = _concat if op == "||" else (lambda a, b: _arith(op, a, b))
        return lambda row, grp: fn(l(row, grp), r(row, grp))

    def _cmp(self, node, in_agg):
        op = node[1]
        l, r = self.c(node[2], in_agg), self.c(node[3], in_agg)
        return lambda row, grp: _cmp_value(op, l(row, grp), r(row, grp))

    def _and(self, node, in_agg):
        l, r = self.c(node[1], in_agg), self.c(node[2], in_agg)
        return lambda row, grp: _and(tri(l(row, grp)), tri(r(row, grp)))

    def _or(self, node, in_agg):
        l, r = self.c(node[1], in_agg), self.c(node[2], in_agg)
        return lambda row, grp: _or(tri(l(row, grp)), tri(r(row, grp)))

    def _not(self, node, in_agg):
        f = self.c(node[1], in_agg)

        def run(row, grp):
            t = tri(f(row, grp))
            return None if t is None else int(not t)
        return run

    def _isnull(self, node, in_agg):
        f, neg = self.c(node[1], in_agg), node[2]
        return lambda row, grp: int((f(row, grp) is None) != neg)

    def _in(self, node, in_agg):
        x = self.c(node[1], in_agg)
        items = [self.c(i, in_agg) for i in node[2]]
        neg = node[3]

        def run(row, grp):
            v = x(row, grp)
            results = [compare(v, f(row, grp)) for f in items]
            if v is None:
                return None
            if 0 in results:
                out = 1
            else:
                out = None if None in results else 0
            return out if out is None or not neg else 1 - out
        return run

    def _between(self, node, in_agg):
        x, lo, hi = (self.c(n, in_agg) for n in node[1:4])
        neg = node[4]

        def run(row, grp):
            v = x(row, grp)
            a = _cmp_value(">=", v, lo(row, grp))
            b = _cmp_value("<=", v, hi(row, grp))
            out = _and(None if a is None else bool(a), None if b is None else bool(b))
            return out if out is None or not neg else 1 - out
        return run

    def _like(self, node, in_agg):
        x, p = self.c(node[1], in_agg), self.c(node[2], in_agg)
        neg = node[3]

        def run(row, grp):
            out = _like(x(row, grp), p(row, grp))
            return out if out is None or not neg else 1 - out
        return run

    def _func(self, node, in_agg):
        _, written, args, star = node
        name = written.upper()
        if name in AGGREGATES:
            return self.aggregate(name, args, star, in_agg)
        if name not in SCALARS:
            raise ExecutionError(f"no such function: {written}")
        count, impl = SCALARS[name]
        if star or (len(args) != count if count else not args):
            raise ExecutionError(f"wrong number of arguments to {name}")
        fns = [self.c(a, in_agg) for a in args]
        return lambda row, grp: impl([f(row, grp) for f in fns])

    def aggregate(self, name, args, star, in_agg):
        if not self.allow_agg or in_agg:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if star:
            if name != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {name}")
            return lambda row, grp: len(grp)
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {name}")
        inner = self.c(args[0], True)

        def run(row, grp):
            vals = [v for v in (inner(r, None) for r in grp) if v is not None]
            return _aggregate(name, vals)
        return run
