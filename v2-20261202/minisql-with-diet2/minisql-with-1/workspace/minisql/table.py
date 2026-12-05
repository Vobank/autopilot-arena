"""Table and column definitions plus value storage rules."""

from dataclasses import dataclass
from typing import Any, List

from .errors import ExecutionError
from .expr import type_name


@dataclass(frozen=True)
class Column:
    name: str  # declared spelling
    type: str  # INTEGER | REAL | TEXT
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: Any = None


class Table:
    def __init__(self, name, columns: List[Column]):
        self.name = name
        self.columns = columns
        self.index = {c.name.lower(): i for i, c in enumerate(columns)}
        self.rows = []

    def check_value(self, col, value):
        """Type-check (and coerce) a value for storing into ``col``; enforce NOT NULL."""
        if value is not None:
            got = type_name(value)
            if col.type == "REAL" and got in ("INTEGER", "REAL"):
                value = float(value)
            elif got != col.type:
                raise ExecutionError(
                    f"type mismatch for column {col.name}: expected {col.type}, got {got}")
        elif col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {self.name}.{col.name}")
        return value

    def unique_error(self, col):
        return ExecutionError(f"UNIQUE constraint failed: {self.name}.{col.name}")
