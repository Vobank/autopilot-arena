"""minisql: a tiny in-memory SQL engine with optional file persistence."""
from .database import Database
from .errors import ExecutionError, SQLError

__all__ = ["connect", "Database", "SQLError", "ExecutionError"]


def connect(path=None):
    """Open a database; ``path`` (str or path-like) enables file persistence."""
    return Database(path)
