"""Schema objects. Tables are treated as immutable: statements build new ones."""
from .errors import ExecutionError


class Column:
    __slots__ = ("name", "type", "primary_key", "not_null", "unique", "default")

    def __init__(self, name, type, primary_key=False, not_null=False, unique=False, default=None):
        self.name, self.type = name, type
        self.primary_key = primary_key
        self.not_null = not_null or primary_key
        self.unique = unique or primary_key
        self.default = default


class Table:
    __slots__ = ("name", "columns", "rows")

    def __init__(self, name, columns, rows):
        self.name, self.columns, self.rows = name, tuple(columns), rows


def type_name(v):
    if isinstance(v, str):
        return "TEXT"
    if isinstance(v, float):
        return "REAL"
    return "INTEGER"


def coerce(col, v):
    """Type check for storing ``v`` in ``col``; returns the stored value."""
    if v is None:
        return None
    if col.type == "INTEGER":
        ok = isinstance(v, int)
    elif col.type == "REAL":
        ok = not isinstance(v, str)
        if ok:
            return float(v)
    else:
        ok = isinstance(v, str)
    if not ok:
        raise ExecutionError(
            f"type mismatch for column {col.name}: expected {col.type}, got {type_name(v)}")
    return v
