"""minisql: a tiny in-memory SQL engine with optional file persistence."""

import sys

from .engine import Database
from .errors import ExecutionError, SQLError

if hasattr(sys, "set_int_max_str_digits"):  # INTEGER is arbitrary precision
    sys.set_int_max_str_digits(0)
if sys.getrecursionlimit() < 10000:  # long flat AND/OR/+ chains recurse once per term
    sys.setrecursionlimit(10000)


def connect(path=None):
    """Open a database; ``path`` (str or path-like) enables file persistence."""
    return Database(path)


__all__ = ["connect", "Database", "SQLError", "ExecutionError"]
