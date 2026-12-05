"""The Database class: statement dispatch, DDL/DML, transactions and persistence.

Tables are immutable; every statement builds new Table objects and swaps them in only
when it has fully succeeded, which makes each statement atomic and a transaction snapshot
a plain reference to the previous ``tables`` dict.
"""
import contextlib
import os
import sys

from . import storage
from .errors import ExecutionError
from .expr import Compiler, Scope, keep
from .model import Column, Table, TYPE_NAMES, type_name
from .parser import parse_script
from .query import run_select


def _coerce(column, value):
    """Type-check ``value`` for ``column`` (NULL passes); returns the value to store."""
    if value is None:
        return None
    ok = (
        isinstance(value, int) if column.type is int
        else isinstance(value, (int, float)) if column.type is float
        else isinstance(value, str)
    )
    if not ok:
        raise ExecutionError(
            f"type mismatch for column {column.name}: expected {TYPE_NAMES[column.type]}, "
            f"got {type_name(value)}")
    return float(value) if column.type is float else value


def _check_row(table, row):
    """Type and NOT NULL checks, per column in table order; returns the coerced row."""
    out = []
    for col, value in zip(table.columns, row):
        value = _coerce(col, value)
        if value is None and col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
        out.append(value)
    return tuple(out)


def _unique_error(table, col):
    return ExecutionError(f"UNIQUE constraint failed: {table.name}.{col.name}")


@contextlib.contextmanager
def _deep_recursion(limit=20000):
    """Allow long operator chains (compiled to nested closures) while running a statement."""
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, limit))
    try:
        yield
    finally:
        sys.setrecursionlimit(old)


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = None if path is None else os.fspath(path)
        self._tables = {}
        self._snapshot = None
        if self._path is not None:
            self._tables = storage.load(self._path)

    # -- public API -------------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; returns rows for SELECT, else ``[]``."""
        self._require_text(sql)
        with _deep_recursion():
            return self._run(parse_script(sql, single=True)[0])

    def executescript(self, sql):
        """Parse all statements, run them in order, return the last result."""
        self._require_text(sql)
        result = []
        with _deep_recursion():
            for stmt in parse_script(sql):
                result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._tables = self._snapshot
            self._snapshot = None
            self.in_transaction = False

    # -- dispatch ---------------------------------------------------------
    @staticmethod
    def _require_text(sql):
        if not isinstance(sql, str):
            raise TypeError("SQL must be a str")

    def _run(self, stmt):
        saved = (self._tables, self._snapshot, self.in_transaction)
        try:
            result = getattr(self, "_do_" + stmt.kind)(stmt)
            if stmt.kind != "select" and not self.in_transaction and self._path is not None:
                storage.save(self._path, self._tables)
        except ExecutionError:
            self._tables, self._snapshot, self.in_transaction = saved
            raise
        except (OverflowError, ValueError, ZeroDivisionError, RecursionError) as e:
            self._tables, self._snapshot, self.in_transaction = saved
            raise ExecutionError(f"evaluation failed: {e}") from None
        return result

    def _table(self, name):
        table = self._tables.get(name.lower())
        if table is None:
            raise ExecutionError(f"no such table: {name}")
        return table

    def _put(self, table):
        tables = dict(self._tables)
        tables[table.name.lower()] = table
        self._tables = tables

    # -- transactions -----------------------------------------------------
    def _do_begin(self, stmt):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._snapshot = self._tables
        self.in_transaction = True
        return []

    def _do_commit(self, stmt):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._snapshot = None
        self.in_transaction = False
        return []

    def _do_rollback(self, stmt):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._tables = self._snapshot
        self._snapshot = None
        self.in_transaction = False
        return []

    # -- DDL --------------------------------------------------------------
    def _do_create(self, stmt):
        if stmt.name.lower() in self._tables:
            if stmt.if_not_exists:
                return []
            raise ExecutionError(f"table already exists: {stmt.name}")
        seen, columns, primary = set(), [], 0
        for c in stmt.columns:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
            primary += c.primary_key
            if primary > 1:
                raise ExecutionError(f"multiple primary keys for table {stmt.name}")
            col = Column(c.name, c.type, c.primary_key, c.not_null, c.unique)
            col.default = _coerce(col, c.default)
            columns.append(col)
        self._put(Table(stmt.name, columns))
        return []

    def _do_drop(self, stmt):
        if stmt.name.lower() not in self._tables:
            if stmt.if_exists:
                return []
            raise ExecutionError(f"no such table: {stmt.name}")
        tables = dict(self._tables)
        del tables[stmt.name.lower()]
        self._tables = tables
        return []

    # -- DML --------------------------------------------------------------
    def _do_insert(self, stmt):
        table = self._table(stmt.name)
        if stmt.columns is None:
            targets = list(range(len(table.columns)))
        else:
            targets, seen = [], set()
            for name in stmt.columns:
                idx = table.index.get(name.lower())
                if idx is None:
                    raise ExecutionError(f"no such column: {name}")
                if idx in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(idx)
                targets.append(idx)
        comp = Compiler(Scope([]))
        compiled = [[comp.compile(e) for e in row] for row in stmt.rows]

        uniques = [i for i, c in enumerate(table.columns) if c.unique]
        seen_vals = {i: {r[i] for r in table.rows if r[i] is not None} for i in uniques}
        new_rows = []
        for row_fns in compiled:
            if len(row_fns) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(row_fns)}")
            values = [f((), None) for f in row_fns]
            row = [c.default for c in table.columns]
            for idx, v in zip(targets, values):
                row[idx] = v
            row = _check_row(table, row)
            for i in uniques:
                if row[i] is not None and row[i] in seen_vals[i]:
                    raise _unique_error(table, table.columns[i])
            for i in uniques:
                if row[i] is not None:
                    seen_vals[i].add(row[i])
            new_rows.append(row)
        self._put(table.with_rows(table.rows + tuple(new_rows)))
        return []

    def _do_update(self, stmt):
        table = self._table(stmt.name)
        scope = Scope([(table.name.lower(), table, 0)])
        comp = Compiler(scope)
        targets, seen = [], set()
        for name, expr in stmt.sets:
            idx = table.index.get(name.lower())
            if idx is None:
                raise ExecutionError(f"no such column: {name}")
            if idx in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(idx)
            targets.append((idx, comp.compile(expr)))
        where = comp.compile(stmt.where) if stmt.where is not None else None
        changed = sorted(seen)

        new_rows = []
        for row in table.rows:
            if where is not None and not keep(where(row, None)):
                new_rows.append(row)
                continue
            new = list(row)
            for idx, fn in targets:
                new[idx] = fn(row, None)
            for idx in changed:
                col = table.columns[idx]
                v = _coerce(col, new[idx])
                if v is None and col.not_null:
                    raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
                new[idx] = v
            new_rows.append(tuple(new))
        for i, col in enumerate(table.columns):
            if col.unique:
                vals = [r[i] for r in new_rows if r[i] is not None]
                if len(set(vals)) != len(vals):
                    raise _unique_error(table, col)
        self._put(table.with_rows(new_rows))
        return []

    def _do_delete(self, stmt):
        table = self._table(stmt.name)
        if stmt.where is None:
            self._put(table.with_rows(()))
            return []
        where = Compiler(Scope([(table.name.lower(), table, 0)])).compile(stmt.where)
        self._put(table.with_rows([r for r in table.rows if not keep(where(r, None))]))
        return []

    def _do_select(self, stmt):
        names, rows = run_select(self._tables, stmt)
        self.columns = names
        return rows
