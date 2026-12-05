"""The Database: statement execution, transactions and persistence."""

import contextlib
import os
import sys

from . import parser as P
from .errors import ExecutionError
from .expr import Compiler, has_aggregate, is_true
from .parser import parse_script, parse_single
from .storage import Column, Table, coerce, read_file, write_file


_RECURSION_LIMIT = 8000


class Scope:
    """Name resolution over the tables of a FROM clause (flat row layout)."""

    def __init__(self, sources):
        self.sources = []  # (qualifier, table, offset)
        seen = set()
        offset = 0
        for qual, table in sources:
            if qual.lower() in seen:
                raise ExecutionError(f"table name used more than once: {qual}")
            seen.add(qual.lower())
            self.sources.append((qual, table, offset))
            offset += len(table.columns)
        self.width = offset

    def prefix(self, n):
        return Scope([(q, t) for q, t, _ in self.sources[:n]])

    def resolve(self, qual, name):
        """Return (flat index, Column) or raise no such column / ambiguous."""
        key = name.lower()
        if qual is None:
            hits = [(off + t.index[key], t.columns[t.index[key]])
                    for _, t, off in self.sources if key in t.index]
            label = name
        else:
            hits = [(off + t.index[key], t.columns[t.index[key]])
                    for q, t, off in self.sources if q.lower() == qual.lower() and key in t.index]
            label = f"{qual}.{name}"
        if not hits:
            raise ExecutionError(f"no such column: {label}")
        if len(hits) > 1:
            raise ExecutionError(f"ambiguous column name: {label}")
        return hits[0]


