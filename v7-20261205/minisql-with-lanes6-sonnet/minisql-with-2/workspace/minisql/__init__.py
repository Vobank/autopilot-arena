"""minisql: a tiny in-memory SQL engine with optional file persistence.

    >>> db = connect()
    >>> db.execute("CREATE TABLE t (a INTEGER)")
    []
    >>> db.execute("INSERT INTO t VALUES (1), (2)")
    []
    >>> db.execute("SELECT SUM(a) FROM t")
    [(3,)]
"""
import os

from . import executor, storage
from .errors import ExecutionError, SQLError
from .parser import parse_one, parse_script

__all__ = ["connect", "Database", "SQLError", "ExecutionError"]


class Database:
    """A database connection. ``columns`` holds the column names of the last SELECT."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = os.fspath(path) if path is not None else None
        self._snapshot = None
        self.tables = {}
        if self._path is not None and os.path.exists(self._path):
            self.tables = storage.load(self._path)

    def execute(self, sql):
        """Run exactly one statement; return its rows (SELECT) or ``[]``."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        return self._run(parse_one(sql))

    def executescript(self, sql):
        """Parse all statements, run them in order, return the last result."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        result = []
        for st in parse_script(sql):
            result = self._run(st)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._rollback()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- internals ---------------------------------------------------------
    def _copy_tables(self):
        return {k: t.copy() for k, t in self.tables.items()}

    def _rollback(self):
        self.tables, self._snapshot, self.in_transaction = self._snapshot, None, False

    def _run(self, st):
        try:
            return self._dispatch(st)
        except RecursionError:
            raise ExecutionError("expression nested too deeply") from None
        except OverflowError as e:
            raise ExecutionError(f"numeric overflow: {e}") from None

    def _dispatch(self, st):
        kind = st.kind
        if kind == "select":
            rows, names = executor.select(self.tables, st)
            self.columns = names
            return rows
        if kind == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._snapshot, self.in_transaction = self._copy_tables(), True
            return []
        if kind in ("commit", "rollback"):
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            if kind == "rollback":
                self._rollback()
            else:
                self._write()
                self._snapshot, self.in_transaction = None, False
            return []
        autosave = self._path is not None and not self.in_transaction
        backup = self._copy_tables() if autosave else None
        getattr(executor, kind)(self.tables, st)
        if autosave:
            try:
                self._write()
            except ExecutionError:
                self.tables = backup
                raise
        return []

    def _write(self):
        if self._path is not None:
            storage.save(self._path, self.tables)


def connect(path=None):
    """Open (or create lazily) a database; ``path`` is a str or path-like, or None."""
    return Database(path)
