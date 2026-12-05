"""The Database class: statement dispatch, DDL/DML, transactions, persistence."""
import os

from . import storage
from .errors import ExecutionError, SQLError
from .evaluator import Scope, ev, resolve, truth
from .parser import parse
from .schema import Column, Table, check_unique_all, coerce, unique_indexes
from .select import run_select


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._tables = {}  # lower-case name -> Table, in creation order
        self._saved = None
        self._path = None if path is None else os.fspath(path)
        if self._path is not None and os.path.exists(self._path):
            self._tables = storage.load_file(self._path)

    # -- public API ----------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; returns the rows of a SELECT, else []."""
        return self._run(self._parse(sql, True)[0])

    def executescript(self, sql):
        """Parse all statements, run them in order, return the last result."""
        result = []
        for st in self._parse(sql, False):
            result = self._run(st)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._rollback()

    # -- internals -----------------------------------------------------
    @staticmethod
    def _parse(sql, single):
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        try:
            return parse(sql, single)
        except RecursionError:
            raise SQLError("expression too deeply nested") from None

    def table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    def _snapshot(self):
        return dict(self._tables), {k: t.rows for k, t in self._tables.items()}

    def _restore(self, snap):
        self._tables = dict(snap[0])
        for k, rows in snap[1].items():
            self._tables[k].rows = rows

    def _rollback(self):
        self._restore(self._saved)
        self._saved, self.in_transaction = None, False

    def _persist(self):
        if self._path is not None:
            storage.write_file(self._path, self._tables)

    def _run(self, st):
        try:
            return self._run_inner(st)
        except RecursionError:
            raise ExecutionError("expression too deeply nested") from None

    def _run_inner(self, st):
        kind = st["type"]
        if kind == "select":
            rows, names = run_select(self, st)
            self.columns = names
            return rows
        if kind == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._saved, self.in_transaction = self._snapshot(), True
            return []
        if kind in ("commit", "rollback"):
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            if kind == "commit":
                self._persist()  # on failure the transaction stays open
                self._saved, self.in_transaction = None, False
            else:
                self._rollback()
            return []
        snap = self._snapshot()
        try:
            getattr(self, "_do_" + kind)(st)
            if not self.in_transaction:
                self._persist()
        except Exception:
            self._restore(snap)
            raise
        return []

    # -- DDL -----------------------------------------------------------
    def _do_create(self, st):
        name = st["name"]
        if name.lower() in self._tables:
            if st["if_not_exists"]:
                return
            raise ExecutionError(f"table already exists: {name}")
        seen = set()
        for c in st["columns"]:
            if c["name"].lower() in seen:
                raise ExecutionError(f"duplicate column name: {c['name']}")
            seen.add(c["name"].lower())
        if sum(c["pk"] for c in st["columns"]) > 1:
            raise ExecutionError(f"multiple primary keys for table {name}")
        cols = []
        for c in st["columns"]:
            col = Column(c["name"], c["type"], c["pk"], c["not_null"] or c["pk"], c["unique"] or c["pk"], None)
            if c["default"] is not None:
                col = col._replace(default=coerce(Table(name, []), col._replace(not_null=False), c["default"]))
            cols.append(col)
        self._tables[name.lower()] = Table(name, cols)

    def _do_drop(self, st):
        if st["name"].lower() not in self._tables:
            if st["if_exists"]:
                return
            raise ExecutionError(f"no such table: {st['name']}")
        del self._tables[st["name"].lower()]

    # -- DML -----------------------------------------------------------
    @staticmethod
    def _column_index(table, name):
        i = table.index.get(name.lower())
        if i is None:
            raise ExecutionError(f"no such column: {name}")
        return i

    def _do_insert(self, st):
        t = self.table(st["name"])
        ncols = len(t.columns)
        if st["columns"] is None:
            targets = list(range(ncols))
        else:
            targets, seen = [], set()
            for name in st["columns"]:
                i = self._column_index(t, name)
                if i in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(i)
                targets.append(i)
        scope = Scope()
        value_rows = [[resolve(e, scope) for e in row] for row in st["rows"]]
        uidx = unique_indexes(t)
        seen_vals = {i: {r[i] for r in t.rows if r[i] is not None} for i in uidx}
        new_rows = []
        for exprs in value_rows:
            if len(exprs) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(exprs)}")
            vals = [ev(e, (), None) for e in exprs]
            full = [c.default for c in t.columns]
            for i, v in zip(targets, vals):
                full[i] = v
            row = tuple(coerce(t, c, v) for c, v in zip(t.columns, full))
            for i in uidx:
                if row[i] is not None and row[i] in seen_vals[i]:
                    raise ExecutionError(f"UNIQUE constraint failed: {t.name}.{t.columns[i].name}")
            for i in uidx:
                if row[i] is not None:
                    seen_vals[i].add(row[i])
            new_rows.append(row)
        t.rows = t.rows + new_rows

    def _do_update(self, st):
        t = self.table(st["name"])
        scope = Scope()
        scope.add(t.name, t)
        targets, seen = [], set()
        for name, _ in st["sets"]:
            i = self._column_index(t, name)
            if i in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(i)
            targets.append(i)
        exprs = [resolve(e, scope) for _, e in st["sets"]]
        where = resolve(st["where"], scope) if st["where"] is not None else None
        new_rows = []
        for row in t.rows:
            if where is None or truth(ev(where, row, None)):
                vals = [ev(e, row, None) for e in exprs]
                new = list(row)
                for i, v in zip(targets, vals):
                    new[i] = v
                row = tuple(coerce(t, c, v) if i in seen else v for i, (c, v) in enumerate(zip(t.columns, new)))
            new_rows.append(row)
        check_unique_all(t, new_rows)
        t.rows = new_rows

    def _do_delete(self, st):
        t = self.table(st["name"])
        scope = Scope()
        scope.add(t.name, t)
        where = resolve(st["where"], scope) if st["where"] is not None else None
        if where is None:
            t.rows = []
        else:
            t.rows = [r for r in t.rows if not truth(ev(where, r, None))]
