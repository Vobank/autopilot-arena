"""Expression compilation: AST -> closures ``f(row) -> value`` with name resolution up front."""

import math

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")


# -- name resolution ---------------------------------------------------------
class Scope:
    """The columns visible to an expression: a list of (table key, Table) laid out side by side."""

    def __init__(self, tables):
        self.tables = tables  # [(key, Table)]
        self.offsets = []
        off = 0
        for _, t in tables:
            self.offsets.append(off)
            off += len(t.columns)
        self.width = off

    def prefix(self, n):
        return Scope(self.tables[:n])

    def resolve(self, qual, name, written):
        lname = name.lower()
        if qual is not None:
            lq = qual.lower()
            for (key, t), off in zip(self.tables, self.offsets):
                if key == lq:
                    if lname in t.pos:
                        return off + t.pos[lname]
                    break
            raise ExecutionError(f"no such column: {written}")
        found = [off + t.pos[lname] for (_, t), off in zip(self.tables, self.offsets) if lname in t.pos]
        if not found:
            raise ExecutionError(f"no such column: {written}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {written}")
        return found[0]


def has_agg(node):
    """True if the AST contains an aggregate function call."""
    if isinstance(node, tuple):
        if node and node[0] == "func" and node[1].upper() in AGGREGATES:
            return True
        return any(has_agg(x) for x in node[1:])
    if isinstance(node, list):
        return any(has_agg(x) for x in node)
    return False


# -- value helpers -----------------------------------------------------------
def isnum(v):
    return type(v) in (int, float)


def _need_num(*vals):
    for v in vals:
        if v is not None and not isnum(v):
            raise ExecutionError("operand must be a number")


def truth(v):
    """WHERE/ON/HAVING semantics: only a nonzero number is true."""
    if v is None:
        return False
    if isnum(v):
        return v != 0
    raise ExecutionError("condition must be a number")


def compare(a, b):
    """Three-way compare returning -1/0/1, or None when either side is NULL."""
    if a is None or b is None:
        return None
    if isnum(a) and isnum(b):
        return (a > b) - (a < b)
    if isinstance(a, str) and isinstance(b, str):
        return (a > b) - (a < b)
    raise ExecutionError("cannot compare a number with text")


_CMP = {
    "=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
    "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0,
}


def _and(a, b):
    _need_num(a, b)
    if a == 0 and a is not None or b == 0 and b is not None:
        return 0
    return None if a is None or b is None else 1


def _or(a, b):
    _need_num(a, b)
    if a is not None and a != 0 or b is not None and b != 0:
        return 1
    return None if a is None or b is None else 0


def _not(a):
    _need_num(a)
    return None if a is None else int(a == 0)


def _arith(op, a, b):
    _need_num(a, b)
    if a is None or b is None:
        return None
    both_int = isinstance(a, int) and isinstance(b, int)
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
            return -q if (a < 0) != (b < 0) else q
        return float(a) / float(b)
    if both_int:  # "%"
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    return math.fmod(float(a), float(b))


def _concat(a, b):
    for v in (a, b):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("|| needs text operands")
    return None if a is None or b is None else a + b


def _like_match(s, p):
    """Wildcard match (% any run, _ one char) without regex backtracking blowup."""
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
            raise ExecutionError("LIKE needs text operands")
    if s is None or p is None:
        return None
    return int(_like_match(s, p))


# -- scalar functions ----------------------------------------------------------
_UPPER = {c: c - 32 for c in range(97, 123)}
_LOWER = {c: c + 32 for c in range(65, 91)}


def _text_fn(fn):
    def impl(v):
        if v is None:
            return None
        if not isinstance(v, str):
            raise ExecutionError("argument must be text")
        return fn(v)
    return impl


def _abs(v):
    if v is None:
        return None
    if not isnum(v):
        raise ExecutionError("ABS needs a number")
    return abs(v)


def _typeof(v):
    return "null" if v is None else {int: "integer", float: "real"}.get(type(v), "text")


def _coalesce(*vals):
    for v in vals:
        if v is not None:
            return v
    return None


# name -> (min args, max args or None, implementation)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_UPPER))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_LOWER))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


# -- aggregates ------------------------------------------------------------------
def _agg_sum(vals):
    acc = None
    for v in vals:
        acc = v if acc is None else acc + v
    return acc


def _agg_minmax(vals, pick_max):
    if not vals:
        return None
    if all(isnum(v) for v in vals) or all(isinstance(v, str) for v in vals):
        best = vals[0]
        for v in vals[1:]:
            if (v > best) if pick_max else (v < best):
                best = v
        return best
    raise ExecutionError("cannot mix numbers and text in MIN/MAX")


