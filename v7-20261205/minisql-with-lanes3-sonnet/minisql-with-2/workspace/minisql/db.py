"""The Database class: statement execution, transactions and persistence."""
import os
import sys

from . import storage
from .catalog import Column, Table, check_type, store_value
from .errors import ExecutionError
from .expr import Ctx, Scope, compile_expr, truthy
from .parser import Parser
from .query import run_select


class _deep_recursion:
    """Allow deeply nested expressions; overflow becomes an ExecutionError."""

    def __enter__(self):
        self.old = sys.getrecursionlimit()
        sys.setrecursionlimit(max(self.old, 20000))

    def __exit__(self, et, ev, tb):
        sys.setrecursionlimit(self.old)
        if et is RecursionError:
            raise ExecutionError("expression too deeply nested") from None


class Database:
    """An in-memory SQL database, optionally persisted to a file.

    ``execute`` runs one statement and returns its rows; ``executescript`` runs
    several. After a successful SELECT, ``columns`` holds the output column names.
    """

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = os.fspath(path) if path is not None else None
        self._catalog = {}
        self._txn = None
        if self._path is not None and os.path.exists(self._path):
            self._catalog = storage.load(self._path)

    # -- public API ----------------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; return its rows (``[]`` unless SELECT)."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        with _deep_recursion():
            return self._run(Parser(sql).parse_single())

    def executescript(self, sql):
        """Parse all statements, then run them; return the last result."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        result = []
        with _deep_recursion():
            for stmt in Parser(sql).parse_script():
                result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._restore(self._txn)
            self._txn = None
            self.in_transaction = False

    # -- snapshots -------------------------------------------------------------
    def _snapshot(self):
        return dict(self._catalog), {k: t.rows for k, t in self._catalog.items()}

    def _restore(self, snap):
        catalog, rows = snap
        self._catalog = dict(catalog)
        for k, t in self._catalog.items():
            t.rows = rows[k]

    def _save(self):
        if self._path is not None:
            storage.save(self._catalog, self._path)

    # -- dispatch -----------------------------------------------------------------
    def _run(self, stmt):
        kind = stmt[0]
        try:
            if kind == "select":
                cols, rows = run_select(self._catalog, stmt[1])
                self.columns = cols
                return rows
            snap = self._snapshot()
            try:
                getattr(self, "_do_" + kind)(*stmt[1:])
                if not self.in_transaction and kind not in ("begin", "rollback", "commit"):
                    self._save()
            except BaseException:
                if kind not in ("begin", "commit", "rollback"):
                    self._restore(snap)
                raise
            return []
        except (OverflowError, ZeroDivisionError, RecursionError, ValueError) as e:
            raise ExecutionError("evaluation error: %s" % e)

    # -- transactions ----------------------------------------------------------------
    def _do_begin(self):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._txn = self._snapshot()
        self.in_transaction = True

    def _do_commit(self):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._save()  # on failure the transaction stays open
        self._txn = None
        self.in_transaction = False

    def _do_rollback(self):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._restore(self._txn)
        self._txn = None
        self.in_transaction = False

    # -- DDL --------------------------------------------------------------------------
    def _do_create(self, name, if_not_exists, coldefs):
        if name.lower() in self._catalog:
            if if_not_exists:
                return
            raise ExecutionError("table already exists: %s" % name)
        cols, seen = [], set()
        for d in coldefs:
            if d["name"].lower() in seen:
                raise ExecutionError("duplicate column name: %s" % d["name"])
            seen.add(d["name"].lower())
            cols.append(Column(d["name"], d["type"], d["pk"], d["not_null"], d["unique"],
                               d["default"] if d["has_default"] else None))
        if sum(1 for c in cols if c.pk) > 1:
            raise ExecutionError("multiple primary keys for table %s" % name)
        for c in cols:
            check_type(c, c.default)
        self._catalog[name.lower()] = Table(name, cols)

    def _do_drop(self, name, if_exists):
        if name.lower() not in self._catalog:
            if if_exists:
                return
            raise ExecutionError("no such table: %s" % name)
        del self._catalog[name.lower()]

    # -- DML ----------------------------------------------------------------------------
    def _table(self, name):
        t = self._catalog.get(name.lower())
        if t is None:
            raise ExecutionError("no such table: %s" % name)
        return t

    @staticmethod
    def _table_scope(table):
        scope = Scope()
        scope.add(table.name, table)
        return scope

    @staticmethod
    def _resolve_columns(table, names):
        idxs, seen = [], set()
        for n in names:
            i = table.column_index(n)
            if i in seen:
                raise ExecutionError("duplicate column name: %s" % n)
            seen.add(i)
            idxs.append(i)
        return idxs

    def _do_insert(self, tname, colnames, rows):
        table = self._table(tname)
        idxs = (self._resolve_columns(table, colnames) if colnames is not None
                else list(range(len(table.columns))))
        ctx = Ctx(Scope())
        fns = [[compile_expr(e, ctx) for e in row] for row in rows]
        uniq = [(i, c) for i, c in enumerate(table.columns) if c.unique]
        seen = {i: {r[i] for r in table.rows if r[i] is not None} for i, _ in uniq}
        new_rows = []
        for row in fns:
            if len(row) != len(idxs):
                raise ExecutionError("expected %d values, got %d" % (len(idxs), len(row)))
            given = {i: f(()) for i, f in zip(idxs, row)}
            out = [store_value(table, c, given[i] if i in given else c.default)
                   for i, c in enumerate(table.columns)]
            for i, c in uniq:
                v = out[i]
                if v is not None:
                    if v in seen[i]:
                        raise ExecutionError("UNIQUE constraint failed: %s.%s" % (table.name, c.name))
                    seen[i].add(v)
            new_rows.append(tuple(out))
        table.rows = table.rows + new_rows

    def _do_update(self, tname, sets, where):
        table = self._table(tname)
        idxs = self._resolve_columns(table, [n for n, _ in sets])
        ctx = Ctx(self._table_scope(table))
        fns = [compile_expr(e, ctx) for _, e in sets]
        wfn = compile_expr(where, ctx) if where is not None else None
        new_rows = []
        for row in table.rows:
            if wfn is not None and not truthy(wfn(row)):
                new_rows.append(row)
                continue
            vals = [f(row) for f in fns]
            out = list(row)
            for i, v in zip(idxs, vals):
                out[i] = v
            new_rows.append(tuple(store_value(table, c, out[i]) if i in idxs else out[i]
                                  for i, c in enumerate(table.columns)))
        for i, c in enumerate(table.columns):
            if c.unique and i in idxs:
                seen = set()
                for r in new_rows:
                    if r[i] is not None:
                        if r[i] in seen:
                            raise ExecutionError("UNIQUE constraint failed: %s.%s" % (table.name, c.name))
                        seen.add(r[i])
        table.rows = new_rows

    def _do_delete(self, tname, where):
        table = self._table(tname)
        if where is None:
            table.rows = []
            return
        wfn = compile_expr(where, Ctx(self._table_scope(table)))
        table.rows = [r for r in table.rows if not truthy(wfn(r))]


def connect(path=None):
    """Open (or create lazily) a database; ``path=None`` is purely in-memory."""
    return Database(path)
