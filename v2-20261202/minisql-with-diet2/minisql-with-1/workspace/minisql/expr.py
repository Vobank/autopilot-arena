"""Expression semantics and compilation of AST expressions into closures.

Name resolution and function checks happen at compile time (before any row is
processed).  A compiled expression is a callable taking one argument: a flat
row (``mode="row"``) or a list of rows forming a group (``mode="group"``).
"""

import math
import operator

from . import nodes
from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")


# ---------------------------------------------------------------- values
def type_name(v):
    """SQL type name of a Python value (NULL -> 'NULL')."""
    if v is None:
        return "NULL"
    if type(v) is int:
        return "INTEGER"
    if type(v) is float:
        return "REAL"
    return "TEXT"


def _is_num(v):
    return type(v) is int or type(v) is float


def _need_num(v, what="operand"):
    if v is not None and type(v) is str:
        raise ExecutionError(f"{what} must be a number, got TEXT")


def _need_text(v, what="operand"):
    if v is not None and type(v) is not str:
        raise ExecutionError(f"{what} must be TEXT, got {type_name(v)}")


def truthy(v):
    """WHERE/ON/HAVING condition: only a nonzero number keeps the row."""
    if v is None:
        return False
    if type(v) is str:
        raise ExecutionError("condition must be a number, got TEXT")
    return v != 0


def _compare_kind(a, b):
    if (type(a) is str) != (type(b) is str):
        raise ExecutionError(f"cannot compare {type_name(a)} with {type_name(b)}")


def _make_cmp(pyop):
    def cmp(a, b):
        if a is None or b is None:
            return None
        _compare_kind(a, b)
        return 1 if pyop(a, b) else 0
    return cmp


def _and3(a, b):
    _need_num(a, "AND operand")
    _need_num(b, "AND operand")
    if (a is not None and a == 0) or (b is not None and b == 0):
        return 0
    if a is None or b is None:
        return None
    return 1


def _or3(a, b):
    _need_num(a, "OR operand")
    _need_num(b, "OR operand")
    if (a is not None and a != 0) or (b is not None and b != 0):
        return 1
    if a is None or b is None:
        return None
    return 0


def _not3(a):
    _need_num(a, "NOT operand")
    if a is None:
        return None
    return 0 if a != 0 else 1


def _arith(fn):
    def op(a, b):
        _need_num(a)
        _need_num(b)
        if a is None or b is None:
            return None
        return fn(a, b)
    return op


def _div(a, b):
    if b == 0:
        return None
    if type(a) is int and type(b) is int:
        q = abs(a) // abs(b)
        return -q if (a < 0) != (b < 0) else q
    return a / b


def _mod(a, b):
    if b == 0:
        return None
    if type(a) is int and type(b) is int:
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    return math.fmod(a, b)


def _concat(a, b):
    _need_text(a)
    _need_text(b)
    if a is None or b is None:
        return None
    return a + b


_ARITH = {
    "+": _arith(operator.add),
    "-": _arith(operator.sub),
    "*": _arith(operator.mul),
    "/": _arith(_div),
    "%": _arith(_mod),
}
_BINARY = {
    "=": _make_cmp(operator.eq), "<>": _make_cmp(operator.ne),
    "<": _make_cmp(operator.lt), "<=": _make_cmp(operator.le),
    ">": _make_cmp(operator.gt), ">=": _make_cmp(operator.ge),
    "AND": _and3, "OR": _or3, "||": _concat, **_ARITH,
}

def _like_match(s, p):
    """Linear-space glob match: % = any sequence, _ = any one character."""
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


def _like(s, pattern):
    _need_text(s, "LIKE operand")
    _need_text(pattern, "LIKE pattern")
    if s is None or pattern is None:
        return None
    return 1 if _like_match(s, pattern) else 0


def _in(x, items):
    """items: already evaluated list of values."""
    if x is None:
        return None
    seen_null = found = False
    for v in items:
        if v is None:
            seen_null = True
            continue
        _compare_kind(x, v)
        if x == v:
            found = True
    if found:
        return 1
    return None if seen_null else 0


_ASCII_UP = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_ASCII_LOW = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def _text_fn(fn):
    def f(s):
        _need_text(s, "argument")
        return None if s is None else fn(s)
    return f


def _abs(v):
    _need_num(v, "argument")
    return None if v is None else abs(v)


def _typeof(v):
    return type_name(v).lower()


def _coalesce(*args):
    for a in args:
        if a is not None:
            return a
    return None


# name -> (min args, max args or None, implementation)
SCALARS = {
    "UPPER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_UP))),
    "LOWER": (1, 1, _text_fn(lambda s: s.translate(_ASCII_LOW))),
    "LENGTH": (1, 1, _text_fn(len)),
    "ABS": (1, 1, _abs),
    "TYPEOF": (1, 1, _typeof),
    "COALESCE": (1, None, _coalesce),
}


# ------------------------------------------------------------ aggregates
def _non_null(values):
    return [v for v in values if v is not None]


def _sum(vals):
    if not vals:
        return None
    for v in vals:
        _need_num(v, "SUM argument")
    if all(type(v) is int for v in vals):
        return sum(vals)
    total = float(vals[0])
    for v in vals[1:]:
        total += v
    return total


def _avg(vals):
    if not vals:
        return None
    for v in vals:
        _need_num(v, "AVG argument")
    if all(type(v) is int for v in vals):
        return float(sum(vals) / len(vals))
    total = float(vals[0])
    for v in vals[1:]:
        total += v
    return total / len(vals)


def _extreme(pick):
    def agg(vals):
        if not vals:
            return None
        kinds = {type(v) is str for v in vals}
        if len(kinds) > 1:
            raise ExecutionError("cannot mix numbers and text in MIN/MAX")
        best = vals[0]
        for v in vals[1:]:
            if pick(v, best):
                best = v
        return best
    return agg


