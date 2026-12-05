"""The Database: statement execution, transactions and persistence hooks."""
import os

from . import storage
from .errors import ExecutionError
from .expr import Compiler, Scope, has_aggregate, is_num, truthy
from .lexer import tokenize
from .parser import Parser
from .storage import Column, Table, check_value


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.path = None if path is None else os.fspath(path)
        self.tables = {}
        self.columns = []
        self.in_transaction = False
        self._txn = None
        if self.path is not None and os.path.exists(self.path):
            self.tables = storage.load(self.path)

    # -- public API ----------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; returns rows for SELECT, else []."""
        _require_str(sql)
        stmt = Parser(sql, tokenize(sql)).parse_one()
        return self._run(stmt)

    def executescript(self, sql):
        """Parse every statement first, then run them; returns the last result."""
        _require_str(sql)
        stmts = Parser(sql, tokenize(sql)).parse_all()
        result = []
        for s in stmts:
            result = self._run(s)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._restore(self._txn)
            self._txn, self.in_transaction = None, False

    # -- snapshots -----------------------------------------------------
    def _snapshot(self):
        return [(k, t, t.rows) for k, t in self.tables.items()]

    def _restore(self, snap):
        self.tables = {}
        for k, t, rows in snap:
            t.rows = rows
            self.tables[k] = t

    # -- dispatch ------------------------------------------------------
    def _run(self, s):
        try:
            if s.kind == "select":
                rows, names = self._select(s)
                self.columns = names
                return rows
            before = (self._snapshot(), self._txn, self.in_transaction)
            try:
                getattr(self, "_do_" + s.kind)(s)
                if not self.in_transaction and self.path is not None:
                    storage.save(self.path, self.tables)
            except BaseException:
                self._restore(before[0])
                self._txn, self.in_transaction = before[1], before[2]
                raise
            return []
        except (OverflowError, ValueError, RecursionError, ZeroDivisionError) as e:
            raise ExecutionError(f"evaluation failed: {e}") from None

    def _table(self, name):
        t = self.tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- transactions --------------------------------------------------
    def _do_begin(self, s):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._txn, self.in_transaction = self._snapshot(), True

    def _do_commit(self, s):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._txn, self.in_transaction = None, False

    def _do_rollback(self, s):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._restore(self._txn)
        self._txn, self.in_transaction = None, False

    # -- DDL -----------------------------------------------------------
    def _do_create(self, s):
        if s.name.lower() in self.tables:
            if s.if_not_exists:
                return
            raise ExecutionError(f"table already exists: {s.name}")
        cols, seen = [], set()
        for c in s.cols:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
            cols.append(Column(c.name, c.type, c.pk, c.not_null or c.pk, c.unique or c.pk, c.default))
        if sum(c.pk for c in cols) > 1:
            raise ExecutionError(f"multiple primary keys for table {s.name}")
        table = Table(s.name, cols)
        cols = [c._replace(default=check_value(table, i, c.default) if c.default is not None else None)
                for i, c in enumerate(cols)]
        self.tables[s.name.lower()] = Table(s.name, cols)

    def _do_drop(self, s):
        if s.name.lower() not in self.tables:
            if s.if_exists:
                return
            raise ExecutionError(f"no such table: {s.name}")
        del self.tables[s.name.lower()]

    # -- DML -----------------------------------------------------------
    def _target_columns(self, table, names):
        idxs = []
        for n in names:
            i = table.index.get(n.lower())
            if i is None:
                raise ExecutionError(f"no such column: {n}")
            if i in idxs:
                raise ExecutionError(f"duplicate column name: {n}")
            idxs.append(i)
        return idxs

    def _do_insert(self, s):
        table = self._table(s.name)
        ncols = len(table.columns)
        idxs = list(range(ncols)) if s.cols is None else self._target_columns(table, s.cols)
        comp = Compiler(Scope())
        rows_f = [[comp.comp(e) for e in row] for row in s.rows]
        uniq = [i for i, c in enumerate(table.columns) if c.unique]
        seen = {i: {r[i] for r in table.rows if r[i] is not None} for i in uniq}
        new_rows = []
        for fs in rows_f:
            if len(fs) != len(idxs):
                raise ExecutionError(f"expected {len(idxs)} values, got {len(fs)}")
            vals = {i: f(None) for i, f in zip(idxs, fs)}
            row = [vals[i] if i in vals else table.columns[i].default for i in range(ncols)]
            row = [check_value(table, i, v) for i, v in enumerate(row)]
            for i in uniq:
                if row[i] is not None and row[i] in seen[i]:
                    raise ExecutionError(
                        f"UNIQUE constraint failed: {table.name}.{table.columns[i].name}")
            for i in uniq:
                if row[i] is not None:
                    seen[i].add(row[i])
            new_rows.append(row)
        table.rows = table.rows + new_rows

    def _do_update(self, s):
        table = self._table(s.name)
        scope = Scope()
        scope.add(table.name, table)
        targets = self._target_columns(table, [c for c, _ in s.sets])
        comp = Compiler(scope)
        fs = [comp.comp(e) for _, e in s.sets]
        where = comp.comp(s.where) if s.where is not None else None
        new_rows = []
        for r in table.rows:
            if where is not None and not truthy(where(r)):
                new_rows.append(r)
                continue
            new = list(r)
            for i, f in zip(targets, fs):
                new[i] = check_value(table, i, f(r))
            new_rows.append(new)
        for i, c in enumerate(table.columns):
            if c.unique:
                vals = [r[i] for r in new_rows if r[i] is not None]
                if len(set(vals)) != len(vals):
                    raise ExecutionError(f"UNIQUE constraint failed: {table.name}.{c.name}")
        table.rows = new_rows

    def _do_delete(self, s):
        table = self._table(s.name)
        if s.where is None:
            table.rows = []
            return
        scope = Scope()
        scope.add(table.name, table)
        where = Compiler(scope).comp(s.where)
        table.rows = [r for r in table.rows if not truthy(where(r))]

    # -- SELECT --------------------------------------------------------
    def _select(self, s):
        scope, joins = Scope(), []
        tables = []
        for ref in s.tables:
            t = self._table(ref.name)
            scope.add(ref.alias or ref.name, t)
            tables.append(t)
            on = Compiler(scope).comp(ref.on) if ref.on is not None else None
            joins.append((ref.join, on, t))
        base = Compiler(scope)

        # output items: (node, name, explicit alias)
        items = []
        for it in s.items:
            if it.star:
                if it.qual is not None and it.qual.lower() not in scope.quals:
                    raise ExecutionError(f"no such table: {it.qual}")
                if not scope.cols:
                    raise ExecutionError("no tables specified")
                for i, (q, _, declared) in enumerate(scope.cols):
                    if it.qual is None or q == it.qual.lower():
                        items.append((("colidx", i), declared, None))
            elif it.alias is None and it.expr[0] == "col":
                items.append((it.expr, scope.cols[scope.resolve(it.expr[1], it.expr[2])][2], None))
            else:
                items.append((it.expr, it.alias if it.alias is not None else it.text, it.alias))

        order_nodes = [e for e, _ in s.order]
        is_agg = bool(s.group) or s.having is not None or any(
            has_aggregate(n) for n, _, _ in items) or any(has_aggregate(n) for n in order_nodes)
        where = base.comp(s.where) if s.where is not None else None
        group_fs = [base.comp(e) for e in s.group]
        gb = set()
        for e in s.group:
            if e[0] == "col":
                gb.add(scope.resolve(e[1], e[2]))
        comp = Compiler(scope, group=is_agg, gb=gb)
        outs = [comp.comp(n) for n, _, _ in items]
        having = comp.comp(s.having) if s.having is not None else None
        aliases = {}
        for pos, (_, _, alias) in enumerate(items):
            if alias is not None:
                aliases.setdefault(alias.lower(), pos)
        keys = []  # ('pos', k) or ('fn', f)
        for e in order_nodes:
            if e[0] == "lit" and type(e[1]) is int:
                if not 1 <= e[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                keys.append(("pos", e[1] - 1))
            elif e[0] == "col" and e[1] is None and e[2].lower() in aliases:
                keys.append(("pos", aliases[e[2].lower()]))
            else:
                keys.append(("fn", comp.comp(e)))

        # rows: nested-loop joins, WHERE after all joins
        rows = [[]]
        for jt, on, t in joins:
            width = len(t.columns)
            nxt = []
            for left in rows:
                matched = False
                for r in t.rows:
                    cand = left + r
                    if on is None or truthy(on(cand)):
                        nxt.append(cand)
                        matched = True
                if jt == "left" and not matched:
                    nxt.append(left + [None] * width)
            rows = nxt
        if where is not None:
            rows = [r for r in rows if truthy(where(r))]

        if is_agg:
            if group_fs:
                groups = {}
                for r in rows:
                    groups.setdefault(tuple(f(r) for f in group_fs), []).append(r)
                units = list(groups.values())
            else:
                units = [rows]
            if having is not None:
                units = [g for g in units if truthy(having(g))]
        else:
            units = rows

        result = []
        for u in units:
            out = tuple(f(u) for f in outs)
            result.append((out, [out[k] if kind == "pos" else k(u) for kind, k in keys]))
        if s.distinct:
            seen, uniq = set(), []
            for out, ks in result:
                if out not in seen:
                    seen.add(out)
                    uniq.append((out, ks))
            result = uniq
        for ki in range(len(keys) - 1, -1, -1):
            col = [ks[ki] for _, ks in result if ks[ki] is not None]
            if any(is_num(v) for v in col) and any(type(v) is str for v in col):
                raise ExecutionError("cannot order by mixed numbers and text")
        for ki in range(len(keys) - 1, -1, -1):
            result.sort(key=lambda x, ki=ki: (0, 0) if x[1][ki] is None else (1, x[1][ki]),
                        reverse=s.order[ki][1])
        out_rows = [out for out, _ in result]
        if s.offset:
            out_rows = out_rows[s.offset:]
        if s.limit is not None:
            out_rows = out_rows[:s.limit]
        return out_rows, [name for _, name, _ in items]


def _require_str(sql):
    if not isinstance(sql, str):
        raise TypeError("SQL must be a str")
