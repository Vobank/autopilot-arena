"""Expression name resolution (AST -> slot-based AST) and evaluation."""
import math
import re

from .errors import ExecutionError

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")
_SCALAR_ARITY = {"UPPER": 1, "LOWER": 1, "LENGTH": 1, "ABS": 1, "TYPEOF": 1}


class Scope:
    """The tables visible to an expression; slots index into the concatenated row."""

    def __init__(self):
        self.entries = []  # (qualifier lower, qualifier, table, offset)
        self.width = 0

    def add(self, qual, table):
        if any(e[0] == qual.lower() for e in self.entries):
            raise ExecutionError(f"duplicate table name in FROM: {qual}")
        self.entries.append((qual.lower(), qual, table, self.width))
        self.width += len(table.columns)

    def lookup(self, qual, name):
        found = []
        for ql, _, table, off in self.entries:
            if qual is not None and ql != qual.lower():
                continue
            i = table.index.get(name.lower())
            if i is not None:
                found.append((off + i, table.columns[i].name))
        label = name if qual is None else f"{qual}.{name}"
        if not found:
            raise ExecutionError(f"no such column: {label}")
        if len(found) > 1:
            raise ExecutionError(f"ambiguous column name: {label}")
        return found[0]


def resolve(node, scope, allow_agg=False, in_agg=False):
    """Resolve names/functions; returns a new tree. Raises ExecutionError on any problem."""
    kind = node[0]
    if kind == "lit":
        return node
    if kind == "col":
        i, declared = scope.lookup(node[1], node[2])
        return ("slot", i, declared)
    if kind == "func":
        _, name, args, star = node
        up = name.upper()
        if up in AGGREGATES:
            if (star and (up != "COUNT" or args)) or (not star and len(args) != 1):
                raise ExecutionError(f"wrong number of arguments to {up}")
            if not allow_agg or in_agg:
                raise ExecutionError(f"misuse of aggregate function {up}")
            return ("agg", up, None if star else resolve(args[0], scope, allow_agg, True))
        if up in _SCALAR_ARITY or up == "COALESCE":
            n = len(args)
            if star or (n != _SCALAR_ARITY[up] if up in _SCALAR_ARITY else n < 1):
                raise ExecutionError(f"wrong number of arguments to {up}")
            return ("func", up, [resolve(a, scope, allow_agg, in_agg) for a in args])
        raise ExecutionError(f"no such function: {name}")
    out = [kind]
    for x in node[1:]:
        if isinstance(x, tuple) and x and isinstance(x[0], str):
            out.append(resolve(x, scope, allow_agg, in_agg))
        elif isinstance(x, list):
            out.append([resolve(y, scope, allow_agg, in_agg) for y in x])
        else:
            out.append(x)
    return tuple(out)


def children(node):
    for x in node[1:]:
        if isinstance(x, tuple) and x and isinstance(x[0], str):
            yield x
        elif isinstance(x, list):
            yield from (y for y in x if isinstance(y, tuple))


def contains_agg(node):
    return node[0] == "agg" or any(contains_agg(c) for c in children(node))


def check_grouped(node, group_slots):
    """Every slot outside an aggregate must be a GROUP BY column."""
    if node[0] == "agg":
        return
    if node[0] == "slot" and node[1] not in group_slots:
        raise ExecutionError(f"column {node[2]} must appear in GROUP BY or be used in an aggregate")
    for c in children(node):
        check_grouped(c, group_slots)


# -- evaluation ---------------------------------------------------------
def is_num(v):
    return type(v) in (int, float)


def truth(v):
    """WHERE-style condition: only a nonzero number is true."""
    if v is None:
        return False
    if not is_num(v):
        raise ExecutionError("condition must be a number")
    return v != 0


def _tri(v):
    if v is None:
        return None
    if not is_num(v):
        raise ExecutionError("boolean operand must be a number or NULL")
    return v != 0


def compare(a, b):
    """-1/0/1, or None if either side is NULL."""
    if a is None or b is None:
        return None
    if is_num(a) and is_num(b) or (type(a) is str and type(b) is str):
        return (a > b) - (a < b)
    raise ExecutionError("cannot compare a number with text")


_CMP_OK = {
    "=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
    "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0,
}


def arith(op, a, b):
    for v in (a, b):
        if v is not None and not is_num(v):
            raise ExecutionError("arithmetic needs numbers")
    if a is None or b is None:
        return None
    try:
        if type(a) is int and type(b) is int:
            if op == "+":
                return a + b
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            if b == 0:
                return None
            q, r = abs(a) // abs(b), abs(a) % abs(b)
            if op == "/":
                return -q if (a < 0) != (b < 0) else q
            return -r if a < 0 else r
        a, b = float(a), float(b)
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if b == 0:
            return None
        return a / b if op == "/" else math.fmod(a, b)
    except (OverflowError, ValueError):
        raise ExecutionError("arithmetic overflow") from None


