"""The Database class: statements, transactions and persistence."""
import os

from . import executor, storage
from .errors import ExecutionError
from .parser import parse_one, parse_script


class Database:
    """An in-memory SQL database, optionally persisted to a file.

    ``columns`` holds the column names of the last successful SELECT and
    ``in_transaction`` tells whether a transaction is open.
    """

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._tables = {}
        self._saved = None      # tables as of BEGIN
        self._path = None if path is None else os.fspath(path)
        if self._path is not None:
            self._tables = storage.load(self._path)

    def execute(self, sql):
        """Run exactly one statement; returns the rows of a SELECT, else []."""
        _check_text(sql)
        return self._run(_parse(parse_one, sql))

    def executescript(self, sql):
        """Parse all statements first, then run them; returns the last result."""
        _check_text(sql)
        result = []
        for stmt in _parse(parse_script, sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._tables, self._saved, self.in_transaction = self._saved, None, False

    def _run(self, stmt):
        kind = stmt[0]
        before = (self._tables, self._saved, self.in_transaction)
        result, columns = [], None
        try:
            if kind == "begin":
                if self.in_transaction:
                    raise ExecutionError("cannot start a transaction within a transaction")
                self._saved, self.in_transaction = self._tables, True
            elif kind in ("commit", "rollback"):
                if not self.in_transaction:
                    raise ExecutionError("no transaction is active")
                if kind == "rollback":
                    self._tables = self._saved
                self._saved, self.in_transaction = None, False
            else:
                try:
                    tables, res = executor.run(stmt, self._tables)
                except (OverflowError, ValueError, RecursionError) as e:
                    raise ExecutionError(str(e)) from e
                self._tables = tables
                if res is not None:
                    columns, result = res
            if kind not in ("select", "rollback") and not self.in_transaction and self._path is not None:
                storage.save(self._path, self._tables)
        except BaseException:
            self._tables, self._saved, self.in_transaction = before
            raise
        if columns is not None:
            self.columns = columns
        return result


def _parse(parser, sql):
    try:
        return parser(sql)
    except RecursionError:
        raise ExecutionError("expression nested too deeply") from None


def _check_text(sql):
    if not isinstance(sql, str):
        raise TypeError("sql must be a str")


def connect(path=None):
    """Open (or create lazily) a database; ``path`` may be a str or path-like."""
    return Database(path)
