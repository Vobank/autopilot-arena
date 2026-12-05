"""minisql: a tiny in-memory SQL engine with optional file persistence."""

import sys

from .database import Database
from .errors import ExecutionError, SQLError

# INTEGER literals have arbitrary precision; lift CPython's digit limit.
if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)

__all__ = ["connect", "Database", "SQLError", "ExecutionError"]


def connect(path=None):
    """Open a database, in memory (``path=None``) or backed by a file."""
    return Database(path)
