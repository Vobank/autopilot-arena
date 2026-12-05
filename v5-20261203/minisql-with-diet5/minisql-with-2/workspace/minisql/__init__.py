"""minisql: a tiny in-memory SQL engine with optional file persistence."""
from .engine import Database
from .errors import ExecutionError, SQLError


def connect(path=None):
    """Open a database; ``path`` (str or path-like) enables file persistence."""
    return Database(path)


__all__ = ["connect", "Database", "SQLError", "ExecutionError"]
