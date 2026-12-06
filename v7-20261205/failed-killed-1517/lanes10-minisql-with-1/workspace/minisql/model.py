"""Tables, columns and value checks."""
from .errors import ExecutionError

TYPE_OF = {int: "INTEGER", float: "REAL", str: "TEXT"}


class Column:
    def __init__(self, name, type_, pk=False, not_null=False, unique=False, default=None):
        self.name, self.type = name, type_
        self.pk = pk
        self.not_null = not_null or pk
        self.unique = unique or pk
        self.default = default


class Table:
    """rows is a list of tuples and is replaced, never mutated in place."""

    def __init__(self, name, cols, rows=None):
        self.name, self.cols, self.rows = name, cols, rows or []
        self.index = {c.name.lower(): i for i, c in enumerate(cols)}


def check_type(col, v):
    """Type-check (and coerce) v for col; NULL passes."""
    if v is None:
        return None
    got = TYPE_OF[type(v)]
    if col.type == "REAL" and got in ("INTEGER", "REAL"):
        return float(v)
    if got != col.type:
        raise ExecutionError(
            f"type mismatch for column {col.name}: expected {col.type}, got {got}")
    return v


def check_not_null(table, col, v):
    if v is None and col.not_null:
        raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
