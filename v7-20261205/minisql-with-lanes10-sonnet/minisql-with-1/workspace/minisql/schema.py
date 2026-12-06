"""Immutable table/column definitions and value checking."""
from .errors import ExecutionError
from .expr import type_name


class Column:
    __slots__ = ("name", "lname", "type", "primary_key", "not_null", "unique", "default")

    def __init__(self, name, type, primary_key=False, not_null=False, unique=False,
                 default=None):
        self.name = name
        self.lname = name.lower()
        self.type = type
        self.primary_key = primary_key
        self.not_null = not_null or primary_key
        self.unique = unique or primary_key
        self.default = default


class Table:
    """A table; ``rows`` is a list of tuples and is never mutated after creation."""

    def __init__(self, name, columns, rows=()):
        self.name = name
        self.columns = columns
        self.rows = list(rows)
        self.index = {c.lname: i for i, c in enumerate(columns)}

    def with_rows(self, rows):
        return Table(self.name, self.columns, rows)


def coerce(col, v):
    """Type check for storing ``v`` into ``col``; returns the stored value."""
    if v is None:
        return None
    t = type_name(v)
    if t == col.type or (col.type == "REAL" and t == "INTEGER"):
        return float(v) if col.type == "REAL" else v
    raise ExecutionError(
        f"type mismatch for column {col.name}: expected {col.type}, got {t}")


def check_row(table, row):
    """Type and NOT NULL checks for a whole row; returns the stored row (tuple)."""
    out = []
    for col, v in zip(table.columns, row):
        v = coerce(col, v)
        if v is None and col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
        out.append(v)
    return tuple(out)
