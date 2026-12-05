"""The Database: statement execution, transactions and persistence hooks."""

import os

from . import storage
from .errors import ExecutionError
from .expr import Compiler, Scope, has_aggregate, truth
from .parser import (CreateTable, Delete, DropTable, Insert, Select, Txn, Update,
                     parse_all, parse_one)
from .schema import Column, Table, check_unique, store_value


def _no_scope_compiler():
    return Compiler(Scope())


class Database:
    """An in-memory SQL database, optionally backed by a file."""

    def __init__(self, path=None):
        self.path = None if path is None else os.fspath(path)
        self.columns = []
        self.in_transaction = False
        self._tx_snapshot = None
        self._tables = storage.load(self.path) if self.path is not None else {}

    # -- public API
    def execute(self, sql):
        """Run exactly one statement; returns the rows of a SELECT, else []."""
        _require_str(sql)
        return self._run(parse_one(sql))

    def executescript(self, sql):
        """Parse every statement first, then run them; returns the last result."""
        _require_str(sql)
        result = []
        for stmt in parse_all(sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._restore(self._tx_snapshot)
            self.in_transaction, self._tx_snapshot = False, None

    # -- snapshots (rows lists are never mutated in place, so references suffice)
    def _snapshot(self):
        return {k: (t, t.rows) for k, t in self._tables.items()}

    def _restore(self, snap):
        self._tables = {}
        for k, (t, rows) in snap.items():
            t.rows = rows
            self._tables[k] = t

    def _persist(self):
        if self.path is not None:
            storage.save(self.path, self._tables)

    # -- dispatch
    def _run(self, stmt):
        before = (self._snapshot(), self.in_transaction, self._tx_snapshot)
        try:
            result = self._dispatch(stmt)
            if not isinstance(stmt, Select) and not self.in_transaction and not (
                    isinstance(stmt, Txn) and stmt.kind == "COMMIT"):
                self._persist()
        except (OverflowError, RecursionError) as e:
            self._undo(before)
            raise ExecutionError(f"cannot evaluate: {type(e).__name__}") from None
        except BaseException:
            self._undo(before)
            raise
        if isinstance(stmt, Select):
            self.columns, rows = result
            return rows
        return []

    def _undo(self, before):
        snap, self.in_transaction, self._tx_snapshot = before
        self._restore(snap)

    def _dispatch(self, stmt):
        handler = {CreateTable: self._create, DropTable: self._drop, Insert: self._insert,
                   Update: self._update, Delete: self._delete, Select: self._select,
                   Txn: self._txn}[type(stmt)]
        return handler(stmt)

    def _table(self, name):
        try:
            return self._tables[name.lower()]
        except KeyError:
            raise ExecutionError(f"no such table: {name}") from None

    # -- transactions
    def _txn(self, s):
        if s.kind == "BEGIN":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._tx_snapshot, self.in_transaction = self._snapshot(), True
        elif not self.in_transaction:
            raise ExecutionError("no transaction is active")
        elif s.kind == "COMMIT":
            self._persist()
            self.in_transaction, self._tx_snapshot = False, None
        else:
            self._restore(self._tx_snapshot)
            self.in_transaction, self._tx_snapshot = False, None

    # -- DDL
    def _create(self, s):
        if s.name.lower() in self._tables:
            if s.if_not_exists:
                return
            raise ExecutionError(f"table already exists: {s.name}")
        seen = set()
        for c in s.columns:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
        if sum(c.primary_key for c in s.columns) > 1:
            raise ExecutionError(f"multiple primary keys for table {s.name}")
        cols = []
        for c in s.columns:
            col = Column(c.name, c.type, c.primary_key, c.not_null or c.primary_key,
                         c.unique or c.primary_key, c.default)
            probe = Column(col.name, col.type)  # DEFAULT only has to pass the type check
            col.default = store_value(Table(s.name, []), probe, c.default)
            cols.append(col)
        self._tables[s.name.lower()] = Table(s.name, cols)

    def _drop(self, s):
        if s.name.lower() not in self._tables:
            if s.if_exists:
                return
            raise ExecutionError(f"no such table: {s.name}")
        del self._tables[s.name.lower()]

    # -- DML
    def _insert(self, s):
        table = self._table(s.table)
        if s.columns is None:
            targets = list(range(len(table.columns)))
        else:
            targets, seen = [], set()
            for name in s.columns:
                if name.lower() not in table.index:
                    raise ExecutionError(f"no such column: {name}")
                if name.lower() in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(name.lower())
                targets.append(table.index[name.lower()])
        comp = _no_scope_compiler()
        compiled = [[comp.compile(e) for e in row] for row in s.rows]
        uniques = [i for i, c in enumerate(table.columns) if c.unique]
        existing = self._unique_index(table, uniques)
        added = {i: set() for i in uniques}
        new_rows = []
        for row in compiled:
            if len(row) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(row)}")
            given = {t: f(()) for t, f in zip(targets, row)}
            out = []
            for i, col in enumerate(table.columns):
                out.append(store_value(table, col, given[i] if i in given else col.default))
            for i in uniques:
                if out[i] is not None and (out[i] in existing[i] or out[i] in added[i]):
                    raise ExecutionError(f"UNIQUE constraint failed: {table.name}.{table.columns[i].name}")
            for i in uniques:
                if out[i] is not None:
                    added[i].add(out[i])
            new_rows.append(tuple(out))
        table.rows = table.rows + new_rows
        for i in uniques:
            existing[i] |= added[i]
        table.unique_cache = (table.rows, existing)

    @staticmethod
    def _unique_index(table, uniques):
        """Sets of existing non-NULL values per UNIQUE column, cached while ``rows`` is unchanged."""
        cache = getattr(table, "unique_cache", None)
        if cache is not None and cache[0] is table.rows:
            return cache[1]
        return {i: {r[i] for r in table.rows if r[i] is not None} for i in uniques}

    def _single_scope(self, table):
        return Scope([(table.name, table)])

    def _update(self, s):
        table = self._table(s.table)
        scope = self._single_scope(table)
        comp = Compiler(scope)
        targets, seen = [], set()
        for name, e in s.sets:
            if name.lower() not in table.index:
                raise ExecutionError(f"no such column: {name}")
            if name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(name.lower())
            targets.append((table.index[name.lower()], comp.compile(e)))
        where = comp.compile(s.where) if s.where is not None else None
        order = sorted(targets, key=lambda t: t[0])
        new_rows = []
        for row in table.rows:
            if where is not None and not truth(where(row)):
                new_rows.append(row)
                continue
            vals = {i: f(row) for i, f in targets}
            new = list(row)
            for i, _ in order:
                new[i] = store_value(table, table.columns[i], vals[i])
            new_rows.append(tuple(new))
        check_unique(table, new_rows)
        table.rows = new_rows

    def _delete(self, s):
        table = self._table(s.table)
        if s.where is None:
            table.rows = []
            return
        where = Compiler(self._single_scope(table)).compile(s.where)
        table.rows = [r for r in table.rows if not truth(where(r))]

    # -- SELECT
    def _select(self, s):
        tables = [(ref, self._table(ref.name)) for ref in s.tables]
        scope = Scope()
        names, ons = set(), []
        for n, (ref, table) in enumerate(tables):
            shown = ref.alias or ref.name
            if shown.lower() in names:
                raise ExecutionError(f"table name specified more than once: {shown}")
            names.add(shown.lower())
            scope.add(shown, table)
            ons.append(Compiler(Scope([(q, t) for q, t, _ in scope.sources])).compile(ref.on)
                       if n else None)
        items = self._expand_items(s, scope)
        is_agg = bool(s.group_by) or s.having is not None or any(
            has_aggregate(e) for e, _ in items) or any(
            has_aggregate(e) for e, _ in s.order_by)
        row_comp = Compiler(scope)
        if is_agg:
            group_cols = {scope.resolve(g[1], g[2]) for g in s.group_by if g[0] == "col"}
            comp = Compiler(scope, group_cols)
        else:
            comp = row_comp
        where = row_comp.compile(s.where) if s.where is not None else None
        group_fns = [row_comp.compile(g) for g in s.group_by]
        having = comp.compile(s.having) if s.having is not None else None
        out_fns = [comp.compile(e) for e, _ in items]
        order = self._compile_order(s, items, comp)
        names_out = [name for _, (name, _) in items]

        rows = self._join_rows(tables, ons)
        if where is not None:
            rows = [r for r in rows if truth(where(r))]
        if is_agg:
            if group_fns:
                groups = {}
                for r in rows:
                    groups.setdefault(tuple(f(r) for f in group_fns), []).append(r)
                envs = list(groups.values())
            else:
                envs = [rows]
            if having is not None:
                envs = [g for g in envs if truth(having(g))]
        else:
            envs = rows

        out = [(tuple(f(env) for f in out_fns), env) for env in envs]
        if s.distinct:
            seen, kept = set(), []
            for pair in out:
                if pair[0] not in seen:
                    seen.add(pair[0])
                    kept.append(pair)
            out = kept
        if order:
            out = self._sort(out, order)
        result = [o for o, _ in out]
        start = s.offset or 0
        if s.limit is not None:
            result = result[start:start + s.limit]
        else:
            result = result[start:]
        return names_out, result

    @staticmethod
    def _join_rows(tables, ons):
        if not tables:
            return [()]
        rows = list(tables[0][1].rows)
        for (ref, table), on in zip(tables[1:], ons[1:]):
            pad = (None,) * len(table.columns)
            joined = []
            for left in rows:
                matched = False
                for right in table.rows:
                    cand = left + right
                    if truth(on(cand)):
                        matched = True
                        joined.append(cand)
                if ref.left and not matched:
                    joined.append(left + pad)
            rows = joined
        return rows

    def _expand_items(self, s, scope):
        """Returns [(expr_node, (output_name, explicit_alias_or_None))]."""
        out = []
        for item in s.items:
            if item[0] == "expr":
                _, e, alias, text = item
                if alias is not None:
                    name = alias
                elif e[0] == "col" and "(" not in text:
                    name = scope.column_at(scope.resolve(e[1], e[2])).name
                else:
                    name = text
                out.append((e, (name, alias)))
                continue
            if not scope.sources:
                raise ExecutionError("no tables specified")
            matched = False
            for qual, table, off in scope.sources:
                if item[0] == "qstar" and qual != item[1].lower():
                    continue
                matched = True
                for j, col in enumerate(table.columns):
                    out.append((("idx", off + j), (col.name, None)))
            if not matched:
                raise ExecutionError(f"no such table: {item[1]}")
        return out

    def _compile_order(self, s, items, comp):
        order = []
        for e, desc in s.order_by:
            if e[0] == "lit" and type(e[1]) is int:
                if not 1 <= e[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                order.append((("out", e[1] - 1), desc))
                continue
            if e[0] == "col" and e[1] is None:
                hit = next((j for j, (_, (_, alias)) in enumerate(items)
                            if alias is not None and alias.lower() == e[2].lower()), None)
                if hit is not None:
                    order.append((("out", hit), desc))
                    continue
            order.append((("fn", comp.compile(e)), desc))
        return order

    @staticmethod
    def _sort(pairs, order):
        keyed = []
        for out, env in pairs:
            keyed.append((out, env, [out[k[1]] if k[0] == "out" else k[1](env) for k, _ in order]))
        for pos in range(len(order)):
            if len({isinstance(r[2][pos], str) for r in keyed if r[2][pos] is not None}) > 1:
                raise ExecutionError("ORDER BY key mixes TEXT and numbers")
        for pos in range(len(order) - 1, -1, -1):
            keyed.sort(key=lambda r, p=pos: (0, 0) if r[2][p] is None else (1, r[2][p]),
                       reverse=order[pos][1])
        return [(o, e) for o, e, _ in keyed]


def _require_str(sql):
    if not isinstance(sql, str):
        raise TypeError("SQL must be a str")
