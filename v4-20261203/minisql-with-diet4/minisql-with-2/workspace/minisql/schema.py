"""Tables, columns and value storage rules."""

from dataclasses import dataclass

from .errors import ExecutionError


def type_name(v):
    """SQL type name of a Python value (None for NULL)."""
    if v is None:
        return None
    if isinstance(v, str):
        return "TEXT"
    return "REAL" if isinstance(v, float) else "INTEGER"


@dataclass
class Column:
    name: str
    type: str
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: object = None


class Table:
    """A table; ``rows`` is only ever replaced, never mutated (cheap snapshots)."""

    def __init__(self, name, columns, rows=None):
        self.name = name
        self.columns = columns
        self.rows = rows if rows is not None else []
        self.index = {c.name.lower(): i for i, c in enumerate(columns)}


def store_value(table, col, v):
    """Type and NOT NULL check for storing ``v`` in ``col``; returns the stored value."""
    if v is None:
        if col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
        return None
    got = type_name(v)
    if got == col.type or (col.type == "REAL" and got == "INTEGER"):
        return float(v) if col.type == "REAL" else v
    raise ExecutionError(f"type mismatch for column {col.name}: expected {col.type}, got {got}")


def check_unique(table, rows):
    """Raise if any UNIQUE column holds duplicate non-NULL values in ``rows``."""
    for i, col in enumerate(table.columns):
        if col.unique:
            seen = set()
            for row in rows:
                v = row[i]
                if v is not None:
                    if v in seen:
                        raise ExecutionError(f"UNIQUE constraint failed: {table.name}.{col.name}")
                    seen.add(v)
