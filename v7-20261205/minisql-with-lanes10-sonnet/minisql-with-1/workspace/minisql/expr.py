"""Expression binding: resolves names and turns AST nodes into closures.

A bound expression is a callable taking a context: a flat row (list/tuple) in row
mode, or a list of rows (one group) in group mode.
"""
import math

from .errors import ExecutionError

AGGREGATES = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX"})
SCALARS = {"UPPER": (1, 1), "LOWER": (1, 1), "LENGTH": (1, 1), "ABS": (1, 1),
           "TYPEOF": (1, 1), "COALESCE": (1, None)}
_UP = {i: i - 32 for i in range(ord("a"), ord("z") + 1)}
_LOW = {i: i + 32 for i in range(ord("A"), ord("Z") + 1)}


def type_name(v):
    if isinstance(v, str):
        return "TEXT"
    return "INTEGER" if isinstance(v, int) else "REAL"


def truthy(v):
    """WHERE/ON/HAVING condition: only a nonzero number keeps the row."""
    if v is None:
        return False
    if isinstance(v, str):
        raise ExecutionError("condition must be a number, got TEXT")
    return v != 0


def has_aggregate(node):
    if isinstance(node, tuple):
        if node and node[0] == "func" and node[1].upper() in AGGREGATES:
            return True
        return any(has_aggregate(x) for x in node[1:])
    if isinstance(node, list):
        return any(has_aggregate(x) for x in node)
    return False


class Scope:
    """Ordered FROM tables: (qualifier, Table, column offset)."""

    def __init__(self):
        self.entries = []
        self.width = 0

    def add(self, qual, table):
        if any(q.lower() == qual.lower() for q, _, _ in self.entries):
            raise ExecutionError(f"duplicate table name in FROM: {qual}")
        self.entries.append((qual, table, self.width))
        self.width += len(table.columns)

    def resolve(self, qual, name, text):
        lname = name.lower()
        if qual is None:
            hits = [off + i for _, t, off in self.entries
                    for i, c in enumerate(t.columns) if c.lname == lname]
        else:
            hits = [off + i for q, t, off in self.entries if q.lower() == qual.lower()
                    for i, c in enumerate(t.columns) if c.lname == lname]
        if not hits:
            raise ExecutionError(f"no such column: {text}")
        if len(hits) > 1:
            raise ExecutionError(f"ambiguous column name: {text}")
        return hits[0]


def _num(v):
    if isinstance(v, str):
        raise ExecutionError("arithmetic on TEXT")
    return v


def _arith(op, a, b):
    a, b = _num(a) if a is not None else None, _num(b) if b is not None else None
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


def _comparable(a, b):
    if isinstance(a, str) != isinstance(b, str):
        raise ExecutionError(f"cannot compare {type_name(a)} with {type_name(b)}")


