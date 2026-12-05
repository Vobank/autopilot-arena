"""minisql: a tiny in-memory SQL engine with optional file persistence."""
from .database import Database
from .errors import ExecutionError, SQLError

__all__ = ["connect", "Database", "SQLError", "ExecutionError"]


def connect(path=None):
    return Database(path)
