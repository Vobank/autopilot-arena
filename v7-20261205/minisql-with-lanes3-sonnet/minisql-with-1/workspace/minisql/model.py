"""Schema objects and value storage rules."""
from .errors import ExecutionError


class Column:
    __slots__ = ("name", "type", "pk", "not_null", "unique", "default", "key")

    def __init__(self, name, type_, pk=False, not_null=False, unique=False, default=None):
        self.name, self.type = name, type_
        self.pk = pk
        self.not_null = not_null or pk
        self.unique = unique or pk
        self.default = default
        self.key = name.lower()


class Table:
    def __init__(self, name, columns, rows=None):
        self.name = name
        self.columns = columns
        self.rows = rows if rows is not None else []

    def copy(self):
        return Table(self.name, self.columns, list(self.rows))

    def index(self, name):
        key = name.lower()
        for i, c in enumerate(self.columns):
            if c.key == key:
                return i
        return None


def type_name(v):
    if isinstance(v, int):
        return "INTEGER"
    if isinstance(v, float):
        return "REAL"
    return "TEXT"


def coerce(table_name, col, v):
    """Check ``v`` against ``col`` and return the value to store."""
    if v is None:
        if col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table_name}.{col.name}")
        return None
    got = type_name(v)
    if got != col.type and not (col.type == "REAL" and got == "INTEGER"):
        raise ExecutionError(
            f"type mismatch for column {col.name}: expected {col.type}, got {got}")
    return float(v) if col.type == "REAL" else v
