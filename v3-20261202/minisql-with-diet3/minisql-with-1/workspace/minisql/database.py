"""The Database object: statement dispatch, atomicity, transactions and persistence."""
import os

from . import storage
from .catalog import Column, Table
from .errors import ExecutionError
from .expr import Scope, compile_expr
from .parser import parse_one, parse_script
from .select import lookup, run_select
from .values import condition


class Database:
    """An in-memory SQL database, optionally backed by a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = None if path is None else os.fspath(path)
        self._tables = {}
        self._snapshot = None
        if self._path is not None and os.path.exists(self._path):
            self._tables = storage.read_file(self._path)

    # -- public API
    def execute(self, sql):
        """Run exactly one statement; returns its rows (SELECT) or []."""
        self._require_text(sql)
        return self._run(parse_one(sql))

    def executescript(self, sql):
        """Parse every statement, then run them in order; returns the last result."""
        self._require_text(sql)
        result = []
        for stmt in parse_script(sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._rollback()

    @staticmethod
    def _require_text(sql):
        if not isinstance(sql, str):
            raise TypeError("SQL must be a str")

    # -- snapshots (rows are replaced, never mutated, so a snapshot is cheap)
    def _take(self):
        return [(k, t, t.rows) for k, t in self._tables.items()]

    def _restore(self, snap):
        self._tables = {}
        for k, t, rows in snap:
            t.rows = rows
            self._tables[k] = t

    # -- dispatch
    def _run(self, st):
        try:
            return self._dispatch(st)
        except (OverflowError, RecursionError) as exc:
            raise ExecutionError(f"evaluation failed: {exc}") from exc

    def _dispatch(self, st):
        kind = st.kind
        if kind == "select":
            cols, rows = run_select(self._tables, st)
            self.columns = cols
            return rows
        if kind == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._snapshot = self._take()
            self.in_transaction = True
            return []
        if kind in ("commit", "rollback"):
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            if kind == "rollback":
                self._rollback()
            else:
                self._save()
                self._snapshot, self.in_transaction = None, False
            return []
        snap = self._take()
        try:
            getattr(self, "_do_" + kind)(st)
            if not self.in_transaction:
                self._save()
        except BaseException:
            self._restore(snap)
            raise
        return []

    def _rollback(self):
        self._restore(self._snapshot)
        self._snapshot, self.in_transaction = None, False

    def _save(self):
        if self._path is not None:
            storage.write_file(self._path, storage.dump(self._tables))

    # -- DDL
    def _do_create(self, st):
        key = st.name.lower()
        if key in self._tables:
            if st.if_not_exists:
                return
            raise ExecutionError(f"table already exists: {st.name}")
        cols, seen, pks = [], set(), 0
        for cd in st.columns:
            if cd.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {cd.name}")
            seen.add(cd.name.lower())
            if cd.pk:
                pks += 1
                if pks > 1:
                    raise ExecutionError(f"multiple primary keys for table {st.name}")
            col = Column(cd.name, cd.type, cd.pk, cd.not_null, cd.unique, cd.default)
            col.default = col.coerce(col.default)
            cols.append(col)
        self._tables[key] = Table(st.name, cols)

    def _do_drop(self, st):
        if st.name.lower() not in self._tables:
            if st.if_exists:
                return
            raise ExecutionError(f"no such table: {st.name}")
        del self._tables[st.name.lower()]

    # -- DML
    def _do_insert(self, st):
        table = lookup(self._tables, st.name)
        if st.columns is None:
            targets = list(range(len(table.columns)))
        else:
            targets, seen = [], set()
            for name in st.columns:
                i = table.index.get(name.lower())
                if i is None:
                    raise ExecutionError(f"no such column: {name}")
                if i in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(i)
                targets.append(i)
        empty = Scope()
        compiled = [[compile_expr(e, empty) for e in row] for row in st.rows]
        unique = [i for i, c in enumerate(table.columns) if c.unique]
        seen = {i: {r[i] for r in table.rows if r[i] is not None} for i in unique}
        new_rows = []
        for fns in compiled:
            if len(fns) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(fns)}")
            values = [f(()) for f in fns]
            row = [c.default for c in table.columns]
            for i, v in zip(targets, values):
                row[i] = v
            row = [table.check(i, v) for i, v in enumerate(row)]
            for i in unique:
                v = row[i]
                if v is not None:
                    if v in seen[i]:
                        raise ExecutionError(
                            f"UNIQUE constraint failed: {table.name}.{table.columns[i].name}")
                    seen[i].add(v)
            new_rows.append(row)
        table.rows = table.rows + new_rows

    def _single_scope(self, table):
        scope = Scope()
        scope.add(table.name, table)
        return scope

    def _do_update(self, st):
        table = lookup(self._tables, st.name)
        scope = self._single_scope(table)
        targets, seen = [], set()
        for name, expr in st.sets:
            i = table.index.get(name.lower())
            if i is None:
                raise ExecutionError(f"no such column: {name}")
            if i in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(i)
            targets.append((i, compile_expr(expr, scope)))
        targets.sort(key=lambda t: t[0])
        where = compile_expr(st.where, scope) if st.where is not None else None
        new_rows = []
        for row in table.rows:
            if where is not None and not condition(where(row)):
                new_rows.append(row)
                continue
            values = [(i, f(row)) for i, f in targets]
            new = list(row)
            for i, v in values:
                new[i] = table.check(i, v)
            new_rows.append(new)
        for i, _ in targets:
            if table.columns[i].unique:
                table.unique_violation(i, new_rows)
        table.rows = new_rows

    def _do_delete(self, st):
        table = lookup(self._tables, st.name)
        if st.where is None:
            table.rows = []
            return
        where = compile_expr(st.where, self._single_scope(table))
        table.rows = [r for r in table.rows if not condition(where(r))]
