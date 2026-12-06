"""minisql: a tiny in-memory SQL engine with optional file persistence."""

from .database import Database, connect
from .errors import ExecutionError, SQLError

__all__ = ["connect", "Database", "SQLError", "ExecutionError"]
