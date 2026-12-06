"""Statement execution and the ``Database`` class."""

import os

from . import storage
from .errors import ExecutionError
from .expr import Scope, ev, has_agg, is_num, resolve, truthy, walk
from .parser import parse_all, parse_one
from .storage import Column, Table

_TYPE_OF = {int: "INTEGER", float: "REAL", str: "TEXT"}


def _store(col, v):
    """Type-check ``v`` for ``col`` and return the value to store."""
    if v is not None:
        if col.type == "INTEGER":
            ok = isinstance(v, int)
        elif col.type == "REAL":
            ok = is_num(v)
        else:
            ok = isinstance(v, str)
        if not ok:
            raise ExecutionError("type mismatch for column %s: expected %s, got %s"
                                 % (col.name, col.type, _TYPE_OF[type(v)]))
        if col.type == "REAL":
            try:
                return float(v)
            except OverflowError:
                raise ExecutionError("numeric overflow")
    return v


def _check_not_null(table, col, v):
    if v is None and col.not_null:
        raise ExecutionError("NOT NULL constraint failed: %s.%s" % (table.name, col.name))


def _table_scope(table):
    scope = Scope()
    scope.add(table.name, [c.name for c in table.columns])
    return scope


def _where(node, row):
    return node is None or truthy(ev(node, row, None))


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = None if path is None else os.fspath(path)
        self._tables = {}
        self._txn_snapshot = None
        if self._path is not None and os.path.exists(self._path):
            self._tables = storage.read(self._path)

    # -- public API ------------------------------------------------------
    def execute(self, sql):
        """Execute exactly one statement; return its rows (SELECT) or []."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        return self._run(parse_one(sql))

    def executescript(self, sql):
        """Execute every statement in order; return the last result."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        result = []
        for stmt in parse_all(sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._tables = self._txn_snapshot
            self._txn_snapshot = None
            self.in_transaction = False

    # -- dispatch --------------------------------------------------------
    def _run(self, stmt):
        saved = (self._tables, self.in_transaction, self._txn_snapshot)
        self._tables = dict(self._tables)
        kind = stmt["type"]
        try:
            result = getattr(self, "_do_" + kind)(stmt)
            if kind not in ("select", "rollback") and not self.in_transaction and self._path is not None:
                try:
                    storage.write(self._path, self._tables)
                except OSError as e:
                    raise ExecutionError("cannot write database file: %s" % e)
        except BaseException as e:
            self._tables, self.in_transaction, self._txn_snapshot = saved
            if isinstance(e, RecursionError):
                raise ExecutionError("expression too deeply nested") from None
            raise
        return result

    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError("no such table: " + name)
        return t

    # -- transactions ----------------------------------------------------
    def _do_begin(self, stmt):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._txn_snapshot = dict(self._tables)
        self.in_transaction = True
        return []

    def _do_commit(self, stmt):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._txn_snapshot = None
        self.in_transaction = False
        return []

    def _do_rollback(self, stmt):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._tables = self._txn_snapshot
        self._txn_snapshot = None
        self.in_transaction = False
        return []

    # -- DDL -------------------------------------------------------------
    def _do_create(self, stmt):
        name = stmt["name"]
        if name.lower() in self._tables:
            if stmt["if_not_exists"]:
                return []
            raise ExecutionError("table already exists: " + name)
        cols, seen = [], set()
        for c in stmt["columns"]:
            if c["name"].lower() in seen:
                raise ExecutionError("duplicate column name: " + c["name"])
            seen.add(c["name"].lower())
            cols.append(Column(c["name"], c["type"], c["primary_key"], c["not_null"],
                               c["unique"], c["default"]))
        if sum(c.primary_key for c in cols) > 1:
            raise ExecutionError("multiple primary keys for table " + name)
        for c in cols:
            c.default = _store(c, c.default)
        self._tables[name.lower()] = Table(name, cols)
        return []

    def _do_drop(self, stmt):
        key = stmt["name"].lower()
        if key not in self._tables:
            if stmt["if_exists"]:
                return []
            raise ExecutionError("no such table: " + stmt["name"])
        del self._tables[key]
        return []

    # -- DML -------------------------------------------------------------
    @staticmethod
    def _column_index(table, name):
        low = name.lower()
        for i, c in enumerate(table.columns):
            if c.name.lower() == low:
                return i
        raise ExecutionError("no such column: " + name)

    def _target_indexes(self, table, names):
        idxs = []
        for n in names:
            i = self._column_index(table, n)
            if i in idxs:
                raise ExecutionError("duplicate column name: " + n)
            idxs.append(i)
        return idxs

    @staticmethod
    def _unique_sets(table, rows):
        return {i: {r[i] for r in rows if r[i] is not None}
                for i, c in enumerate(table.columns) if c.unique}

    def _do_insert(self, stmt):
        table = self._table(stmt["table"])
        if stmt["columns"] is None:
            idxs = list(range(len(table.columns)))
        else:
            idxs = self._target_indexes(table, stmt["columns"])
        rows_ast = [[resolve(e, None) for e in row] for row in stmt["rows"]]
        seen = self._unique_sets(table, table.rows)
        new_rows = []
        for row in rows_ast:
            if len(row) != len(idxs):
                raise ExecutionError("expected %d values, got %d" % (len(idxs), len(row)))
            vals = [ev(e, None, None) for e in row]
            out = []
            for i, c in enumerate(table.columns):
                if i in idxs:
                    v = vals[idxs.index(i)]
                else:
                    v = c.default
                v = _store(c, v)
                _check_not_null(table, c, v)
                out.append(v)
            for i, s in seen.items():
                v = out[i]
                if v is not None:
                    if v in s:
                        raise ExecutionError("UNIQUE constraint failed: %s.%s" % (table.name, table.columns[i].name))
                    s.add(v)
            new_rows.append(out)
        self._tables[table.name.lower()] = table.with_rows(table.rows + new_rows)
        return []

    def _do_update(self, stmt):
        table = self._table(stmt["table"])
        idxs = self._target_indexes(table, [c for c, _ in stmt["sets"]])
        scope = _table_scope(table)
        exprs = [resolve(e, scope) for _, e in stmt["sets"]]
        where = None if stmt["where"] is None else resolve(stmt["where"], scope)
        new_rows = []
        for row in table.rows:
            if not _where(where, row):
                new_rows.append(row)
                continue
            vals = [ev(e, row, None) for e in exprs]
            out = list(row)
            for i in sorted(idxs):
                c = table.columns[i]
                v = _store(c, vals[idxs.index(i)])
                _check_not_null(table, c, v)
                out[i] = v
            new_rows.append(out)
        for i, c in enumerate(table.columns):
            if c.unique:
                s = set()
                for r in new_rows:
                    if r[i] is not None:
                        if r[i] in s:
                            raise ExecutionError("UNIQUE constraint failed: %s.%s" % (table.name, c.name))
                        s.add(r[i])
        self._tables[table.name.lower()] = table.with_rows(new_rows)
        return []

    def _do_delete(self, stmt):
        table = self._table(stmt["table"])
        where = None if stmt["where"] is None else resolve(stmt["where"], _table_scope(table))
        keep = [r for r in table.rows if not (where is None or truthy(ev(where, r, None)))]
        self._tables[table.name.lower()] = table.with_rows(keep)
        return []

    # -- SELECT ----------------------------------------------------------
    def _do_select(self, stmt):
        scope = Scope()
        tables = []
        for name, alias in stmt["sources"]:
            t = self._table(name)
            q = alias if alias is not None else t.name
            if any(q.lower() == s[0] for s in scope.sources):
                raise ExecutionError("duplicate table name in FROM: " + q)
            scope.add(q, [c.name for c in t.columns])
            tables.append(t)
        # joins: ON may use all tables up to and including the joined one
        join_conds = []
        for k, (kind, cond) in enumerate(stmt["joins"], start=1):
            partial = Scope()
            for q, names, _ in scope.sources[:k + 1]:
                partial.add(q, names)
            join_conds.append((kind, resolve(cond, partial)))
        # select list
        outs = []   # (name, node, explicit alias lower or None)
        names = scope.names()
        for item in stmt["items"]:
            if item[0] == "star":
                if not scope.sources:
                    raise ExecutionError("no tables specified")
                found = False
                for q, ns, off in scope.sources:
                    if item[1] is None or item[1].lower() == q:
                        found = True
                        outs.extend((n, ("idx", off + j), None) for j, n in enumerate(ns))
                if not found:
                    raise ExecutionError("no such table: " + item[1])
                continue
            _, node, alias, text = item
            r = resolve(node, scope, agg_ok=True)
            if alias is not None:
                outs.append((alias, r, alias.lower()))
            elif r[0] == "idx":
                outs.append((names[r[1]], r, None))
            else:
                outs.append((text, r, None))
        where = None if stmt["where"] is None else resolve(stmt["where"], scope)
        group = [resolve(g, scope) for g in stmt["group"]]
        having = None if stmt["having"] is None else resolve(stmt["having"], scope, agg_ok=True)
        # ORDER BY: ('pos', k) | ('expr', node)
        order = []
        for e, desc in stmt["order"]:
            if e[0] == "lit" and isinstance(e[1], int):
                if not 1 <= e[1] <= len(outs):
                    raise ExecutionError("ORDER BY position %d out of range" % e[1])
                order.append((("pos", e[1] - 1), desc))
            elif e[0] == "col" and e[1] is None and any(o[2] == e[2].lower() for o in outs):
                order.append((("pos", next(i for i, o in enumerate(outs) if o[2] == e[2].lower())), desc))
            else:
                order.append((("expr", resolve(e, scope, agg_ok=True)), desc))
        is_agg = bool(group) or having is not None or any(has_agg(o[1]) for o in outs) \
            or any(k[0] == "expr" and has_agg(k[1]) for k, _ in order)
        if is_agg:
            gset = {g[1] for g in group if g[0] == "idx"}
            checked = [o[1] for o in outs] + ([having] if having is not None else []) \
                + [k[1] for k, _ in order if k[0] == "expr"]
            for node in checked:
                for n in walk(node, into_agg=False):
                    if n[0] == "idx" and n[1] not in gset:
                        raise ExecutionError("column %s must appear in GROUP BY or an aggregate" % names[n[1]])
        # rows
        rows = self._join(tables, join_conds) if tables else [[]]
        rows = [r for r in rows if _where(where, r)]
        entries = []   # (row, grp)
        if is_agg:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(ev(g, r, None) for g in group), []).append(r)
            if not group:
                groups = {(): rows}
            for grp in groups.values():
                rep = grp[0] if grp else None
                if having is None or truthy(ev(having, rep, grp)):
                    entries.append((rep, grp))
        else:
            entries = [(r, None) for r in rows]
        result = [(tuple(ev(o[1], r, g) for o in outs), r, g) for r, g in entries]
        if stmt["distinct"]:
            seen, uniq = set(), []
            for item in result:
                if item[0] not in seen:
                    seen.add(item[0])
                    uniq.append(item)
            result = uniq
        if order:
            keyed = []
            for out, r, g in result:
                keys = [out[k[1]] if k[0] == "pos" else ev(k[1], r, g) for k, _ in order]
                keyed.append((out, keys))
            for pos in range(len(order) - 1, -1, -1):
                col = [k[1][pos] for k in keyed]
                if len({is_num(v) for v in col if v is not None}) > 1:
                    raise ExecutionError("ORDER BY key mixes numbers and text")
            for pos in range(len(order) - 1, -1, -1):
                keyed.sort(key=lambda it, p=pos: (it[1][p] is not None, 0 if it[1][p] is None else it[1][p]),
                           reverse=order[pos][1])
            final = [k[0] for k in keyed]
        else:
            final = [it[0] for it in result]
        start = stmt["offset"] or 0
        if stmt["limit"] is not None:
            final = final[start:start + stmt["limit"]]
        self.columns = [o[0] for o in outs]
        return final

    @staticmethod
    def _join(tables, conds):
        rows = [list(r) for r in tables[0].rows]
        for t, (kind, cond) in zip(tables[1:], conds):
            nulls = [None] * len(t.columns)
            out = []
            for left in rows:
                matched = False
                for right in t.rows:
                    combined = left + right
                    if truthy(ev(cond, combined, None)):
                        out.append(combined)
                        matched = True
                if not matched and kind == "left":
                    out.append(left + nulls)
            rows = out
        return rows
