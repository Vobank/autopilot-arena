"""Tables, columns and the storage-time checks (type, NOT NULL, UNIQUE)."""
from collections import namedtuple

from .errors import ExecutionError

Column = namedtuple("Column", "name type primary_key not_null unique default")


class Table:
    """A table; ``rows`` is a list of tuples that is replaced, never mutated in place."""

    def __init__(self, name, columns, rows=None):
        self.name = name
        self.columns = columns
        self.rows = rows if rows is not None else []
        self.index = {c.name.lower(): i for i, c in enumerate(columns)}


def type_name(v):
    if isinstance(v, int):
        return "INTEGER"
    if isinstance(v, float):
        return "REAL"
    return "TEXT"


def coerce(table, col, value):
    """Check ``value`` against the column's type and NOT NULL; return the stored value."""
    if value is None:
        if col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
        return None
    got = type_name(value)
    if col.type == "REAL" and got in ("INTEGER", "REAL"):
        try:
            return float(value)
        except OverflowError:
            raise ExecutionError("integer too large for REAL") from None
    if got != col.type:
        raise ExecutionError(f"type mismatch for column {col.name}: expected {col.type}, got {got}")
    return value


def unique_indexes(table):
    return [i for i, c in enumerate(table.columns) if c.unique]


def check_unique_all(table, rows):
    """Raise if any UNIQUE column holds a duplicate non-NULL value (first column in table order)."""
    for i in unique_indexes(table):
        seen = set()
        for row in rows:
            v = row[i]
            if v is None:
                continue
            if v in seen:
                raise ExecutionError(f"UNIQUE constraint failed: {table.name}.{table.columns[i].name}")
            seen.add(v)
