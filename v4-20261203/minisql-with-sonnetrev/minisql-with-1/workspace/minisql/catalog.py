"""Tables, columns and value storage rules."""

from .errors import ExecutionError


def type_name(v):
    """SQL type name of a Python value."""
    if isinstance(v, int):
        return "INTEGER"
    if isinstance(v, float):
        return "REAL"
    return "TEXT"


class Column:
    __slots__ = ("name", "type", "primary_key", "not_null", "unique", "default")

    def __init__(self, name, type_, primary_key=False, not_null=False, unique=False, default=None):
        self.name = name
        self.type = type_
        self.primary_key = primary_key
        self.not_null = not_null or primary_key
        self.unique = unique or primary_key
        self.default = default


def coerce(col, value):
    """Type-check ``value`` for ``col`` (NULL passes) and return the value to store."""
    if value is None:
        return None
    t = col.type
    if t == "INTEGER":
        ok = isinstance(value, int)
    elif t == "REAL":
        if isinstance(value, (int, float)):
            return float(value)
        ok = False
    else:
        ok = isinstance(value, str)
    if not ok:
        raise ExecutionError(
            f"type mismatch for column {col.name}: expected {t}, got {type_name(value)}")
    return value


class Table:
    def __init__(self, name, columns, rows=None):
        self.name = name
        self.columns = columns
        self.rows = rows if rows is not None else []  # list of tuples
        self.pos = {c.name.lower(): i for i, c in enumerate(columns)}
        self._index = None  # {column position: set of non-NULL values} for UNIQUE columns

    def unique_positions(self):
        return [i for i, c in enumerate(self.columns) if c.unique]

    def invalidate(self):
        self._index = None

    def index(self):
        """Lazily built sets of the values of every UNIQUE column."""
        if self._index is None:
            self._index = {i: {r[i] for r in self.rows if r[i] is not None}
                           for i in self.unique_positions()}
        return self._index
