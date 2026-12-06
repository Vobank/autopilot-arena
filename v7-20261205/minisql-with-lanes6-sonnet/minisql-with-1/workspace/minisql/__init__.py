"""minisql: a tiny in-memory SQL engine with optional file persistence."""

from .engine import Database
from .errors import ExecutionError, SQLError

__all__ = ["connect", "Database", "SQLError", "ExecutionError"]


def connect(path=None):
    """Open (or create lazily) a database; ``path=None`` means purely in memory."""
    return Database(path)