_CMP = {"=": lambda a, b: a == b, "<>": lambda a, b: a != b, "<": lambda a, b: a < b,
        "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}


def _compare(op, a, b):
    if a is None or b is None:
        return None
    _comparable(a, b)
    return 1 if _CMP[op](a, b) else 0


def _concat(a, b):
    for v in (a, b):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("|| needs TEXT operands")
    return None if a is None or b is None else a + b


def _bool_operand(v):
    if isinstance(v, str):
        raise ExecutionError("logical operand must be a number")
    return v


def _and(a, b):
    _bool_operand(a), _bool_operand(b)
    if (a is not None and a == 0) or (b is not None and b == 0):
        return 0
    return None if a is None or b is None else 1


def _or(a, b):
    _bool_operand(a), _bool_operand(b)
    if (a is not None and a != 0) or (b is not None and b != 0):
        return 1
    return None if a is None or b is None else 0


def _not(a):
    _bool_operand(a)
    return None if a is None else (0 if a != 0 else 1)


def _like_match(s, p):
    """Wildcard match (% any run, _ any char) with greedy backtracking, O(len(s)*len(p))."""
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


def _like(a, p):
    for v in (a, p):
        if v is not None and not isinstance(v, str):
            raise ExecutionError("LIKE needs TEXT operands")
    if a is None or p is None:
        return None
    return 1 if _like_match(a, p) else 0


def _scalar(name, vals):
    if name == "TYPEOF":
        v = vals[0]
        return "null" if v is None else type_name(v).lower()
    if name == "COALESCE":
        return next((v for v in vals if v is not None), None)
    v = vals[0]
    if v is None:
        return None
    if name == "ABS":
        if isinstance(v, str):
            raise ExecutionError("ABS needs a number")
        return abs(v)
    if not isinstance(v, str):
        raise ExecutionError(f"{name} needs TEXT")
    if name == "UPPER":
        return v.translate(_UP)
    if name == "LOWER":
        return v.translate(_LOW)
    return len(v)


def _aggregate(name, vals, nrows):
    if name == "COUNT":
        return nrows if vals is None else sum(1 for v in vals if v is not None)
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    if name in ("SUM", "AVG"):
        if any(isinstance(v, str) for v in vals):
            raise ExecutionError(f"{name} needs numbers")
        total = 0
        for v in vals:
            total += v
        if name == "AVG":
            return total / len(vals)
        return total if all(isinstance(v, int) for v in vals) else float(total)
    strs = sum(1 for v in vals if isinstance(v, str))
    if 0 < strs < len(vals):
        raise ExecutionError(f"{name} over mixed TEXT and numbers")
    return min(vals) if name == "MIN" else max(vals)


class Binder:
    """Binds expressions against a Scope.

    group=None: row mode, aggregates are rejected.  group=set(columns): group mode,
    aggregates allowed and bare columns must be in ``group``.
    """

    def __init__(self, scope, group=None):
        self.scope = scope
        self.group = group
        self._row_binder = Binder(scope) if group is not None else self

    def bind(self, node):
        return getattr(self, "b_" + node[0])(node)

    def b_lit(self, node):
        v = node[1]
        return lambda ctx: v

    def b_col(self, node):
        idx = self.scope.resolve(node[1], node[2], node[3])
        if self.group is None:
            return lambda ctx: ctx[idx]
        if idx not in self.group:
            raise ExecutionError(f"column {node[3]} must appear in GROUP BY or an aggregate")
        return lambda ctx: ctx[0][idx]

    def b_un(self, node):
        f, neg = self.bind(node[2]), node[1] == "-"

        def run(ctx):
            v = f(ctx)
            if v is None:
                return None
            if isinstance(v, str):
                raise ExecutionError("unary operator needs a number")
            return -v if neg else v
        return run

    def b_bin(self, node):
        op = node[1]
        fa, fb = self.bind(node[2]), self.bind(node[3])
        if op in _CMP:
            return lambda ctx: _compare(op, fa(ctx), fb(ctx))
        if op == "||":
            return lambda ctx: _concat(fa(ctx), fb(ctx))
        return lambda ctx: _arith(op, fa(ctx), fb(ctx))

    def b_and(self, node):
        fa, fb = self.bind(node[1]), self.bind(node[2])
        return lambda ctx: _and(fa(ctx), fb(ctx))

    def b_or(self, node):
        fa, fb = self.bind(node[1]), self.bind(node[2])
        return lambda ctx: _or(fa(ctx), fb(ctx))

    def b_not(self, node):
        f = self.bind(node[1])
        return lambda ctx: _not(f(ctx))

    def b_isnull(self, node):
        f, neg = self.bind(node[1]), node[2]
        return lambda ctx: 1 if (f(ctx) is None) != neg else 0

    def b_in(self, node):
        fx, fitems, neg = self.bind(node[1]), [self.bind(i) for i in node[2]], node[3]

        def run(ctx):
            x = fx(ctx)
            vals = [f(ctx) for f in fitems]
            if x is None:
                return None
            found = saw_null = False
            for v in vals:
                if v is None:
                    saw_null = True
                elif _compare("=", x, v):
                    found = True
            res = 1 if found else None if saw_null else 0
            return _not(res) if neg else res
        return run

    def b_between(self, node):
        fx, flo, fhi, neg = (self.bind(node[1]), self.bind(node[2]),
                             self.bind(node[3]), node[4])

        def run(ctx):
            x, lo, hi = fx(ctx), flo(ctx), fhi(ctx)
            res = _and(_compare(">=", x, lo), _compare("<=", x, hi))
            return _not(res) if neg else res
        return run

    def b_like(self, node):
        fx, fp, neg = self.bind(node[1]), self.bind(node[2]), node[3]

        def run(ctx):
            res = _like(fx(ctx), fp(ctx))
            return _not(res) if neg else res
        return run

    def b_func(self, node):
        _, written, args, star = node
        name = written.upper()
        if name in AGGREGATES:
            return self._aggregate(name, args, star)
        if name not in SCALARS:
            raise ExecutionError(f"no such function: {written}")
        lo, hi = SCALARS[name]
        if star or len(args) < lo or (hi is not None and len(args) > hi):
            raise ExecutionError(f"wrong number of arguments to {name}")
        fargs = [self.bind(a) for a in args]
        return lambda ctx: _scalar(name, [f(ctx) for f in fargs])

    def _aggregate(self, name, args, star):
        if self.group is None:
            raise ExecutionError(f"misuse of aggregate function {name}")
        if star:
            if name != "COUNT":
                raise ExecutionError(f"wrong number of arguments to {name}")
            return lambda rows: len(rows)
        if len(args) != 1:
            raise ExecutionError(f"wrong number of arguments to {name}")
        f = self._row_binder.bind(args[0])
        return lambda rows: _aggregate(name, [f(r) for r in rows], len(rows))

