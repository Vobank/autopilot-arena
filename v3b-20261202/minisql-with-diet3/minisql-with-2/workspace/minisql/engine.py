"""The Database class: statement execution, transactions and persistence."""

import os

from . import storage
from .errors import ExecutionError
from .expr import (bind, contains_aggregate, evaluate, keep, slots_outside_aggregates,
                   type_name)
from .parser import parse_one, parse_script
from .storage import Table, make_column


def coerce(col, value):
    """Type/NOT NULL check for storing ``value`` into ``col``; returns the stored value."""
    if value is None:
        if col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {{table}}.{col.name}")
        return None
    got = type_name(value)
    if col.type == "REAL" and got in ("INTEGER", "REAL"):
        return float(value)
    if got != col.type:
        raise ExecutionError(
            f"type mismatch for column {col.name}: expected {col.type}, got {got}")
    return value


def _unique_error(table, col):
    return ExecutionError(f"UNIQUE constraint failed: {table.name}.{col.name}")


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = None if path is None else os.fspath(path)
        self._tables = {}
        self._tx_snapshot = None
        if self._path is not None and os.path.exists(self._path):
            for t in storage.read_file(self._path):
                self._tables[t.name.lower()] = t

    # -- public API ----------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; returns the rows of a SELECT, else []."""
        _check_text(sql)
        return self._run(parse_one(sql))

    def executescript(self, sql):
        """Parse every statement, then run them in order; returns the last result."""
        _check_text(sql)
        result = []
        for stmt in parse_script(sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._rollback()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- state snapshots -----------------------------------------------
    def _snapshot(self):
        return {k: (t, t.rows) for k, t in self._tables.items()}

    def _restore(self, snap):
        self._tables = {k: t for k, (t, _) in snap.items()}
        for t, rows in snap.values():
            t.rows = rows

    def _rollback(self):
        self._restore(self._tx_snapshot)
        self._tx_snapshot = None
        self.in_transaction = False

    # -- dispatch ------------------------------------------------------
    def _run(self, stmt):
        kind = stmt.kind
        if kind == "select":
            try:
                rows, names = self._select(stmt)
            except (OverflowError, ValueError, RecursionError) as e:
                raise ExecutionError(str(e)) from e
            self.columns = names
            return rows
        if kind == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._tx_snapshot = self._snapshot()
            self.in_transaction = True
            return []
        if kind in ("commit", "rollback"):
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            if kind == "rollback":
                self._rollback()
                return []
            self._persist()
            self._tx_snapshot = None
            self.in_transaction = False
            return []
        before = self._snapshot()
        try:
            getattr(self, "_" + kind)(stmt)
            if not self.in_transaction:
                self._persist()
        except (OverflowError, ValueError, RecursionError) as e:
            self._restore(before)
            raise ExecutionError(str(e)) from e
        except BaseException:
            self._restore(before)
            raise
        return []

    def _persist(self):
        if self._path is not None:
            storage.write_file(self._path, self._tables.values())

    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- DDL -----------------------------------------------------------
    def _create(self, s):
        if s.name.lower() in self._tables:
            if s.if_not_exists:
                return
            raise ExecutionError(f"table already exists: {s.name}")
        cols, seen = [], set()
        for c in s.columns:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
            cols.append(make_column(c.name, c.type, c.primary_key, c.not_null, c.unique, c.default))
        if sum(c.primary_key for c in cols) > 1:
            raise ExecutionError(f"multiple primary keys for table {s.name}")
        for c in cols:
            if c.default is not None:
                coerce(c, c.default)
        self._tables[s.name.lower()] = Table(s.name, cols)

    def _drop(self, s):
        if s.name.lower() not in self._tables:
            if s.if_exists:
                return
            raise ExecutionError(f"no such table: {s.name}")
        del self._tables[s.name.lower()]

    # -- DML -----------------------------------------------------------
    @staticmethod
    def _store(table, col, value):
        try:
            return coerce(col, value)
        except ExecutionError as e:
            raise ExecutionError(str(e).replace("{table}", table.name)) from None

    def _insert(self, s):
        t = self._table(s.table)
        if s.columns is None:
            targets = list(range(len(t.columns)))
        else:
            targets, seen = [], set()
            for name in s.columns:
                if name.lower() not in t.index:
                    raise ExecutionError(f"no such column: {name}")
                if name.lower() in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(name.lower())
                targets.append(t.index[name.lower()])
        rows_exprs = [[bind(e, []) for e in row] for row in s.rows]
        unique_cols = [i for i, c in enumerate(t.columns) if c.unique]
        seen_values = {i: {r[i] for r in t.rows if r[i] is not None} for i in unique_cols}
        new_rows = []
        for exprs in rows_exprs:
            if len(exprs) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(exprs)}")
            values = [evaluate(e, ()) for e in exprs]
            row = [c.default for c in t.columns]
            for i, v in zip(targets, values):
                row[i] = v
            row = [self._store(t, c, v) for c, v in zip(t.columns, row)]
            for i in unique_cols:
                if row[i] is not None and row[i] in seen_values[i]:
                    raise _unique_error(t, t.columns[i])
            for i in unique_cols:
                if row[i] is not None:
                    seen_values[i].add(row[i])
            new_rows.append(tuple(row))
        t.rows = t.rows + new_rows

    def _scope_of(self, t):
        return [(t.name.lower(), c.name.lower(), c.name) for c in t.columns]

    def _update(self, s):
        t = self._table(s.table)
        scope = self._scope_of(t)
        targets, seen = [], set()
        for name, _ in s.sets:
            if name.lower() not in t.index:
                raise ExecutionError(f"no such column: {name}")
            if name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(name.lower())
            targets.append(t.index[name.lower()])
        exprs = [bind(e, scope) for _, e in s.sets]
        where = bind(s.where, scope) if s.where is not None else None
        new_rows = []
        for row in t.rows:
            if where is not None and not keep(evaluate(where, row)):
                new_rows.append(row)
                continue
            new = list(row)
            for i, e in zip(targets, exprs):
                new[i] = evaluate(e, row)
            for i in sorted(targets):
                new[i] = self._store(t, t.columns[i], new[i])
            new_rows.append(tuple(new))
        for i in sorted(targets):
            if t.columns[i].unique:
                values = [r[i] for r in new_rows if r[i] is not None]
                if len(set(values)) != len(values):
                    raise _unique_error(t, t.columns[i])
        t.rows = new_rows

    def _delete(self, s):
        t = self._table(s.table)
        if s.where is None:
            t.rows = []
            return
        where = bind(s.where, self._scope_of(t))
        t.rows = [r for r in t.rows if not keep(evaluate(where, r))]

    # -- SELECT --------------------------------------------------------
    def _select(self, s):
        sources, scope, offset = [], [], 0
        seen = set()
        for ref in s.tables:
            t = self._table(ref.name)
            qual = ref.alias or t.name
            if qual.lower() in seen:
                raise ExecutionError(f"table name specified more than once: {qual}")
            seen.add(qual.lower())
            scope.extend((qual.lower(), c.name.lower(), c.name) for c in t.columns)
            sources.append((ref, t, len(scope)))
        # Bind everything first so that name errors surface even for empty tables.
        on_bound = [bind(ref.on, scope[:end]) if ref.on is not None else None
                    for ref, _, end in sources]
        where = bind(s.where, scope) if s.where is not None else None
        group_by = [bind(g, scope) for g in s.group_by]
        out_exprs, names, aliases = self._select_items(s, scope, sources)
        is_agg = bool(s.group_by) or s.having is not None or any(
            contains_aggregate(x) for x in _raw_exprs(s))
        items = [bind(e, scope, True) for e in out_exprs]
        having = bind(s.having, scope, True) if s.having is not None else None
        orders = []
        for o in s.order_by:
            if o.position is not None:
                if not 1 <= o.position <= len(items):
                    raise ExecutionError(f"ORDER BY position {o.position} out of range")
                orders.append(("out", o.position - 1, o.desc))
            elif o.alias is not None and o.alias.lower() in aliases:
                orders.append(("out", aliases[o.alias.lower()], o.desc))
            else:
                orders.append(("expr", bind(o.expr, scope, True), o.desc))
        if is_agg:
            ok = set()
            for g in s.group_by:
                if g[0] == "col":
                    ok.add(bind(g, scope)[1])
            used = set()
            for e in items + ([having] if having else []) + [o[1] for o in orders if o[0] == "expr"]:
                slots_outside_aggregates(e, used)
            if used - ok:
                bad = scope[min(used - ok)]
                raise ExecutionError(f"column must appear in GROUP BY: {bad[2]}")
        elif having is not None:
            raise AssertionError

        rows = self._join(sources, on_bound)
        if where is not None:
            rows = [r for r in rows if keep(evaluate(where, r))]
        if is_agg:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(evaluate(g, r) for g in group_by), []).append(r)
            if not s.group_by and not groups:
                groups[()] = []
            width = len(scope)
            units = []
            for grp in groups.values():
                rep = grp[0] if grp else (None,) * width
                if having is None or keep(evaluate(having, rep, grp)):
                    units.append((rep, grp))
        else:
            units = [(r, None) for r in rows]

        produced = []
        for rep, grp in units:
            out = tuple(evaluate(e, rep, grp) for e in items)
            produced.append((out, rep, grp))
        if s.distinct:
            seen_rows, unique = set(), []
            for p in produced:
                if p[0] not in seen_rows:
                    seen_rows.add(p[0])
                    unique.append(p)
            produced = unique
        if orders:
            produced = self._sort(produced, orders)
        result = [p[0] for p in produced]
        start = s.offset or 0
        if s.limit is not None:
            result = result[start:start + s.limit]
        else:
            result = result[start:]
        return result, names

    def _select_items(self, s, scope, sources):
        exprs, names, aliases = [], [], {}
        for item in s.items:
            if item.star:
                if not s.tables:
                    raise ExecutionError("no tables specified")
                found = False
                for i, (q, _, declared) in enumerate(scope):
                    if item.qualifier is None or q == item.qualifier.lower():
                        found = True
                        exprs.append(("col", q, declared))
                        names.append(declared)
                if not found:
                    raise ExecutionError(f"no such table: {item.qualifier}")
                continue
            if item.alias is not None:
                aliases.setdefault(item.alias.lower(), len(exprs))
                names.append(item.alias)
            elif item.expr[0] == "col":
                names.append(scope[_resolve(scope, item.expr)][2])
            else:
                names.append(item.text)
            exprs.append(item.expr)
        return exprs, names, aliases

    def _join(self, sources, on_bound):
        if not sources:
            return [()]
        rows = [tuple(r) for r in sources[0][1].rows]
        for (ref, t, _), on in zip(sources[1:], on_bound[1:]):
            nulls = (None,) * len(t.columns)
            joined = []
            for left in rows:
                matched = False
                for right in t.rows:
                    row = left + right
                    if keep(evaluate(on, row)):
                        joined.append(row)
                        matched = True
                if not matched and ref.left:
                    joined.append(left + nulls)
            rows = joined
        return rows

    @staticmethod
    def _sort(produced, orders):
        keys = []
        for p in produced:
            keys.append([p[0][o[1]] if o[0] == "out" else evaluate(o[1], p[1], p[2])
                         for o in orders])
        for pos in range(len(orders)):
            vals = [k[pos] for k in keys if k[pos] is not None]
            if not (all(isinstance(v, (int, float)) for v in vals)
                    or all(isinstance(v, str) for v in vals)):
                raise ExecutionError("cannot order mixed numbers and text")
        idx = list(range(len(produced)))
        for pos in reversed(range(len(orders))):
            idx.sort(key=lambda i: (keys[i][pos] is not None, keys[i][pos] or 0)
                     if not isinstance(keys[i][pos], str) else (True, keys[i][pos]),
                     reverse=orders[pos][2])
        return [produced[i] for i in idx]


def _resolve(scope, col_node):
    from .expr import resolve_column
    return resolve_column(scope, col_node[1], col_node[2])


def _raw_exprs(s):
    for item in s.items:
        if not item.star:
            yield item.expr
    for o in s.order_by:
        yield o.expr


def _check_text(sql):
    if not isinstance(sql, str):
        raise TypeError("sql must be a str")
