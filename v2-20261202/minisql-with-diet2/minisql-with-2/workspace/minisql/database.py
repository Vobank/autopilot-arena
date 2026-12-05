"""The Database class: parsing, dispatch, transactions and persistence."""

import os

from . import executor, storage
from .errors import ExecutionError, SQLError
from .parser import parse_script, parse_single

_WRITING = frozenset(["create", "drop", "insert", "update", "delete"])


class Database:
    """An in-memory SQL database with optional file persistence."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = None if path is None else os.fspath(path)
        self._tables = {}
        self._snapshot = None
        if self._path is not None and os.path.exists(self._path):
            self._tables = storage.load(self._path)

    def execute(self, sql):
        """Run exactly one statement; returns rows for SELECT, else ``[]``."""
        return self._run(parse_single(self._text(sql)))

    def executescript(self, sql):
        """Parse all statements, run them in order, return the last result."""
        stmts = parse_script(self._text(sql))
        result = []
        for st in stmts:
            result = self._run(st)
        return result

    def close(self):
        """Roll back any open transaction."""
        if self.in_transaction:
            self._tables = self._snapshot
            self._snapshot = None
            self.in_transaction = False

    @staticmethod
    def _text(sql):
        if not isinstance(sql, str):
            raise TypeError("SQL must be a str")
        return sql

    def _run(self, stmt):
        try:
            return self._dispatch(stmt)
        except SQLError:
            raise
        except (OverflowError, RecursionError, ValueError, ArithmeticError) as e:
            raise ExecutionError(f"evaluation failed: {e}") from e

    def _dispatch(self, stmt):
        kind = stmt[0]
        if kind == "select":
            rows, names = executor.select(self._tables, stmt[1])
            self.columns = names
            return rows
        if kind == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._snapshot = self._tables
            self.in_transaction = True
            return []
        if kind == "commit":
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            self._save()
            self._snapshot = None
            self.in_transaction = False
            return []
        if kind == "rollback":
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            self.close()
            return []
        old = self._tables
        self._tables = getattr(executor, {"create": "create_table", "drop": "drop_table"}
                               .get(kind, kind))(old, *stmt[1:])
        if not self.in_transaction:
            try:
                self._save()
            except ExecutionError:
                self._tables = old
                raise
        return []

    def _save(self):
        if self._path is None:
            return
        try:
            storage.save(self._path, self._tables)
        except OSError as e:
            raise ExecutionError(f"cannot write database file: {e}") from e