_AGG_FUNCS = {
    "COUNT": len,
    "SUM": _sum,
    "AVG": _avg,
    "MIN": _extreme(operator.lt),
    "MAX": _extreme(operator.gt),
}


def contains_aggregate(node):
    """True if the expression tree contains an aggregate function call."""
    if isinstance(node, nodes.Func):
        if node.name.upper() in AGGREGATES:
            return True
        return any(contains_aggregate(a) for a in node.args)
    if isinstance(node, (nodes.Lit, nodes.Col, nodes.ResolvedCol)):
        return False
    if isinstance(node, (nodes.Unary, nodes.Not, nodes.IsNull)):
        return contains_aggregate(node.operand)
    if isinstance(node, nodes.Binary):
        return contains_aggregate(node.left) or contains_aggregate(node.right)
    if isinstance(node, nodes.InList):
        return contains_aggregate(node.operand) or any(contains_aggregate(i) for i in node.items)
    if isinstance(node, nodes.Between):
        return any(contains_aggregate(x) for x in (node.operand, node.low, node.high))
    if isinstance(node, nodes.Like):
        return contains_aggregate(node.operand) or contains_aggregate(node.pattern)
    return False


# ----------------------------------------------------------------- scope
class Scope:
    """The tables visible to an expression, laid out in one flat row."""

    def __init__(self):
        self.entries = []  # (qualifier lower-case, Table, offset)
        self.width = 0

    def add(self, qualifier, table):
        self.entries.append((qualifier.lower(), table, self.width))
        self.width += len(table.columns)

    def has(self, qualifier):
        return any(q == qualifier.lower() for q, _, _ in self.entries)

    def resolve(self, qual, name):
        """Return (flat index, Column) or raise the 'no such/ambiguous column' error."""
        lname = name.lower()
        matches = []
        for q, table, offset in self.entries:
            if qual is not None and q != qual.lower():
                continue
            idx = table.index.get(lname)
            if idx is not None:
                matches.append((offset + idx, table.columns[idx]))
        written = f"{qual}.{name}" if qual else name
        if not matches:
            raise ExecutionError(f"no such column: {written}")
        if len(matches) > 1:
            raise ExecutionError(f"ambiguous column name: {written}")
        return matches[0]


# -------------------------------------------------------------- compiler
class Compiler:
    def __init__(self, scope, mode="row", group_cols=frozenset()):
        self.scope = scope
        self.mode = mode
        self.group_cols = group_cols

    def compile(self, node):
        method = getattr(self, "_c_" + type(node).__name__)
        return method(node)

    def _c_Lit(self, node):
        value = node.value
        return lambda r: value

    def _column(self, idx, written):
        if self.mode == "group":
            if idx not in self.group_cols:
                raise ExecutionError(
                    f"column {written} must appear in GROUP BY or inside an aggregate function")
            return lambda g: g[0][idx]
        return lambda r: r[idx]

    def _c_Col(self, node):
        idx, _ = self.scope.resolve(node.qual, node.name)
        return self._column(idx, node.written)

    def _c_ResolvedCol(self, node):
        return self._column(node.index, f"#{node.index}")

    def _c_Unary(self, node):
        inner = self.compile(node.operand)
        neg = node.op == "-"

        def f(r):
            v = inner(r)
            _need_num(v)
            return -v if neg and v is not None else v
        return f

    def _c_Binary(self, node):
        left, right = self.compile(node.left), self.compile(node.right)
        op = _BINARY[node.op]
        return lambda r: op(left(r), right(r))

    def _c_Not(self, node):
        inner = self.compile(node.operand)
        return lambda r: _not3(inner(r))

    def _c_IsNull(self, node):
        inner = self.compile(node.operand)
        want = 0 if node.negated else 1
        return lambda r: want if inner(r) is None else 1 - want

    def _c_InList(self, node):
        operand = self.compile(node.operand)
        items = [self.compile(i) for i in node.items]
        negated = node.negated

        def f(r):
            res = _in(operand(r), [i(r) for i in items])
            return _not3(res) if negated else res
        return f

    def _c_Between(self, node):
        operand, low, high = (self.compile(x) for x in (node.operand, node.low, node.high))
        ge, le, negated = _BINARY[">="], _BINARY["<="], node.negated

        def f(r):
            x = operand(r)
            res = _and3(ge(x, low(r)), le(x, high(r)))
            return _not3(res) if negated else res
        return f

    def _c_Like(self, node):
        operand, pattern = self.compile(node.operand), self.compile(node.pattern)
        negated = node.negated

        def f(r):
            res = _like(operand(r), pattern(r))
            return _not3(res) if negated else res
        return f

    def _c_Func(self, node):
        name = node.name.upper()
        if name in AGGREGATES:
            return self._aggregate(node, name)
        spec = SCALARS.get(name)
        if spec is None:
            raise ExecutionError(f"no such function: {node.name}")
        lo, hi, fn = spec
        n = len(node.args)
        if node.star or n < lo or (hi is not None and n > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        args = [self.compile(a) for a in node.args]
        return lambda r: fn(*[a(r) for a in args])

    def _aggregate(self, node, name):
        if self.mode != "group":
            raise ExecutionError(f"misuse of aggregate function {name}")
        if node.star:
            if name != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {name}")
            return lambda g: len(g)
        if len(node.args) != 1:
            raise ExecutionError(f"wrong number of arguments to {name}")
        # the argument is evaluated per row; nested aggregates are misuse
        arg = Compiler(self.scope, "row").compile(node.args[0])
        fn = _AGG_FUNCS[name]
        return lambda g: fn(_non_null([arg(row) for row in g]))