def _run_aggregate(name, arg, rows):
    if arg is None:  # COUNT(*)
        return len(rows)
    vals = [v for v in (arg(r) for r in rows) if v is not None]
    if name == "COUNT":
        return len(vals)
    if name in ("SUM", "AVG"):
        if not all(isnum(v) for v in vals):
            raise ExecutionError(f"{name} needs numbers")
        if not vals:
            return None
        total = _agg_sum(vals)
        return total if name == "SUM" else total / len(vals)
    return _agg_minmax(vals, name == "MAX")


class GroupState:
    """Holds the rows of the group currently being evaluated (read by aggregate closures)."""

    def __init__(self):
        self.rows = []


# -- the compiler ------------------------------------------------------------------
class Compiler:
    """Compile ASTs against a scope.

    ``group`` is None outside aggregate queries; otherwise a ``GroupState`` and ``group_cols``
    (positions of bare GROUP BY columns) enables aggregates and the GROUP BY column check.
    """

    def __init__(self, scope, group=None, group_cols=None):
        self.scope = scope
        self.group = group
        self.group_cols = group_cols or set()

    def compile(self, n, in_agg=False):
        return getattr(self, "c_" + n[0])(n, in_agg)

    def c_lit(self, n, in_agg):
        v = n[1]
        return lambda row: v

    def c_col(self, n, in_agg):
        i = self.scope.resolve(n[1], n[2], n[3])
        if self.group is not None and not in_agg and i not in self.group_cols:
            raise ExecutionError(f"column {n[3]} must appear in GROUP BY or inside an aggregate")
        return lambda row: row[i]

    def c_un(self, n, in_agg):
        e = self.compile(n[2], in_agg)
        neg = n[1] == "-"

        def f(row):
            v = e(row)
            _need_num(v)
            return -v if neg and v is not None else v
        return f

    def c_not(self, n, in_agg):
        e = self.compile(n[1], in_agg)
        return lambda row: _not(e(row))

    def c_bin(self, n, in_agg):
        op = n[1]
        a, b = self.compile(n[2], in_agg), self.compile(n[3], in_agg)
        if op in _CMP:
            pred = _CMP[op]

            def f(row):
                c = compare(a(row), b(row))
                return None if c is None else int(pred(c))
        elif op == "AND":
            def f(row):
                return _and(a(row), b(row))
        elif op == "OR":
            def f(row):
                return _or(a(row), b(row))
        elif op == "||":
            def f(row):
                return _concat(a(row), b(row))
        else:
            def f(row):
                return _arith(op, a(row), b(row))
        return f

    def c_isnull(self, n, in_agg):
        e = self.compile(n[1], in_agg)
        neg = n[2]
        return lambda row: int((e(row) is None) != neg)

    def c_in(self, n, in_agg):
        e = self.compile(n[1], in_agg)
        items = [self.compile(x, in_agg) for x in n[2]]
        neg = n[3]

        def f(row):
            x = e(row)
            vals = [i(row) for i in items]
            if x is None:
                return None
            found = unknown = False
            for v in vals:
                c = compare(x, v)
                if c is None:
                    unknown = True
                elif c == 0:
                    found = True
            res = 1 if found else None if unknown else 0
            return _not(res) if neg else res
        return f

    def c_between(self, n, in_agg):
        e, lo, hi = (self.compile(x, in_agg) for x in n[1:4])
        neg = n[4]

        def f(row):
            x, a, b = e(row), lo(row), hi(row)
            c1, c2 = compare(x, a), compare(x, b)
            res = _and(None if c1 is None else int(c1 >= 0), None if c2 is None else int(c2 <= 0))
            return _not(res) if neg else res
        return f

    def c_like(self, n, in_agg):
        e, p = self.compile(n[1], in_agg), self.compile(n[2], in_agg)
        neg = n[3]

        def f(row):
            res = _like(e(row), p(row))
            return _not(res) if neg else res
        return f

    def c_func(self, n, in_agg):
        _, written, args, star = n
        name = written.upper()
        if name in AGGREGATES:
            return self._aggregate(name, args, star, in_agg)
        if name not in SCALARS:
            raise ExecutionError(f"no such function: {written}")
        lo, hi, impl = SCALARS[name]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        cargs = [self.compile(a, in_agg) for a in args]
        return lambda row: impl(*[a(row) for a in cargs])

    def _aggregate(self, name, args, star, in_agg):
        if self.group is None or in_agg:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if len(args) + star != 1 or (star and name != "COUNT"):
            raise ExecutionError(f"wrong number of arguments to {name}")
        arg = None if star else self.compile(args[0], True)
        state = self.group
        return lambda row: _run_aggregate(name, arg, state.rows)
