"""The Database object: statement dispatch, atomicity, transactions, persistence."""
import os
import sys
import tempfile

from .errors import ExecutionError
from .expr import Compiler, Scope, keep
from .parser import parse
from .select import run_select
from .storage import (Column, Table, check_not_null, coerce, dump, load,
                      unique_violation)

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)   # INTEGER is arbitrary precision


class Database:
    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self.path = None if path is None else os.fspath(path)
        self._tables = {}          # lowercase name -> Table (insertion = creation order)
        self._txn_saved = None
        if self.path is not None and os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8", newline="") as f:
                    self._tables = load(f.read())
            except (OSError, UnicodeDecodeError) as e:
                raise ExecutionError(f"corrupt database file: {e}") from e

    # -- public API --------------------------------------------------------------
    def execute(self, sql):
        _require_str(sql)
        return self._run(parse(sql, single=True)[0])

    def executescript(self, sql):
        _require_str(sql)
        result = []
        for stmt in parse(sql, single=False):
            result = self._run(stmt)
        return result

    def close(self):
        if self.in_transaction:
            self._tables = self._txn_saved
            self.in_transaction, self._txn_saved = False, None

    # -- dispatch ----------------------------------------------------------------
    def _run(self, s):
        try:
            if s.kind == "select":
                rows, names = run_select(self._tables, s)
                self.columns = names
                return rows
            if s.kind in ("begin", "commit", "rollback"):
                getattr(self, "_" + s.kind)()
                return []
            saved = dict(self._tables)
            try:
                getattr(self, "_" + s.kind)(s)
                if not self.in_transaction:
                    self._save()
            except BaseException:
                self._tables = saved
                raise
            return []
        except (ArithmeticError, ValueError, RecursionError) as e:
            raise ExecutionError(str(e) or type(e).__name__) from e

    # -- transactions ------------------------------------------------------------
    def _begin(self):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._txn_saved = dict(self._tables)
        self.in_transaction = True

    def _commit(self):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._save()
        self.in_transaction, self._txn_saved = False, None

    def _rollback(self):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._tables = self._txn_saved
        self.in_transaction, self._txn_saved = False, None

    # -- persistence -------------------------------------------------------------
    def _save(self):
        if self.path is None:
            return
        data = dump(self._tables)
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(self.path)),
                                       prefix=".minisql-", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(data)
            os.replace(tmp, self.path)
        except OSError as e:
            if tmp is not None:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            raise ExecutionError(f"cannot write database file: {e}") from e

    # -- DDL ---------------------------------------------------------------------
    def _table(self, name):
        table = self._tables.get(name.lower())
        if table is None:
            raise ExecutionError(f"no such table: {name}")
        return table

    def _set_rows(self, table, rows):
        # Tables are never mutated (snapshots share them); replace instead.
        self._tables[table.name.lower()] = Table(table.name, table.columns, rows)

    def _create(self, s):
        if s.name.lower() in self._tables:
            if s.if_not_exists:
                return
            raise ExecutionError(f"table already exists: {s.name}")
        cols, seen, has_pk = [], set(), False
        for d in s.columns:
            if d.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {d.name}")
            seen.add(d.name.lower())
            if d.pk:
                if has_pk:
                    raise ExecutionError(f"multiple primary keys for table {s.name}")
                has_pk = True
            col = Column(d.name, d.type, d.pk, d.not_null, d.unique)
            col.default = coerce(col, d.default)
            cols.append(col)
        self._tables[s.name.lower()] = Table(s.name, cols, [])

    def _drop(self, s):
        if s.name.lower() not in self._tables:
            if s.if_exists:
                return
            raise ExecutionError(f"no such table: {s.name}")
        del self._tables[s.name.lower()]

    # -- DML ---------------------------------------------------------------------
    def _insert(self, s):
        t = self._table(s.table)
        if s.columns is None:
            targets = list(range(len(t.columns)))
        else:
            targets = _column_indexes(t, s.columns)
        comp = Compiler(Scope())
        compiled = [[comp.c(e) for e in row] for row in s.rows]

        uniques = [i for i, c in enumerate(t.columns) if c.unique]
        seen = {i: {r[i] for r in t.rows if r[i] is not None} for i in uniques}
        new_rows = list(t.rows)
        for row_fns in compiled:
            if len(row_fns) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(row_fns)}")
            row = [c.default for c in t.columns]
            for i, f in zip(targets, row_fns):
                row[i] = f(None, None)
            for i, col in enumerate(t.columns):
                row[i] = coerce(col, row[i])
                check_not_null(t.name, col, row[i])
            for i in uniques:
                v = row[i]
                if v is not None:
                    if v in seen[i]:
                        raise unique_violation(t.name, t.columns[i])
                    seen[i].add(v)
            new_rows.append(tuple(row))
        self._set_rows(t, new_rows)

    def _update(self, s):
        t = self._table(s.table)
        scope = Scope()
        scope.add(t.name, t)
        comp = Compiler(scope)
        indexes = _column_indexes(t, [c for c, _ in s.sets])
        sets = list(zip(indexes, (comp.c(e) for _, e in s.sets)))
        where = comp.c(s.where) if s.where is not None else None
        changed = sorted(indexes)

        new_rows = []
        for row in t.rows:
            if where is not None and not keep(where(row, None)):
                new_rows.append(row)
                continue
            new = list(row)
            for i, f in sets:
                new[i] = f(row, None)
            for i in changed:
                new[i] = coerce(t.columns[i], new[i])
                check_not_null(t.name, t.columns[i], new[i])
            new_rows.append(tuple(new))
        for i, col in enumerate(t.columns):
            if col.unique:
                values = [r[i] for r in new_rows if r[i] is not None]
                if len(set(values)) != len(values):
                    raise unique_violation(t.name, col)
        self._set_rows(t, new_rows)

    def _delete(self, s):
        t = self._table(s.table)
        if s.where is None:
            self._set_rows(t, [])
            return
        scope = Scope()
        scope.add(t.name, t)
        where = Compiler(scope).c(s.where)
        self._set_rows(t, [r for r in t.rows if not keep(where(r, None))])


def _column_indexes(table, names):
    """Map written column names to indexes; reject unknown and repeated ones."""
    by_name = {c.name.lower(): i for i, c in enumerate(table.columns)}
    out = []
    for name in names:
        i = by_name.get(name.lower())
        if i is None:
            raise ExecutionError(f"no such column: {name}")
        if i in out:
            raise ExecutionError(f"duplicate column name: {name}")
        out.append(i)
    return out


def _require_str(sql):
    if not isinstance(sql, str):
        raise TypeError("sql must be a str")
