"""The Database class: statement execution, transactions and persistence."""

import os

from . import parser as ast
from .errors import ExecutionError
from .expr import (Scope, Source, contains_agg, column_refs_outside_agg,
                   evaluate, keep, resolve, type_name, is_num)
from .storage import Column, Table, read_file, write_file


class Database:
    """An in-memory database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = None if path is None else os.fspath(path)
        self._tables = {}  # lower-case name -> Table (dict replaced, never mutated, per statement)
        self._snapshot = None
        if self._path is not None:
            self._tables = read_file(self._path)

    # -- public API ------------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; returns rows for SELECT, else []."""
        _check_text(sql)
        try:
            stmt = ast.Parser(sql).parse_one()
        except RecursionError:
            raise ExecutionError("expression too deeply nested")
        return self._run(stmt)

    def executescript(self, sql):
        """Parse all statements, run them in order, return the last result."""
        _check_text(sql)
        result = []
        try:
            stmts = ast.Parser(sql).parse_script()
        except RecursionError:
            raise ExecutionError("expression too deeply nested")
        for stmt in stmts:
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._tables = self._snapshot
            self._snapshot = None
            self.in_transaction = False

    # -- dispatch --------------------------------------------------------
    def _run(self, st):
        try:
            return self._dispatch(st)
        except RecursionError:
            raise ExecutionError("expression too deeply nested")

    def _dispatch(self, st):
        if isinstance(st, ast.Select):
            rows, names = self._select(st)
            self.columns = names
            return rows
        if isinstance(st, ast.TxnStmt):
            return self._transaction(st.kind)
        old = self._tables
        self._tables = dict(old)
        try:
            handler = {ast.CreateTable: self._create, ast.DropTable: self._drop,
                       ast.Insert: self._insert, ast.Update: self._update,
                       ast.Delete: self._delete}[type(st)]
            handler(st)
            if not self.in_transaction:
                self._persist()
        except BaseException:
            self._tables = old
            raise
        return []

    def _persist(self):
        if self._path is not None:
            write_file(self._path, self._tables)

    def _transaction(self, kind):
        if kind == "BEGIN":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._snapshot = self._tables
            self.in_transaction = True
        elif not self.in_transaction:
            raise ExecutionError("no transaction is active")
        elif kind == "COMMIT":
            self._persist()  # on failure the transaction stays open
            self._snapshot = None
            self.in_transaction = False
        else:
            self._tables = self._snapshot
            self._snapshot = None
            self.in_transaction = False
        return []

    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- DDL -------------------------------------------------------------
    def _create(self, st):
        if st.name.lower() in self._tables:
            if st.if_not_exists:
                return
            raise ExecutionError(f"table already exists: {st.name}")
        seen = set()
        cols = []
        for d in st.columns:
            if d.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {d.name}")
            seen.add(d.name.lower())
            cols.append(d)
        if sum(d.primary_key for d in cols) > 1:
            raise ExecutionError(f"multiple primary keys for table {st.name}")
        columns = []
        for d in cols:
            default = _coerce(d.name, d.type, d.default)
            columns.append(Column(d.name, d.type, d.primary_key,
                                  d.not_null or d.primary_key,
                                  d.unique or d.primary_key, default))
        self._tables[st.name.lower()] = Table(st.name, columns)

    def _drop(self, st):
        if st.name.lower() not in self._tables:
            if st.if_exists:
                return
            raise ExecutionError(f"no such table: {st.name}")
        del self._tables[st.name.lower()]

    # -- DML -------------------------------------------------------------
    def _insert(self, st):
        table = self._table(st.table)
        if st.columns is None:
            targets = list(range(len(table.columns)))
        else:
            targets = _column_indexes(table, st.columns)
        scope = Scope()
        rows_exprs = [[resolve(e, scope) for e in row] for row in st.rows]
        existing = _unique_sets(table, table.rows)
        new_rows = []
        for exprs in rows_exprs:
            if len(exprs) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(exprs)}")
            given = {i: evaluate(e, ()) for i, e in zip(targets, exprs)}
            row = _check_row(table, [given.get(i, col.default)
                                     for i, col in enumerate(table.columns)])
            for i, col in enumerate(table.columns):
                if col.unique and row[i] is not None:
                    if row[i] in existing[i]:
                        raise ExecutionError(
                            f"UNIQUE constraint failed: {table.name}.{col.name}")
                    existing[i].add(row[i])
            new_rows.append(tuple(row))
        self._tables[st.table.lower()] = table.with_rows(table.rows + new_rows)

    def _update(self, st):
        table = self._table(st.table)
        scope = Scope([Source(table.name, table, 0)])
        targets = _column_indexes(table, [c for c, _ in st.sets])
        exprs = [resolve(e, scope) for _, e in st.sets]
        where = resolve(st.where, scope) if st.where is not None else None
        order = sorted(range(len(targets)), key=lambda k: targets[k])
        new_rows = []
        for row in table.rows:
            if where is not None and not keep(evaluate(where, row)):
                new_rows.append(row)
                continue
            values = [evaluate(e, row) for e in exprs]
            new = list(row)
            for k in order:
                new[targets[k]] = values[k]
            new_rows.append(tuple(_check_row(table, new)))
        for i, col in enumerate(table.columns):
            if col.unique:
                seen = set()
                for r in new_rows:
                    if r[i] is not None:
                        if r[i] in seen:
                            raise ExecutionError(
                                f"UNIQUE constraint failed: {table.name}.{col.name}")
                        seen.add(r[i])
        self._tables[st.table.lower()] = table.with_rows(new_rows)

    def _delete(self, st):
        table = self._table(st.table)
        scope = Scope([Source(table.name, table, 0)])
        where = resolve(st.where, scope) if st.where is not None else None
        rows = [r for r in table.rows if where is not None and not keep(evaluate(where, r))]
        self._tables[st.table.lower()] = table.with_rows(rows)

    # -- SELECT ----------------------------------------------------------
    def _select(self, st):
        sources, join_rows = self._from(st)
        scope = Scope(sources)
        items, names = self._output_items(st, scope)
        where = resolve(st.where, scope) if st.where is not None else None
        group_by = [resolve(e, scope) for e in st.group_by]
        having = resolve(st.having, scope, True) if st.having is not None else None
        order = self._order_items(st, scope, items, names)

        agg_query = bool(group_by) or having is not None or any(
            contains_agg(n) for n in items) or any(
            o[0] == "expr" and contains_agg(o[1]) for o in order)
        if agg_query:
            allowed = {n[1] for n in group_by if n[0] == "col"}
            checked = list(items) + ([having] if having is not None else []) + [
                o[1] for o in order if o[0] == "expr"]
            for node in checked:
                if any(i not in allowed for i in column_refs_outside_agg(node)):
                    raise ExecutionError(
                        "column must appear in GROUP BY or inside an aggregate")

        # rows -> WHERE
        rows = self._join_rows(join_rows)
        if where is not None:
            rows = [r for r in rows if keep(evaluate(where, r))]
        # grouping -> HAVING
        if agg_query:
            groups = {}
            for r in rows:
                groups.setdefault(tuple(evaluate(g, r) for g in group_by), []).append(r)
            if not group_by:
                groups = {(): rows}
            contexts = [(g[0] if g else None, g) for g in groups.values()]
            if having is not None:
                contexts = [(r, g) for r, g in contexts if keep(evaluate(having, r, g))]
        else:
            contexts = [(r, None) for r in rows]
        # output values, DISTINCT
        out = [(tuple(evaluate(n, r, g) for n in items), r, g) for r, g in contexts]
        if st.distinct:
            seen = set()
            unique = []
            for o in out:
                if o[0] not in seen:
                    seen.add(o[0])
                    unique.append(o)
            out = unique
        # ORDER BY (last key first; sorts are stable)
        for pos in range(len(order) - 1, -1, -1):
            kind, value, desc = order[pos]
            keys = [o[0][value] if kind == "out" else evaluate(value, o[1], o[2])
                    for o in out]
            _check_sortable(keys)
            idx = sorted(range(len(out)), key=lambda k: (keys[k] is not None, keys[k]
                                                         if keys[k] is not None else 0),
                         reverse=desc)
            out = [out[k] for k in idx]
        result = [o[0] for o in out]
        start = st.offset or 0
        result = result[start:] if st.limit is None else result[start:start + st.limit]
        return result, names

    def _from(self, st):
        """Resolve FROM tables: returns (sources, list of (table, left?, on))."""
        if st.source is None:
            return [], []
        sources = []
        join_info = []
        refs = [(st.source[0], st.source[1], False, None)] + [
            (n, a, left, on) for left, n, a, on in st.joins]
        offset = 0
        for name, alias, left, on in refs:
            table = self._table(name)
            qual = alias if alias is not None else name
            if any(s.qual.lower() == qual.lower() for s in sources):
                raise ExecutionError(f"table name used twice in FROM: {qual}")
            sources.append(Source(qual, table, offset))
            offset += len(table.columns)
            resolved_on = None
            if on is not None:
                resolved_on = resolve(on, Scope(sources))
            join_info.append((table, left, resolved_on))
        return sources, join_info

    @staticmethod
    def _join_rows(join_info):
        if not join_info:
            return [()]
        rows = [tuple(r) for r in join_info[0][0].rows]
        for table, left, on in join_info[1:]:
            nulls = (None,) * len(table.columns)
            new = []
            for l in rows:
                matched = False
                for r in table.rows:
                    combined = l + r
                    if keep(evaluate(on, combined)):
                        new.append(combined)
                        matched = True
                if left and not matched:
                    new.append(l + nulls)
            rows = new
        return rows

    def _output_items(self, st, scope):
        items, names = [], []
        col_names = scope.column_names()
        for it in st.items:
            if it.star:
                if it.star_qual is None:
                    if not scope.sources:
                        raise ExecutionError("no tables specified")
                    chosen = scope.sources
                else:
                    chosen = [s for s in scope.sources
                              if s.qual.lower() == it.star_qual.lower()]
                    if not chosen:
                        raise ExecutionError(f"no such table: {it.star_qual}")
                for s in chosen:
                    for i, c in enumerate(s.table.columns):
                        items.append(("col", s.offset + i))
                        names.append(c.name)
                continue
            node = resolve(it.expr, scope, True)
            items.append(node)
            if it.alias is not None:
                names.append(it.alias)
            elif it.plain:
                names.append(col_names[node[1]])
            else:
                names.append(it.text)
        return items, names

    @staticmethod
    def _order_items(st, scope, items, names):
        """Order specs: ('out', output index, desc) or ('expr', node, desc)."""
        explicit = {}  # explicit alias -> output index (stars expand to several outputs)
        out_pos = 0
        for it in st.items:
            if it.star:
                if it.star_qual is None:
                    out_pos += sum(len(s.table.columns) for s in scope.sources)
                else:
                    out_pos += sum(len(s.table.columns) for s in scope.sources
                                   if s.qual.lower() == it.star_qual.lower())
            else:
                if it.alias is not None:
                    explicit.setdefault(it.alias.lower(), out_pos)
                out_pos += 1
        order = []
        for o in st.order_by:
            if o.int_value is not None:
                k = o.int_value
                if not 1 <= k <= len(items):
                    raise ExecutionError(f"ORDER BY position {k} out of range")
                order.append(("out", k - 1, o.desc))
            elif (o.single_token and o.expr[0] == "col" and o.expr[1] is None
                  and o.expr[2].lower() in explicit):
                order.append(("out", explicit[o.expr[2].lower()], o.desc))
            else:
                order.append(("expr", resolve(o.expr, scope, True), o.desc))
        return order


