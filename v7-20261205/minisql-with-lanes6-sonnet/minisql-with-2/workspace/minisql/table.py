"""Schema and row storage."""
from .errors import ExecutionError


def type_name(v):
    """SQL type name of a Python value."""
    return {int: "INTEGER", float: "REAL", str: "TEXT"}[type(v)]


class Column:
    def __init__(self, name, type_, primary_key=False, not_null=False, unique=False, default=None):
        self.name = name
        self.lname = name.lower()
        self.type = type_
        self.primary_key = primary_key
        self.not_null = not_null or primary_key
        self.unique = unique or primary_key
        self.default = default


class Table:
    """A table; row lists are never mutated in place (only replaced), so copies are cheap."""

    def __init__(self, name, columns):
        self.name = name
        self.columns = columns
        self.colmap = {c.lname: i for i, c in enumerate(columns)}
        self.unique_cols = [i for i, c in enumerate(columns) if c.unique]
        self.rows = []
        self._index = None  # {col index: set of non-null values}, built lazily

    def copy(self):
        t = Table(self.name, self.columns)
        t.rows = list(self.rows)
        return t

    def invalidate(self):
        self._index = None

    def index(self):
        if self._index is None:
            self._index = {i: {r[i] for r in self.rows if r[i] is not None}
                           for i in self.unique_cols}
        return self._index

    def coerce(self, i, v):
        """Type- and NOT NULL-check ``v`` for column ``i``; return the value to store."""
        c = self.columns[i]
        if v is not None:
            t = type_name(v)
            if t == c.type:
                pass
            elif c.type == "REAL" and t == "INTEGER":
                try:
                    v = float(v)
                except OverflowError:
                    raise ExecutionError(f"integer too large for column {c.name}") from None
            else:
                raise ExecutionError(
                    f"type mismatch for column {c.name}: expected {c.type}, got {t}")
        if v is None and c.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {self.name}.{c.name}")
        return v

    def unique_violation(self, i):
        return ExecutionError(f"UNIQUE constraint failed: {self.name}.{self.columns[i].name}")

    def check_unique_all(self, cols):
        """Check the final rows for duplicates in the given columns (in table order)."""
        for i in sorted(cols):
            seen = set()
            for r in self.rows:
                v = r[i]
                if v is not None:
                    if v in seen:
                        raise self.unique_violation(i)
                    seen.add(v)
