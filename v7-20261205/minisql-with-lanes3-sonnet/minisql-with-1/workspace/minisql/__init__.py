"""minisql: a tiny in-memory SQL engine with optional file persistence.

    >>> db = connect()
    >>> db.execute("CREATE TABLE t (a INTEGER)")
    []
"""
from .engine import Database
from .errors import ExecutionError, SQLError

__all__ = ["connect", "Database", "SQLError", "ExecutionError"]


def connect(path=None):
    """Open (or create lazily) a database; ``path`` may be a str or path-like."""
    return Database(path)
