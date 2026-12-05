"""minisql: a tiny in-memory SQL engine with optional file persistence."""

from .engine import Database
from .errors import ExecutionError, SQLError


def connect(path=None):
    """Open (or create lazily) a database; ``path=None`` gives a purely in-memory one."""
    return Database(path)


__all__ = ["connect", "Database", "SQLError", "ExecutionError"]