_like_cache = {}


def like_match(s, pattern):
    orig = pattern
    rx = _like_cache.get(pattern)
    if rx is None:
        if len(_like_cache) > 500:
            _like_cache.clear()
        pattern = re.sub("%+", "%", pattern)
        rx = re.compile("".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pattern), re.DOTALL)
        _like_cache[orig] = rx
    return rx.fullmatch(s) is not None


def _ascii_case(s, upper):
    table = {c: c + (-32 if upper else 32) for c in range(97 if upper else 65, 123 if upper else 91)}
    return s.translate(table)


def _scalar(name, vals):
    if name == "TYPEOF":
        v = vals[0]
        return "null" if v is None else {int: "integer", float: "real", str: "text"}[type(v)]
    if name == "COALESCE":
        return next((v for v in vals if v is not None), None)
    v = vals[0]
    if v is None:
        return None
    if name == "ABS":
        if not is_num(v):
            raise ExecutionError("ABS needs a number")
        return abs(v)
    if type(v) is not str:
        raise ExecutionError(f"{name} needs text")
    if name == "LENGTH":
        return len(v)
    return _ascii_case(v, name == "UPPER")


def _aggregate(name, arg, rows):
    if arg is None:
        return len(rows)
    vals = [v for v in (ev(arg, r, None) for r in rows) if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("MIN", "MAX"):
        if not (all(is_num(v) for v in vals) or all(type(v) is str for v in vals)):
            raise ExecutionError(f"{name} needs all numbers or all text")
        return min(vals) if name == "MIN" else max(vals)
    if not all(is_num(v) for v in vals):
        raise ExecutionError(f"{name} needs numbers")
    try:
        if all(type(v) is int for v in vals):
            total = sum(vals)
            return total if name == "SUM" else total / len(vals)
        total = float(vals[0])
        for v in vals[1:]:
            total += float(v)
        return total if name == "SUM" else total / len(vals)
    except OverflowError:
        raise ExecutionError("numeric overflow") from None


def ev(node, row, grp):
    """Evaluate a resolved node on ``row``; ``grp`` is the group's rows for aggregates."""
    k = node[0]
    if k == "lit":
        return node[1]
    if k == "slot":
        return row[node[1]]
    if k == "agg":
        return _aggregate(node[1], node[2], grp)
    if k == "cmp":
        c = compare(ev(node[2], row, grp), ev(node[3], row, grp))
        return None if c is None else int(_CMP_OK[node[1]](c))
    if k == "arith":
        return arith(node[1], ev(node[2], row, grp), ev(node[3], row, grp))
    if k in ("neg", "pos"):
        v = ev(node[1], row, grp)
        if v is not None and not is_num(v):
            raise ExecutionError("arithmetic needs numbers")
        return -v if k == "neg" and v is not None else v
    if k in ("and", "or"):
        a, b = _tri(ev(node[1], row, grp)), _tri(ev(node[2], row, grp))
        decisive = k == "or"
        if a is decisive or b is decisive:
            return int(decisive)
        return None if a is None or b is None else int(not decisive)
    if k == "not":
        a = _tri(ev(node[1], row, grp))
        return None if a is None else int(not a)
    if k == "isnull":
        return int((ev(node[1], row, grp) is None) != node[2])
    if k == "concat":
        a, b = ev(node[1], row, grp), ev(node[2], row, grp)
        for v in (a, b):
            if v is not None and type(v) is not str:
                raise ExecutionError("|| needs text")
        return None if a is None or b is None else a + b
    if k == "in":
        x = ev(node[1], row, grp)
        found, saw_null = False, False
        for item in node[2]:
            c = compare(x, ev(item, row, grp))
            if c is None:
                saw_null = True
            elif c == 0:
                found = True
        res = None if x is None else 1 if found else None if saw_null else 0
        return res if res is None or not node[3] else 1 - res
    if k == "between":
        x, lo, hi = (ev(n, row, grp) for n in node[1:4])
        c1, c2 = compare(x, lo), compare(x, hi)
        a = None if c1 is None else c1 >= 0
        b = None if c2 is None else c2 <= 0
        res = 0 if a is False or b is False else None if a is None or b is None else 1
        return res if res is None or not node[4] else 1 - res
    if k == "like":
        s, p = ev(node[1], row, grp), ev(node[2], row, grp)
        for v in (s, p):
            if v is not None and type(v) is not str:
                raise ExecutionError("LIKE needs text")
        if s is None or p is None:
            return None
        res = int(like_match(s, p))
        return 1 - res if node[3] else res
    if k == "func":
        return _scalar(node[1], [ev(a, row, grp) for a in node[2]])
    raise AssertionError(k)
