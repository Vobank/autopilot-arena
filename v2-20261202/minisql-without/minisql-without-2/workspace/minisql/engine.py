"""The Database: statement dispatch, DDL/DML, transactions, persistence hooks."""
import os

from . import storage
from .errors import ExecutionError, SQLError
from .evaluator import Compiler, Scope, type_name, truth
from .model import Column, Table
from .parser import parse
from .query import run_select


def _check_type(col, v):
    """Type check and coerce a value for storage in `col`."""
    if v is None:
        return None
    got = type_name(v)
    if col.type == "REAL" and got in ("INTEGER", "REAL"):
        return float(v)
    if got != col.type:
        raise ExecutionError(
            f"type mismatch for column {col.name}: expected {col.type}, got {got}")
    return v


def _check_row(table, row):
    """Per-row type and NOT NULL checks (in column order); returns the coerced row."""
    out = []
    for col, v in zip(table.columns, row):
        v = _check_type(col, v)
        if v is None and col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
        out.append(v)
    return tuple(out)


def _unique_columns(table):
    return [i for i, c in enumerate(table.columns) if c.unique]


def _check_unique_all(table, rows):
    for i in _unique_columns(table):
        seen = set()
        for r in rows:
            v = r[i]
            if v is None:
                continue
            if v in seen:
                raise ExecutionError(
                    f"UNIQUE constraint failed: {table.name}.{table.columns[i].name}")
            seen.add(v)


class Database:
    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = os.fspath(path) if path is not None else None
        self._tables = {}      # lower-cased name -> Table, in creation order
        self._snapshot = None  # tables at BEGIN
        if self._path is not None and os.path.exists(self._path):
            self._tables = storage.load(self._path)

    # -- public API
    def execute(self, sql):
        self._require_text(sql)
        return self._run(parse(sql, single=True)[0])

    def executescript(self, sql):
        self._require_text(sql)
        result = []
        for st in parse(sql, single=False):
            result = self._run(st)
        return result

    def close(self):
        if self.in_transaction:
            self._tables = self._snapshot
            self._snapshot = None
            self.in_transaction = False

    @staticmethod
    def _require_text(sql):
        if not isinstance(sql, str):
            raise TypeError("SQL must be a str")

    # -- dispatch
    def _run(self, st):
        old = self._tables
        try:
            if st.kind == "select":
                rows, names = run_select(self._tables, st)
                self.columns = names
                return rows
            getattr(self, "_do_" + st.kind)(st)
            if st.kind not in ("begin", "commit", "rollback") and not self.in_transaction:
                self._save()
            return []
        except (SQLError, ExecutionError):
            self._tables = old
            raise
        except (ArithmeticError, ValueError, RecursionError) as e:
            self._tables = old
            raise ExecutionError(str(e)) from e

    def _save(self):
        if self._path is not None:
            storage.save(self._path, self._tables)

    # -- transactions
    def _do_begin(self, st):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._snapshot = self._tables
        self.in_transaction = True

    def _do_commit(self, st):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._save()  # on failure the transaction stays open
        self._snapshot = None
        self.in_transaction = False

    def _do_rollback(self, st):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._tables = self._snapshot
        self._snapshot = None
        self.in_transaction = False

    # -- DDL
    def _table(self, name):
        table = self._tables.get(name.lower())
        if table is None:
            raise ExecutionError(f"no such table: {name}")
        return table

    def _do_create(self, st):
        if st.name.lower() in self._tables:
            if st.if_not_exists:
                return
            raise ExecutionError(f"table already exists: {st.name}")
        cols, seen = [], set()
        for c in st.cols:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
            col = Column(c.name, c.type, c.pk, c.not_null or c.pk, c.unique or c.pk, c.default)
            cols.append(col._replace(default=_check_type(col, col.default)))
        if sum(c.primary_key for c in cols) > 1:
            raise ExecutionError(f"multiple primary keys for table {st.name}")
        tables = dict(self._tables)
        tables[st.name.lower()] = Table(st.name, cols)
        self._tables = tables

    def _do_drop(self, st):
        if st.name.lower() not in self._tables:
            if st.if_exists:
                return
            raise ExecutionError(f"no such table: {st.name}")
        tables = dict(self._tables)
        del tables[st.name.lower()]
        self._tables = tables

    # -- DML
    def _replace_table(self, table):
        tables = dict(self._tables)
        tables[table.name.lower()] = table
        self._tables = tables

    @staticmethod
    def _table_scope(table):
        scope = Scope()
        scope.add_table(table.name, table)
        return scope

    def _do_insert(self, st):
        table = self._table(st.name)
        ncols = len(table.columns)
        if st.cols is None:
            targets = list(range(ncols))
        else:
            targets, seen = [], set()
            for name in st.cols:
                try:
                    idx = table.column_index(name)
                except KeyError:
                    raise ExecutionError(f"no such column: {name}") from None
                if idx in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(idx)
                targets.append(idx)
        compiler = Compiler(Scope())
        compiled = [[compiler.compile(e) for e in row] for row in st.rows]

        rows = list(table.rows)
        uniq = {i: {r[i] for r in rows if r[i] is not None} for i in _unique_columns(table)}
        for fns in compiled:
            if len(fns) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(fns)}")
            row = [c.default for c in table.columns]
            for idx, f in zip(targets, fns):
                row[idx] = f(())
            row = _check_row(table, row)
            for i, seen in uniq.items():
                if row[i] is not None and row[i] in seen:
                    raise ExecutionError(
                        f"UNIQUE constraint failed: {table.name}.{table.columns[i].name}")
            for i, seen in uniq.items():
                if row[i] is not None:
                    seen.add(row[i])
            rows.append(row)
        self._replace_table(table.with_rows(rows))

    def _do_update(self, st):
        table = self._table(st.name)
        scope = self._table_scope(table)
        compiler = Compiler(scope)
        targets, seen = [], set()
        for name, expr in st.sets:
            try:
                idx = table.column_index(name)
            except KeyError:
                raise ExecutionError(f"no such column: {name}") from None
            if idx in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(idx)
            targets.append((idx, compiler.compile(expr)))
        where = compiler.compile(st.where) if st.where is not None else None

        rows = []
        for row in table.rows:
            if where is None or truth(where(row)) is True:
                new = list(row)
                for idx, f in targets:
                    new[idx] = f(row)
                row = _check_row(table, new)
            rows.append(row)
        _check_unique_all(table, rows)
        self._replace_table(table.with_rows(rows))

    def _do_delete(self, st):
        table = self._table(st.name)
        where = None
        if st.where is not None:
            where = Compiler(self._table_scope(table)).compile(st.where)
        rows = [] if where is None else [r for r in table.rows if truth(where(r)) is not True]
        self._replace_table(table.with_rows(rows))
