"""Statement execution: the Database class.

Tables are immutable values; every statement builds a new ``{key: Table}``
mapping and swaps it in only on success, which makes statements atomic and
transactions a matter of keeping the mapping from BEGIN.
"""
import os

from . import storage
from .errors import ExecutionError
from .expr import (Column, Compiler, Scope, Table, compare, contains_aggregate, isnum,
                   kind_name, truthy)
from .parser import parse_script


def check_store(table, col, v):
    """Type and NOT NULL check for storing ``v`` into ``col``; returns the stored value."""
    if v is not None:
        if col.type == "INTEGER" and type(v) is not int \
                or col.type == "TEXT" and type(v) is not str \
                or col.type == "REAL" and not isnum(v):
            raise ExecutionError(
                f"type mismatch for column {col.name}: expected {col.type}, got {kind_name(v)}")
        return float(v) if col.type == "REAL" else v
    if col.not_null:
        raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
    return None


def _unique_error(table, col):
    return ExecutionError(f"UNIQUE constraint failed: {table.name}.{col.name}")


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self.path = os.fspath(path) if path is not None else None
        self._snapshot = None
        self.tables = storage.load(self.path) if self.path is not None else {}

    # -- public API ----------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; returns its rows (SELECT) or ``[]``."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        return self._run(parse_script(sql, single=True)[0])

    def executescript(self, sql):
        """Parse every statement, then run them in order; returns the last result."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        result = []
        for stmt in parse_script(sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._rollback()

    # -- dispatch --------------------------------------------------------
    def _run(self, st):
        try:
            return getattr(self, "_do_" + st.kind)(st)
        except ExecutionError:
            raise
        except (ArithmeticError, ValueError, RecursionError) as e:
            raise ExecutionError(f"{type(e).__name__}: {e}") from None

    def _apply(self, new_tables):
        """Swap in ``new_tables`` and persist (outside a transaction), undoing on failure."""
        old = self.tables
        self.tables = new_tables
        if not self.in_transaction and self.path is not None:
            try:
                storage.save(new_tables, self.path)
            except ExecutionError:
                self.tables = old
                raise
        return []

    def _table(self, name):
        t = self.tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- transactions ----------------------------------------------------
    def _do_begin(self, st):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._snapshot = self.tables
        self.in_transaction = True
        return []

    def _do_commit(self, st):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        if self.path is not None:
            storage.save(self.tables, self.path)
        self._snapshot = None
        self.in_transaction = False
        return []

    def _do_rollback(self, st):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._rollback()
        return []

    def _rollback(self):
        self.tables = self._snapshot
        self._snapshot = None
        self.in_transaction = False

    # -- DDL ---------------------------------------------------------------
    def _do_create(self, st):
        key = st.name.lower()
        if key in self.tables:
            if st.if_not_exists:
                return []
            raise ExecutionError(f"table already exists: {st.name}")
        cols, seen, pks = [], set(), 0
        for c in st.columns:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
            if c.primary_key:
                pks += 1
                if pks > 1:
                    raise ExecutionError(f"multiple primary keys for table {st.name}")
            cols.append(Column(c.name, c.type, c.primary_key, c.not_null, c.unique))
        table = Table(st.name, cols, [])
        for col, c in zip(cols, st.columns):
            if c.has_default:
                col.default = check_store(table, col, c.default)
        return self._apply({**self.tables, key: table})

    def _do_drop(self, st):
        key = st.name.lower()
        if key not in self.tables:
            if st.if_exists:
                return []
            raise ExecutionError(f"no such table: {st.name}")
        return self._apply({k: t for k, t in self.tables.items() if k != key})

    # -- DML ---------------------------------------------------------------
    @staticmethod
    def _unique_sets(table, rows):
        return {i: {r[i] for r in rows if r[i] is not None}
                for i, c in enumerate(table.columns) if c.unique}

    def _do_insert(self, st):
        table = self._table(st.table)
        if st.columns is None:
            targets = list(range(len(table.columns)))
        else:
            targets, seen = [], set()
            for name in st.columns:
                if name.lower() not in table.index:
                    raise ExecutionError(f"no such column: {name}")
                if name.lower() in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(name.lower())
                targets.append(table.index[name.lower()])
        comp = Compiler(Scope())
        value_fns = [[comp.compile(e) for e in row] for row in st.rows]
        rows = list(table.rows)
        seen = self._unique_sets(table, rows)
        for fns in value_fns:
            if len(fns) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(fns)}")
            given = {t: f(()) for t, f in zip(targets, fns)}
            row = [check_store(table, c, given[i] if i in given else c.default)
                   for i, c in enumerate(table.columns)]
            for i, s in seen.items():
                if row[i] is not None and row[i] in s:
                    raise _unique_error(table, table.columns[i])
            for i, s in seen.items():
                if row[i] is not None:
                    s.add(row[i])
            rows.append(tuple(row))
        return self._apply({**self.tables, st.table.lower(): table.with_rows(rows)})

    def _single_scope(self, table):
        scope = Scope()
        scope.add(table.name, table)
        return scope

    def _do_update(self, st):
        table = self._table(st.table)
        scope = self._single_scope(table)
        targets, seen = [], set()
        for name, _ in st.sets:
            if name.lower() not in table.index:
                raise ExecutionError(f"no such column: {name}")
            if name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(name.lower())
            targets.append(table.index[name.lower()])
        comp = Compiler(scope)
        fns = [comp.compile(e) for _, e in st.sets]
        where = comp.compile(st.where) if st.where is not None else None
        order = sorted(range(len(targets)), key=lambda k: targets[k])
        rows = []
        for row in table.rows:
            if where is None or truthy(where(row)):
                vals = [f(row) for f in fns]
                new = list(row)
                for k in order:
                    col = table.columns[targets[k]]
                    new[targets[k]] = check_store(table, col, vals[k])
                row = tuple(new)
            rows.append(row)
        for i in sorted(targets):
            col = table.columns[i]
            if col.unique:
                s = set()
                for r in rows:
                    if r[i] is not None:
                        if r[i] in s:
                            raise _unique_error(table, col)
                        s.add(r[i])
        return self._apply({**self.tables, st.table.lower(): table.with_rows(rows)})

    def _do_delete(self, st):
        table = self._table(st.table)
        where = None
        if st.where is not None:
            where = Compiler(self._single_scope(table)).compile(st.where)
        rows = [r for r in table.rows if where is not None and not truthy(where(r))]
        return self._apply({**self.tables, st.table.lower(): table.with_rows(rows)})

    # -- SELECT ------------------------------------------------------------
    def _from_clause(self, st):
        """Resolve FROM tables into a scope and compiled ON conditions."""
        scope, ons = Scope(), []
        names = set()
        for n, (name, alias) in enumerate(st.tables):
            table = self._table(name)
            qualifier = alias or name
            if qualifier.lower() in names:
                raise ExecutionError(f"table name specified more than once: {qualifier}")
            names.add(qualifier.lower())
            scope.add(qualifier, table)
            if n:
                left, on = st.joins[n - 1]
                ons.append((left, Compiler(scope).compile(on), len(table.columns), table))
        return scope, ons

    def _expand_items(self, st, scope):
        """Return [(name, node, explicit_alias_or_None)] with ``*`` expanded."""
        out = []
        for item in st.items:
            if item.star:
                entries = scope.entries
                if item.qualifier is not None:
                    e = scope.entry(item.qualifier)
                    if e is None:
                        raise ExecutionError(f"no such table: {item.qualifier}")
                    entries = [e]
                elif not entries:
                    raise ExecutionError("no tables specified")
                for _, table, off in entries:
                    for i, c in enumerate(table.columns):
                        out.append((c.name, ("colidx", off + i, c.name), None))
                continue
            node = item.node
            if item.alias is not None:
                name = item.alias
            elif node[0] == "col":
                name = scope.column(scope.resolve(node[1], node[2], node[3])).name
            else:
                name = item.text
            out.append((name, node, item.alias))
        return out

    def _do_select(self, st):
        scope, ons = self._from_clause(st)
        items = self._expand_items(st, scope)
        is_agg = bool(st.group or st.having is not None
                      or any(contains_aggregate(n) for _, n, _ in items)
                      or any(contains_aggregate(e) for e, _ in st.order))
        row_comp = Compiler(scope)
        where = row_comp.compile(st.where) if st.where is not None else None
        group_fns = [row_comp.compile(g) for g in st.group]
        if is_agg:
            group_idx = frozenset(scope.resolve(g[1], g[2], g[3])
                                  for g in st.group if g[0] == "col")
            comp = Compiler(scope, "agg", group_idx)
        else:
            comp = row_comp
        having = comp.compile(st.having) if st.having is not None else None
        out_fns = [comp.compile(n) for _, n, _ in items]
        order = []
        for e, desc in st.order:
            if e[0] == "lit" and type(e[1]) is int:
                if not 1 <= e[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                order.append((e[1] - 1, None, desc))
                continue
            if e[0] == "col" and e[1] is None:
                pos = next((i for i, (_, _, a) in enumerate(items)
                            if a is not None and a.lower() == e[2].lower()), None)
                if pos is not None:
                    order.append((pos, None, desc))
                    continue
            order.append((None, comp.compile(e), desc))

        rows = self._join_rows(scope, ons)
        if where is not None:
            rows = [r for r in rows if truthy(where(r))]
        if is_agg:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(f(r) for f in group_fns), []).append(r)
            if not st.group:
                groups = {(): rows}
            envs = [(g, g[0] if g else None) for g in groups.values()]
            if having is not None:
                envs = [e for e in envs if truthy(having(e))]
        else:
            envs = rows
        pairs = [(tuple(f(env) for f in out_fns), env) for env in envs]
        if st.distinct:
            seen, uniq = set(), []
            for p in pairs:
                if p[0] not in seen:
                    seen.add(p[0])
                    uniq.append(p)
            pairs = uniq
        for pos, fn, desc in reversed(order):
            keys = [p[0][pos] if fn is None else fn(p[1]) for p in pairs]
            kinds = {type(k) is str for k in keys if k is not None}
            if len(kinds) > 1:
                raise ExecutionError("cannot compare numbers with text in ORDER BY")
            idx = sorted(range(len(pairs)),
                         key=lambda i: (0, 0) if keys[i] is None else (1, keys[i]),
                         reverse=desc)
            pairs = [pairs[i] for i in idx]
        result = [p[0] for p in pairs]
        if st.offset:
            result = result[st.offset:]
        if st.limit is not None:
            result = result[:st.limit]
        self.columns = [name for name, _, _ in items]
        return result

    @staticmethod
    def _join_rows(scope, ons):
        if not scope.entries:
            return [()]
        rows = list(scope.entries[0][1].rows)
        for left, on, width, table in ons:
            joined = []
            for l in rows:
                matched = False
                for r in table.rows:
                    combined = l + r
                    if truthy(on(combined)):
                        joined.append(combined)
                        matched = True
                if left and not matched:
                    joined.append(l + (None,) * width)
            rows = joined
        return rows
