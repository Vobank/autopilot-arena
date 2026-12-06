"""The public Database class."""

import os

from . import executor, parser as P
from .errors import ExecutionError
from .storage import load, save, snapshot


class Database:
    """An in-memory SQL database, optionally persisted to a file.

    ``execute`` runs one statement, ``executescript`` several. After a SELECT
    ``columns`` holds the output column names.
    """

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = os.fspath(path) if path is not None else None
        if self._path is not None and not isinstance(self._path, str):
            raise TypeError("path must be a str or a path-like object returning str")
        self._tables = load(self._path) if self._path is not None else {}
        self._txn_snapshot = None

    def execute(self, sql):
        """Run exactly one statement; returns its rows (SELECT) or []."""
        self._check(sql)
        return self._run(P.parse_one(sql))

    def executescript(self, sql):
        """Parse all statements, then run them; returns the last result."""
        self._check(sql)
        result = []
        for stmt in P.parse_script(sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._tables = self._txn_snapshot
            self._txn_snapshot = None
            self.in_transaction = False

    @staticmethod
    def _check(sql):
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")

    def _run(self, st):
        try:
            return self._dispatch(st)
        except RecursionError:
            raise ExecutionError("expression too deeply nested") from None

    def _dispatch(self, st):
        if isinstance(st, P.Select):
            names, rows = executor.select(self._tables, st)
            self.columns = names
            return [tuple(r) for r in rows]
        if isinstance(st, P.Txn):
            self._transaction(st.action)
            return []
        before = snapshot(self._tables)
        try:
            executor.HANDLERS[type(st)](self._tables, st)
            self._persist()
        except BaseException:
            self._tables = before
            raise
        return []

    def _persist(self):
        if self._path is not None and not self.in_transaction:
            save(self._path, self._tables)

    def _transaction(self, action):
        if action == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._txn_snapshot = snapshot(self._tables)
            self.in_transaction = True
            return
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        if action == "commit":
            if self._path is not None:
                save(self._path, self._tables)
        else:
            self._tables = self._txn_snapshot
        self._txn_snapshot = None
        self.in_transaction = False
