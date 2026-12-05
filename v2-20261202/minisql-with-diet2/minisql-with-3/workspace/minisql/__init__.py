"""minisql: a tiny in-memory SQL engine with optional file persistence."""

from .engine import Database
from .errors import ExecutionError, SQLError

__all__ = ["connect", "Database", "SQLError", "ExecutionError"]


def connect(path=None):
    """Open a database; with a path, load it if present and persist changes."""
    return Database(path)
