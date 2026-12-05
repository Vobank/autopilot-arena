"""Tables, columns and the storage-time checks (types, NOT NULL)."""
from .errors import ExecutionError
from .values import type_name

TYPES = ("INTEGER", "REAL", "TEXT")


class Column:
    __slots__ = ("name", "type", "pk", "not_null", "unique", "default")

    def __init__(self, name, type, pk=False, not_null=False, unique=False, default=None):
        self.name = name
        self.type = type
        self.pk = pk
        self.not_null = not_null or pk
        self.unique = unique or pk
        self.default = default

    def coerce(self, v):
        """Type check; returns the value to store (REAL columns store floats)."""
        if v is None:
            return None
        got = type_name(v)
        if self.type == "REAL" and got in ("INTEGER", "REAL"):
            return float(v)
        if got != self.type:
            raise ExecutionError(
                f"type mismatch for column {self.name}: expected {self.type}, got {got}")
        return v


class Table:
    def __init__(self, name, columns):
        self.name = name
        self.columns = columns
        self.rows = []  # list of lists; rows are never mutated, only replaced
        self.index = {c.name.lower(): i for i, c in enumerate(columns)}

    def check(self, i, v):
        """Full storage check of value ``v`` for column ``i``; returns the stored value."""
        col = self.columns[i]
        v = col.coerce(v)
        if v is None and col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {self.name}.{col.name}")
        return v

    def unique_violation(self, i, rows):
        """Raise if column ``i`` has duplicate non-NULL values among ``rows``."""
        seen = set()
        for row in rows:
            v = row[i]
            if v is not None:
                if v in seen:
                    raise ExecutionError(
                        f"UNIQUE constraint failed: {self.name}.{self.columns[i].name}")
                seen.add(v)
