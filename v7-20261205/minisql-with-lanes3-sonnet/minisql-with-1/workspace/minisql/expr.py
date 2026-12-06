"""Name resolution (raw AST -> bound AST) and expression evaluation.

Bound nodes: ('lit', v) ('col', index) ('un', op, e) ('bin', op, l, r) ('not', e)
('isnull', e, neg) ('in', e, items, neg) ('between', e, lo, hi, neg) ('like', e, pat, neg)
('fn', NAME, args) ('agg', NAME, arg_or_None).
"""
import math

from .errors import ExecutionError
from .model import type_name

AGGS = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
_ARITY = {"UPPER": 1, "LOWER": 1, "LENGTH": 1, "ABS": 1, "TYPEOF": 1}
_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def err(msg):
    return ExecutionError(msg)


def has_agg(node):
    """True if the raw expression contains an aggregate call."""
    if isinstance(node, list):
        return any(has_agg(x) for x in node)
    if not isinstance(node, tuple) or not node:
        return False
    if node[0] == "func" and node[1].upper() in AGGS:
        return True
    return any(has_agg(x) for x in node[1:] if isinstance(x, (tuple, list)))


class Scope:
    """Ordered tables of a FROM clause: (qualifier, table, offset)."""

    def __init__(self):
        self.entries = []
        self.width = 0

    def add(self, qualifier, table):
        if any(q == qualifier.lower() for q, _, _ in self.entries):
            raise err(f"ambiguous table name: {qualifier}")
        self.entries.append((qualifier.lower(), table, self.width))
        self.width += len(table.columns)

    def lookup(self, qualifier, name):
        written = name if qualifier is None else f"{qualifier}.{name}"
        key = name.lower()
        found = []
        for q, t, off in self.entries:
            if qualifier is not None and q != qualifier.lower():
                continue
            found += [off + i for i, c in enumerate(t.columns) if c.key == key]
        if not found:
            raise err(f"no such column: {written}")
        if len(found) > 1:
            raise err(f"ambiguous column name: {written}")
        return found[0]


class Resolver:
    """Binds names. ``allow_agg``: aggregates permitted; ``group_cols``: if not None, bare
    column references outside aggregates must be in this set of indexes."""

    def __init__(self, scope, allow_agg=False, group_cols=None):
        self.scope, self.allow_agg, self.group_cols = scope, allow_agg, group_cols

    def bind(self, n, in_agg=False):
        k = n[0]
        b = self.bind
        if k == "lit":
            return n
        if k == "col":
            idx = self.scope.lookup(n[1], n[2])
            if self.group_cols is not None and not in_agg and idx not in self.group_cols:
                raise err(f"column must appear in GROUP BY or an aggregate: {n[2]}")
            return ("col", idx)
        if k == "paren":
            return b(n[1], in_agg)
        if k == "un":
            return ("un", n[1], b(n[2], in_agg))
        if k == "bin":
            return ("bin", n[1], b(n[2], in_agg), b(n[3], in_agg))
        if k == "not":
            return ("not", b(n[1], in_agg))
        if k == "isnull":
            return ("isnull", b(n[1], in_agg), n[2])
        if k == "in":
            return ("in", b(n[1], in_agg), [b(x, in_agg) for x in n[2]], n[3])
        if k == "between":
            return ("between", b(n[1], in_agg), b(n[2], in_agg), b(n[3], in_agg), n[4])
        if k == "like":
            return ("like", b(n[1], in_agg), b(n[2], in_agg), n[3])
        if k == "func":
            return self.bind_func(n, in_agg)
        raise AssertionError(k)

    def bind_func(self, n, in_agg):
        _, written, args, star = n
        name = written.upper()
        if name in AGGS:
            if not self.allow_agg or in_agg:
                raise err(f"misuse of aggregate function {name}")
            if star:
                if name != "COUNT":
                    raise err(f"wrong number of arguments to {name}")
                return ("agg", name, None)
            if len(args) != 1:
                raise err(f"wrong number of arguments to {name}")
            return ("agg", name, self.bind(args[0], True))
        if name != "COALESCE" and name not in _ARITY:
            raise err(f"no such function: {written}")
        if star or (len(args) < 2 if name == "COALESCE" else len(args) != _ARITY[name]):
            raise err(f"wrong number of arguments to {name}")
        return ("fn", name, [self.bind(a, in_agg) for a in args])


# ---------------- evaluation ----------------

def is_num(v):
    return isinstance(v, (int, float))


def truth(v):
    """None for NULL, else bool; text is an error."""
    if v is None:
        return None
    if isinstance(v, str):
        raise err("text used as a boolean")
    return v != 0


def compare(a, b):
    """-1/0/1, or None if either side is NULL."""
    if a is None or b is None:
        return None
    if is_num(a) and is_num(b) or isinstance(a, str) and isinstance(b, str):
        return (a > b) - (a < b)
    raise err("cannot compare number with text")


def _num2(a, b):
    if a is None or b is None:
        return None
    if not (is_num(a) and is_num(b)):
        raise err("arithmetic needs numbers")
    return True