# -- helpers --------------------------------------------------------------

def _check_text(sql):
    if not isinstance(sql, str):
        raise TypeError("sql must be a str")


def _column_indexes(table, names):
    seen = set()
    out = []
    for n in names:
        i = table.index.get(n.lower())
        if i is None:
            raise ExecutionError(f"no such column: {n}")
        if i in seen:
            raise ExecutionError(f"duplicate column name: {n}")
        seen.add(i)
        out.append(i)
    return out


def _unique_sets(table, rows):
    sets = {}
    for i, col in enumerate(table.columns):
        if col.unique:
            sets[i] = {r[i] for r in rows if r[i] is not None}
    return sets


def _coerce(name, type_, value):
    """Type check (and REAL widening) of a value for a column."""
    if value is None:
        return None
    if type_ == "INTEGER" and isinstance(value, int):
        return value
    if type_ == "REAL" and is_num(value):
        try:
            return float(value)
        except OverflowError:
            raise ExecutionError("integer too large for REAL")
    if type_ == "TEXT" and isinstance(value, str):
        return value
    raise ExecutionError(
        f"type mismatch for column {name}: expected {type_}, got {type_name(value)}")


def _check_row(table, values):
    """Type-check every column (coercing REAL), then NOT NULL; returns the row."""
    row = [_coerce(c.name, c.type, v) for c, v in zip(table.columns, values)]
    for c, v in zip(table.columns, row):
        if v is None and c.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{c.name}")
    return row


def _check_sortable(keys):
    nums = any(is_num(k) for k in keys)
    texts = any(isinstance(k, str) for k in keys)
    if nums and texts:
        raise ExecutionError("cannot compare numbers with text in ORDER BY")
