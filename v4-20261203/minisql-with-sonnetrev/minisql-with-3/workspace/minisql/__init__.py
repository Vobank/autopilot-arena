"""minisql: a tiny in-memory SQL engine with optional file persistence."""
from .database import Database
from .errors import ExecutionError, SQLError


def connect(path=None):
    """Open a database; with ``path`` it is loaded from and saved to that file."""
    return Database(path)


__all__ = ["connect", "Database", "SQLError", "ExecutionError"]