def _arith(op, a, b):
    if _num2(a, b) is None:
        return None
    both_int = isinstance(a, int) and isinstance(b, int)
    if op in "/%" and b == 0:
        return None
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/":
        if both_int:
            q = abs(a) // abs(b)
            return q if (a < 0) == (b < 0) else -q
        return a / b
    if both_int:
        r = abs(a) % abs(b)
        return -r if a < 0 else r
    return math.fmod(a, b)


def _and(a, b):
    x, y = truth(a), truth(b)
    if x is False or y is False:
        return 0
    return None if x is None or y is None else 1


def _or(a, b):
    x, y = truth(a), truth(b)
    if x is True or y is True:
        return 1
    return None if x is None or y is None else 0


def _not(v):
    t = truth(v)
    return None if t is None else int(not t)


_CMP_OK = {"=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0,
           "<=": lambda c: c <= 0, ">": lambda c: c > 0, ">=": lambda c: c >= 0}


def like_match(s, p):
    """Linear-backtracking wildcard match (% any run, _ any one char)."""
    i = j = 0
    star = mark = -1
    while i < len(s):
        if j < len(p) and p[j] != "%" and (p[j] == "_" or p[j] == s[i]):
            i += 1
            j += 1
        elif j < len(p) and p[j] == "%":
            star, mark = j, i
            j += 1
        elif star >= 0:
            mark += 1
            i, j = mark, star + 1
        else:
            return False
    while j < len(p) and p[j] == "%":
        j += 1
    return j == len(p)


def _like(v, p):
    if (v is not None and not isinstance(v, str)) or (p is not None and not isinstance(p, str)):
        raise err("LIKE needs text")
    if v is None or p is None:
        return None
    return int(like_match(v, p))


def _fn(name, args):
    if name == "COALESCE":
        return next((a for a in args if a is not None), None)
    v = args[0]
    if name == "TYPEOF":
        return "null" if v is None else type_name(v).lower()
    if v is None:
        return None
    if name == "ABS":
        if not is_num(v):
            raise err("ABS needs a number")
        return abs(v)
    if not isinstance(v, str):
        raise err(f"{name} needs text")
    if name == "UPPER":
        return v.translate(_UPPER)
    if name == "LOWER":
        return v.translate(_LOWER)
    return len(v)


def _agg(name, arg, rows):
    if arg is None:
        return len(rows)
    vals = [v for v in (ev(arg, r, None) for r in rows) if v is not None]
    if name == "COUNT":
        return len(vals)
    if not vals:
        return None
    if name in ("MIN", "MAX"):
        best = vals[0]
        for v in vals[1:]:
            c = compare(v, best)
            if (c < 0) if name == "MIN" else (c > 0):
                best = v
        return best
    if not all(is_num(v) for v in vals):
        raise err(f"{name} needs numbers")
    total = vals[0]
    for v in vals[1:]:
        total += v
    if name == "SUM":
        return total if all(isinstance(v, int) for v in vals) else float(total)
    return float(total) / len(vals)


def ev(n, row, grp):
    """Evaluate bound node ``n`` against ``row`` (and group rows ``grp`` for aggregates)."""
    k = n[0]
    if k == "lit":
        return n[1]
    if k == "col":
        return row[n[1]]
    if k == "bin":
        op = n[1]
        a, b = ev(n[2], row, grp), ev(n[3], row, grp)
        if op == "AND":
            return _and(a, b)
        if op == "OR":
            return _or(a, b)
        if op in _CMP_OK:
            c = compare(a, b)
            return None if c is None else int(_CMP_OK[op](c))
        if op == "||":
            if (a is not None and not isinstance(a, str)) or \
                    (b is not None and not isinstance(b, str)):
                raise err("|| needs text")
            return None if a is None or b is None else a + b
        return _arith(op, a, b)
    if k == "un":
        v = ev(n[2], row, grp)
        if v is None:
            return None
        if not is_num(v):
            raise err("unary operator needs a number")
        return -v if n[1] == "-" else v
    if k == "not":
        return _not(ev(n[1], row, grp))
    if k == "isnull":
        return int((ev(n[1], row, grp) is None) != n[2])
    if k == "in":
        x = ev(n[1], row, grp)
        items = [ev(i, row, grp) for i in n[2]]
        res = None
        if x is not None:
            cs = [compare(x, i) for i in items]
            res = 1 if 0 in cs else (None if None in cs else 0)
        return _not(res) if n[3] else res
    if k == "between":
        x, lo, hi = (ev(m, row, grp) for m in n[1:4])
        c1, c2 = compare(x, lo), compare(x, hi)
        res = _and(None if c1 is None else int(c1 >= 0), None if c2 is None else int(c2 <= 0))
        return _not(res) if n[4] else res
    if k == "like":
        res = _like(ev(n[1], row, grp), ev(n[2], row, grp))
        return _not(res) if n[3] else res
    if k == "fn":
        return _fn(n[1], [ev(a, row, grp) for a in n[2]])
    if k == "agg":
        return _agg(n[1], n[2], grp)
    raise AssertionError(k)
