"""Table/column metadata and value storage rules."""
from .errors import ExecutionError
from .expr import type_name


class Column:
    def __init__(self, name, type_, pk=False, not_null=False, unique=False, default=None):
        self.name = name
        self.type = type_
        self.pk = pk
        self.not_null = not_null or pk
        self.unique = unique or pk
        self.default = default


class Table:
    """A table. ``rows`` is replaced, never mutated in place (cheap snapshots)."""

    def __init__(self, name, columns):
        self.name = name
        self.columns = columns
        self.rows = []

    def column_index(self, name):
        low = name.lower()
        for i, c in enumerate(self.columns):
            if c.name.lower() == low:
                return i
        raise ExecutionError("no such column: %s" % name)


def check_type(col, v):
    """Type check (and coercion) of a value stored into ``col``; NULL passes."""
    if v is None:
        return None
    if v != v:
        raise ExecutionError("NaN cannot be stored")
    got = type_name(v)
    if col.type == "REAL" and got in ("INTEGER", "REAL"):
        return float(v)
    if got != col.type:
        raise ExecutionError("type mismatch for column %s: expected %s, got %s"
                             % (col.name, col.type, got))
    return v


def store_value(table, col, v):
    v = check_type(col, v)
    if v is None and col.not_null:
        raise ExecutionError("NOT NULL constraint failed: %s.%s" % (table.name, col.name))
    return v
