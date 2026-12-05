"""Table and column definitions plus value coercion for storage."""

from collections import namedtuple

from .errors import ExecutionError
from .expr import sql_type

Column = namedtuple("Column", "name type primary_key not_null unique default")


class Table:
    """A table. Instances are treated as immutable; statements build new ones."""

    def __init__(self, name, columns, rows=()):
        self.name = name
        self.columns = list(columns)
        self.rows = list(rows)

    def with_rows(self, rows):
        return Table(self.name, self.columns, rows)


def check_type(col, v):
    """Return ``v`` coerced for storage in ``col`` or raise a type mismatch."""
    if v is None:
        return None
    t = type(v)
    if col.type == "INTEGER" and t is int:
        return v
    if col.type == "REAL" and (t is int or t is float):
        return float(v)
    if col.type == "TEXT" and t is str:
        return v
    raise ExecutionError(
        f"type mismatch for column {col.name}: expected {col.type}, got {sql_type(v)}")


def check_store(table, col, v):
    """Type check then NOT NULL check; returns the value to store."""
    v = check_type(col, v)
    if v is None and col.not_null:
        raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
    return v
