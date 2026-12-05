"""AST node definitions."""

from dataclasses import dataclass
from typing import Any, List, Optional


# ---- expressions ----
@dataclass
class Lit:
    value: Any
    is_int: bool = False


@dataclass
class Col:
    qual: Optional[str]
    name: str

    @property
    def written(self):
        return f"{self.qual}.{self.name}" if self.qual else self.name


@dataclass
class ResolvedCol:
    """A column already bound to a flat row index (used for ``*`` expansion)."""
    index: int


@dataclass
class Unary:
    op: str
    operand: Any


@dataclass
class Binary:
    op: str
    left: Any
    right: Any


@dataclass
class Not:
    operand: Any


@dataclass
class IsNull:
    operand: Any
    negated: bool


@dataclass
class InList:
    operand: Any
    items: List[Any]
    negated: bool


@dataclass
class Between:
    operand: Any
    low: Any
    high: Any
    negated: bool


@dataclass
class Like:
    operand: Any
    pattern: Any
    negated: bool


@dataclass
class Func:
    name: str
    args: List[Any]
    star: bool = False


# ---- statements ----
@dataclass
class ColumnDef:
    name: str
    type: str
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: Any = None


@dataclass
class CreateTable:
    name: str
    if_not_exists: bool
    columns: List[ColumnDef]


@dataclass
class DropTable:
    name: str
    if_exists: bool


@dataclass
class Insert:
    table: str
    columns: Optional[List[str]]
    rows: List[List[Any]]


@dataclass
class Update:
    table: str
    sets: List[Any]
    where: Any


@dataclass
class Delete:
    table: str
    where: Any


@dataclass
class TableRef:
    name: str
    alias: Optional[str]


@dataclass
class Join:
    left: bool
    ref: TableRef
    on: Any


@dataclass
class SelectItem:
    star: bool = False
    qual: Optional[str] = None
    expr: Any = None
    alias: Optional[str] = None
    text: str = ""


@dataclass
class Select:
    distinct: bool
    items: List[SelectItem]
    source: Optional[TableRef]
    joins: List[Join]
    where: Any
    group_by: List[Any]
    having: Any
    order_by: List[Any]  # (expr, desc)
    limit: Optional[int]
    offset: Optional[int]


@dataclass
class Txn:
    kind: str  # BEGIN | COMMIT | ROLLBACK
