"""The Database: statement execution, transactions and persistence."""

import os

from . import parser as P
from .errors import ExecutionError, SQLError
from .expr import Resolver, check_grouped, evaluate, truth
from .storage import (Column, Table, check_row, check_unique, coerce, read_file,
                      unique_error, write_file)


class Database:
    """An in-memory SQL database, optionally backed by a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = None if path is None else os.fspath(path)
        self._snapshot = None
        self._tables = {}
        if self._path is not None:
            self._tables = read_file(self._path)

    # -- public API ----------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; return its rows (SELECT) or []."""
        _require_str(sql)
        return self._run(_parse(P.parse_one, sql))

    def executescript(self, sql):
        """Parse all statements, run them in order, return the last result."""
        _require_str(sql)
        result = []
        for stmt in _parse(P.parse_script, sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back any open transaction."""
        if self.in_transaction:
            self._tables = self._snapshot
            self._snapshot = None
            self.in_transaction = False

    # -- dispatch ------------------------------------------------------
    def _run(self, stmt):
        try:
            if isinstance(stmt, P.Select):
                rows, names = self._select(stmt)
                self.columns = names
                return rows
            if isinstance(stmt, P.Txn):
                self._transaction(stmt.action)
                return []
            before = self._tables
            handler = {P.Insert: self._insert, P.Update: self._update, P.Delete: self._delete,
                       P.Create: self._create, P.Drop: self._drop}[type(stmt)]
            self._tables = handler(stmt)
            if not self.in_transaction:
                try:
                    self._persist()
                except ExecutionError:
                    self._tables = before
                    raise
            return []
        except (SQLError, ExecutionError):
            raise
        except (ArithmeticError, RecursionError, ValueError) as e:
            raise ExecutionError(f"evaluation failed: {e}") from e

    def _persist(self):
        if self._path is not None:
            write_file(self._path, self._tables)

    def _transaction(self, action):
        if action == "BEGIN":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._snapshot = self._tables
            self.in_transaction = True
            return
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        if action == "COMMIT":
            self._persist()
        else:
            self._tables = self._snapshot
        self._snapshot = None
        self.in_transaction = False

    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- DDL -----------------------------------------------------------
    def _create(self, s):
        if s.name.lower() in self._tables:
            if s.if_not_exists:
                return self._tables
            raise ExecutionError(f"table already exists: {s.name}")
        cols, seen = [], set()
        for d in s.columns:
            if d.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {d.name}")
            seen.add(d.name.lower())
            col = Column(d.name, d.type, d.primary_key, d.not_null or d.primary_key,
                         d.unique or d.primary_key, d.default)
            cols.append(col._replace(default=coerce(col, d.default)))
        if sum(c.primary_key for c in cols) > 1:
            raise ExecutionError(f"multiple primary keys for table {s.name}")
        tables = dict(self._tables)
        tables[s.name.lower()] = Table(s.name, cols)
        return tables

    def _drop(self, s):
        if s.name.lower() not in self._tables:
            if s.if_exists:
                return self._tables
            raise ExecutionError(f"no such table: {s.name}")
        tables = dict(self._tables)
        del tables[s.name.lower()]
        return tables

    # -- DML -----------------------------------------------------------
    @staticmethod
    def _scope(table, qualifier=None):
        q = (qualifier or table.name).lower()
        return [(q, c.name, i) for i, c in enumerate(table.columns)]

    @staticmethod
    def _column_indexes(table, names):
        idxs = []
        for n in names:
            i = table.index.get(n.lower())
            if i is None:
                raise ExecutionError(f"no such column: {n}")
            if i in idxs:
                raise ExecutionError(f"duplicate column name: {n}")
            idxs.append(i)
        return idxs

    def _insert(self, s):
        t = self._table(s.table)
        idxs = (self._column_indexes(t, s.columns) if s.columns is not None
                else list(range(len(t.columns))))
        resolver = Resolver([])
        exprs = [[resolver.resolve(e) for e in row] for row in s.rows]
        seen = {i: {r[i] for r in t.rows if r[i] is not None}
                for i, c in enumerate(t.columns) if c.unique or c.primary_key}
        rows = list(t.rows)
        for row in exprs:
            if len(row) != len(idxs):
                raise ExecutionError(f"expected {len(idxs)} values, got {len(row)}")
            values = [c.default for c in t.columns]
            for i, e in zip(idxs, row):
                values[i] = evaluate(e, ())
            new = check_row(t, values)
            for i, vals in seen.items():
                if new[i] is not None and new[i] in vals:
                    raise unique_error(t, t.columns[i])
            for i, vals in seen.items():
                if new[i] is not None:
                    vals.add(new[i])
            rows.append(new)
        tables = dict(self._tables)
        tables[t.name.lower()] = t.with_rows(rows)
        return tables

    def _update(self, s):
        t = self._table(s.table)
        idxs = self._column_indexes(t, [c for c, _ in s.sets])
        resolver = Resolver(self._scope(t))
        sets = [resolver.resolve(e) for _, e in s.sets]
        where = resolver.resolve(s.where) if s.where is not None else None
        rows = []
        for r in t.rows:
            if where is None or truth(evaluate(where, r)):
                values = list(r)
                for i, e in zip(idxs, sets):
                    values[i] = evaluate(e, r)
                r = check_row(t, values)
            rows.append(r)
        check_unique(t, rows)
        tables = dict(self._tables)
        tables[t.name.lower()] = t.with_rows(rows)
        return tables

    def _delete(self, s):
        t = self._table(s.table)
        where = Resolver(self._scope(t)).resolve(s.where) if s.where is not None else None
        rows = [r for r in t.rows if where is not None and not truth(evaluate(where, r))]
        tables = dict(self._tables)
        tables[t.name.lower()] = t.with_rows(rows)
        return tables

    # -- SELECT --------------------------------------------------------
    def _select(self, s):
        scope, sources, rows = [], [], [()]
        if s.table is not None:
            refs = [s.table] + [j.table for j in s.joins]
            tables = [self._table(r.name) for r in refs]
            quals = [(r.alias or r.name).lower() for r in refs]
            if len(set(quals)) != len(quals):
                raise ExecutionError("table name specified more than once in FROM")
            offset = 0
            for k, (t, q) in enumerate(zip(tables, quals)):
                scope.extend((q, c.name, offset + i) for i, c in enumerate(t.columns))
                sources.append((q, t, offset))
                offset += len(t.columns)
                if k == 0:
                    rows = list(t.rows)
                else:
                    join = s.joins[k - 1]
                    on = Resolver(list(scope)).resolve(join.on)
                    rows = self._join(rows, t, on, join.left)
            width = offset
        else:
            width = 0
        resolver = Resolver(scope)

        # select list
        outputs = []  # (resolved node, column name, explicit alias or None)
        for item in s.items:
            if item.star:
                if item.qualifier is not None:
                    chosen = [src for src in sources if src[0] == item.qualifier.lower()]
                    if not chosen:
                        raise ExecutionError(f"no such table: {item.qualifier}")
                else:
                    chosen = sources
                    if not chosen:
                        raise ExecutionError("no tables specified")
                for _, t, off in chosen:
                    outputs.extend((("ref", off + i), c.name, None)
                                   for i, c in enumerate(t.columns))
                continue
            node = resolver.resolve(item.expr, allow_agg=True)
            if item.alias is not None:
                name = item.alias
            elif item.plain:
                name = _declared(scope, node[1])
            else:
                name = item.text
            outputs.append((node, name, item.alias))
        select_aggs = resolver.aggregates

        where = None
        if s.where is not None:
            where = resolver.resolve(s.where)
        group_exprs = [resolver.resolve(g) for g in s.group]
        having = resolver.resolve(s.having, allow_agg=True) if s.having is not None else None

        # ORDER BY: ('out', i) or ('expr', node, ...) keys
        before_order = resolver.aggregates
        keys = []
        aliases = [(a.lower(), i) for i, (_, _, a) in enumerate(outputs) if a is not None]
        for e, desc in s.order:
            if e[0] == "lit" and isinstance(e[1], int):
                if not 1 <= e[1] <= len(outputs):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                keys.append((("out", e[1] - 1), desc))
                continue
            if e[0] == "col" and e[1] is None:
                hit = next((i for a, i in aliases if a == e[2].lower()), None)
                if hit is not None:
                    keys.append((("out", hit), desc))
                    continue
            keys.append((("expr", resolver.resolve(e, allow_agg=True)), desc))
        is_agg = bool(s.group or s.having is not None or select_aggs or
                      resolver.aggregates > before_order)

        if is_agg:
            group_refs = {g[1] for g in group_exprs if g[0] == "ref"}
            for node in [o[0] for o in outputs] + ([having] if having is not None else []) + \
                    [k[0][1] for k in keys if k[0][0] == "expr"]:
                check_grouped(node, group_refs)

        # pipeline
        if where is not None:
            rows = [r for r in rows if truth(evaluate(where, r))]
        if is_agg:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(evaluate(g, r) for g in group_exprs), []).append(r)
            if not s.group and not groups:
                groups[()] = []
            contexts = [(g[0] if g else (None,) * width, g) for g in groups.values()]
            if having is not None:
                contexts = [c for c in contexts if truth(evaluate(having, c[0], c[1]))]
        else:
            contexts = [(r, None) for r in rows]
        results = [(tuple(evaluate(o[0], row, grp) for o in outputs), row, grp)
                   for row, grp in contexts]
        if s.distinct:
            seen, distinct = set(), []
            for res in results:
                if res[0] not in seen:
                    seen.add(res[0])
                    distinct.append(res)
            results = distinct
        for (kind, spec), desc in reversed(keys):
            if kind == "out":
                vals = [res[0][spec] for res in results]
            else:
                vals = [evaluate(spec, res[1], res[2]) for res in results]
            present = [v for v in vals if v is not None]
            if any(isinstance(v, str) for v in present) and \
                    any(not isinstance(v, str) for v in present):
                raise ExecutionError("cannot order numbers and text together")
            order = sorted(range(len(results)),
                           key=lambda i: (0,) if vals[i] is None else (1, vals[i]),
                           reverse=desc)
            results = [results[i] for i in order]
        out = [res[0] for res in results]
        if s.offset:
            out = out[s.offset:]
        if s.limit is not None:
            out = out[:s.limit]
        return out, [o[1] for o in outputs]

    @staticmethod
    def _join(left_rows, table, on, is_left):
        out = []
        nulls = (None,) * len(table.columns)
        for l in left_rows:
            matched = False
            for r in table.rows:
                comb = l + r
                if truth(evaluate(on, comb)):
                    out.append(comb)
                    matched = True
            if is_left and not matched:
                out.append(l + nulls)
        return out


def _declared(scope, index):
    return next(name for _, name, i in scope if i == index)


def _parse(parse, sql):
    try:
        return parse(sql)
    except RecursionError:
        raise ExecutionError("statement nested too deeply") from None


def _require_str(sql):
    if not isinstance(sql, str):
        raise TypeError("sql must be a str")


def connect(path=None):
    """Open (or create lazily) a database; ``path`` may be a str or path-like."""
    return Database(path)