class Database:
    """An in-memory SQL database with optional file persistence."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = path
        self._catalog = {}
        self._saved = None
        if path is not None:
            try:
                self._path = path = os.fspath(path)
            except TypeError as e:
                raise ExecutionError(f"invalid database path: {path!r}") from e
            if not isinstance(path, str) or not path or "\0" in path:
                raise ExecutionError(f"invalid database path: {path!r}")
            self._catalog = read_file(path)

    # -- public API ------------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; return its rows (SELECT) or []."""
        _check_text(sql)
        return self._run(_guard(parse_single, sql))

    def executescript(self, sql):
        """Parse all statements, then run them; return the last result."""
        _check_text(sql)
        result = []
        for stmt in _guard(parse_script, sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._catalog = self._saved
            self._saved = None
            self.in_transaction = False

    # -- dispatch ----------------------------------------------------------
    def _run(self, stmt):
        try:
            with _deep_recursion():
                return self._dispatch(stmt)
        except (OverflowError, RecursionError) as e:
            raise ExecutionError(f"evaluation failed (expression too complex?): {e}") from e

    def _dispatch(self, stmt):
        if isinstance(stmt, P.Select):
            rows, names = self._select(stmt)
            self.columns = names
            return rows
        if isinstance(stmt, P.Txn):
            return self._txn(stmt.kind)
        before = self._catalog
        handler = {P.Create: self._create, P.Drop: self._drop, P.Insert: self._insert,
                   P.Update: self._update, P.Delete: self._delete}[type(stmt)]
        self._catalog = handler(stmt)
        if not self.in_transaction:
            self._persist(before)
        return []

    def _persist(self, before):
        if self._path is None:
            return
        try:
            write_file(self._path, self._catalog)
        except Exception:
            self._catalog = before
            raise

    def _txn(self, kind):
        if kind == "BEGIN":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._saved = self._catalog
            self.in_transaction = True
        elif not self.in_transaction:
            raise ExecutionError("no transaction is active")
        elif kind == "COMMIT":
            if self._path is not None:
                write_file(self._path, self._catalog)  # failure leaves it open
            self._saved = None
            self.in_transaction = False
        else:
            self.close()
        return []

    # -- helpers -----------------------------------------------------------
    def _table(self, name):
        t = self._catalog.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- DDL ---------------------------------------------------------------
    def _create(self, s):
        key = s.name.lower()
        if key in self._catalog:
            if s.if_not_exists:
                return self._catalog
            raise ExecutionError(f"table already exists: {s.name}")
        if sum(c.primary_key for c in s.columns) > 1:
            raise ExecutionError(f"multiple primary keys for table {s.name}")
        cols, seen = [], set()
        for c in s.columns:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
            col = Column(c.name, c.type, c.primary_key, c.not_null or c.primary_key,
                         c.unique or c.primary_key, None)
            if c.default is not None:
                col = col._replace(default=(coerce(col, c.default[0]),))
            cols.append(col)
        cat = dict(self._catalog)
        cat[key] = Table(s.name, cols)
        return cat

    def _drop(self, s):
        key = s.name.lower()
        if key not in self._catalog:
            if s.if_exists:
                return self._catalog
            raise ExecutionError(f"no such table: {s.name}")
        cat = dict(self._catalog)
        del cat[key]
        return cat

    # -- DML ---------------------------------------------------------------
    def _insert(self, s):
        table = self._table(s.table)
        if s.columns is None:
            targets = list(range(len(table.columns)))
        else:
            targets, seen = [], set()
            for name in s.columns:
                if name.lower() in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(name.lower())
                if name.lower() not in table.index:
                    raise ExecutionError(f"no such column: {name}")
                targets.append(table.index[name.lower()])
        comp = Compiler(Scope([]))
        compiled = [[comp.comp(e) for e in row] for row in s.rows]
        uniq = [i for i, c in enumerate(table.columns) if c.unique]
        seen_vals = {i: {r[i] for r in table.rows if r[i] is not None} for i in uniq}
        rows = list(table.rows)
        for row in compiled:
            if len(row) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(row)}")
            given = {t: f([]) for t, f in zip(targets, row)}
            new = []
            for i, col in enumerate(table.columns):
                if i in given:
                    v = given[i]
                else:
                    v = col.default[0] if col.default is not None else None
                new.append(coerce(col, v, table.name))
            for i in uniq:
                if new[i] is not None and new[i] in seen_vals[i]:
                    raise ExecutionError(
                        f"UNIQUE constraint failed: {table.name}.{table.columns[i].name}")
            for i in uniq:
                if new[i] is not None:
                    seen_vals[i].add(new[i])
            rows.append(new)
        cat = dict(self._catalog)
        cat[s.table.lower()] = table.with_rows(rows)
        return cat

    def _update(self, s):
        table = self._table(s.table)
        scope = Scope([(table.name, table)])
        comp = Compiler(scope)
        where = comp.comp(s.where) if s.where is not None else None
        sets, seen = [], set()
        for name, e in s.sets:
            if name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(name.lower())
            if name.lower() not in table.index:
                raise ExecutionError(f"no such column: {name}")
            sets.append((table.index[name.lower()], comp.comp(e)))
        sets.sort(key=lambda p: p[0])
        rows = []
        for row in table.rows:
            if where is not None and not is_true(where(row)):
                rows.append(row)
                continue
            new = list(row)
            values = [(i, f(row)) for i, f in sets]
            for i, v in values:
                new[i] = coerce(table.columns[i], v, table.name)
            rows.append(new)
        for i, col in enumerate(table.columns):
            if col.unique:
                seen_vals = set()
                for r in rows:
                    if r[i] is None:
                        continue
                    if r[i] in seen_vals:
                        raise ExecutionError(
                            f"UNIQUE constraint failed: {table.name}.{col.name}")
                    seen_vals.add(r[i])
        cat = dict(self._catalog)
        cat[s.table.lower()] = table.with_rows(rows)
        return cat

    def _delete(self, s):
        table = self._table(s.table)
        where = None
        if s.where is not None:
            where = Compiler(Scope([(table.name, table)])).comp(s.where)
        rows = [] if where is None else [r for r in table.rows if not is_true(where(r))]
        cat = dict(self._catalog)
        cat[s.table.lower()] = table.with_rows(rows)
        return cat

    # -- SELECT ------------------------------------------------------------
    def _select(self, s):
        sources = []
        if s.table is not None:
            sources.append((s.alias or s.table, self._table(s.table)))
            for j in s.joins:
                sources.append((j.alias or j.table, self._table(j.table)))
        scope = Scope(sources)
        row_comp = Compiler(scope)

        # ON clauses are resolved up front, joins run after all names resolve
        ons = [Compiler(scope.prefix(n + 1)).comp(j.on) for n, j in enumerate(s.joins, start=1)]

        where = row_comp.comp(s.where) if s.where is not None else None
        group_by = [row_comp.comp(e) for e in s.group]

        # output items: (name, ast or flat index, source text)
        items = []
        for it in s.items:
            if it[0] == "star":
                if not sources:
                    raise ExecutionError("no tables specified")
                matched = [(q, t, off) for q, t, off in scope.sources
                           if it[1] is None or q.lower() == it[1].lower()]
                if not matched:
                    raise ExecutionError(f"no such table: {it[1]}")
                for _, t, off in matched:
                    for k, c in enumerate(t.columns):
                        items.append((c.name, ("idx", off + k), None))
            else:
                _, e, alias, src = it
                if alias is not None:
                    name = alias
                elif e[0] == "col":
                    name = scope.resolve(e[1], e[2])[1].name
                else:
                    name = src
                items.append((name, e, alias))

        is_agg = bool(s.group) or s.having is not None or any(
            has_aggregate(e) for _, e, _ in items) or any(has_aggregate(e) for e, _ in s.order)
        if is_agg:
            gcols = {scope.resolve(e[1], e[2])[0] for e in s.group if e[0] == "col"}
            comp = Compiler(scope, group=True, gcols=gcols)
        else:
            comp = row_comp

        def compile_item(e):
            if e[0] == "idx":
                idx = e[1]
                if is_agg:
                    if idx not in comp.gcols:
                        raise ExecutionError("column must appear in GROUP BY")
                    return lambda g: g[0][idx]
                return lambda r: r[idx]
            return comp.comp(e)

        outputs = [compile_item(e) for _, e, _ in items]
        having = comp.comp(s.having) if s.having is not None else None

        # ORDER BY: (kind, payload, desc)
        order = []
        for e, desc in s.order:
            if e[0] == "lit" and isinstance(e[1], int) and not isinstance(e[1], bool):
                if not 1 <= e[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                order.append((e[1] - 1, None, desc))
                continue
            if e[0] == "col" and e[1] is None:
                pos = next((k for k, (_, _, a) in enumerate(items)
                            if a is not None and a.lower() == e[2].lower()), None)
                if pos is not None:
                    order.append((pos, None, desc))
                    continue
            order.append((None, comp.comp(e), desc))

        # execute
        # joins
        rows = [[]]
        if sources:
            rows = list(sources[0][1].rows)
        for n, j in enumerate(s.joins, start=1):
            on = ons[n - 1]
            right = sources[n][1]
            nulls = [None] * len(right.columns)
            joined = []
            for left in rows:
                matched = False
                for r in right.rows:
                    combo = left + r
                    if is_true(on(combo)):
                        joined.append(combo)
                        matched = True
                if not matched and j.left:
                    joined.append(left + nulls)
            rows = joined

        if where is not None:
            rows = [r for r in rows if is_true(where(r))]
        if is_agg:
            if group_by:
                groups = {}
                for r in rows:
                    groups.setdefault(tuple(f(r) for f in group_by), []).append(r)
                units = list(groups.values())
            else:
                units = [rows]
            if having is not None:
                units = [g for g in units if is_true(having(g))]
        else:
            units = rows
        produced = [(tuple(f(u) for f in outputs), u) for u in units]
        if s.distinct:
            seen, kept = set(), []
            for out, u in produced:
                if out not in seen:
                    seen.add(out)
                    kept.append((out, u))
            produced = kept
        if order:
            columns = []
            for pos, f, desc in order:
                if pos is not None:
                    vals = [out[pos] for out, _ in produced]
                else:
                    vals = [f(u) for _, u in produced]
                kinds = {isinstance(v, str) for v in vals if v is not None}
                if len(kinds) > 1:
                    raise ExecutionError("cannot order numbers and text together")
                columns.append(vals)
            idx = list(range(len(produced)))
            for k in range(len(order) - 1, -1, -1):
                vals = columns[k]
                idx.sort(key=lambda i: (0,) if vals[i] is None else (1, vals[i]),
                         reverse=order[k][2])
            produced = [produced[i] for i in idx]
        result = [out for out, _ in produced]
        if s.offset:
            result = result[s.offset:]
        if s.limit is not None:
            result = result[:s.limit]
        return result, [n for n, _, _ in items]


@contextlib.contextmanager
def _deep_recursion():
    """Temporarily allow long operator chains (the AST is left-nested)."""
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, _RECURSION_LIMIT))
    try:
        yield
    finally:
        sys.setrecursionlimit(old)


def _guard(parse, sql):
    try:
        with _deep_recursion():
            return parse(sql)
    except RecursionError as e:
        raise ExecutionError("statement is nested too deeply") from e


def _check_text(sql):
    if not isinstance(sql, str):
        raise TypeError(f"SQL must be str, not {type(sql).__name__}")
