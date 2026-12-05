"""The Database: statement execution, transactions and persistence."""

import os

from . import nodes, storage
from .errors import ExecutionError
from .expr import Compiler, Scope, contains_aggregate, truthy
from .parser import Parser
from .table import Column, Table

_EMPTY_SCOPE = Scope()


def _sort_key(v):
    return (0, 0) if v is None else (1, v)


class Database:
    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = os.fspath(path) if path is not None else None
        self._tables = {}
        self._snapshot = None
        if self._path is not None:
            self._tables = storage.read_file(self._path)

    # ------------------------------------------------------------ public API
    def execute(self, sql):
        """Run exactly one statement; return its rows (SELECT) or []."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        return self._run(self._parse(sql, Parser.parse_single))

    def executescript(self, sql):
        """Parse all statements first, then run them; return the last result."""
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        result = []
        for stmt in self._parse(sql, Parser.parse_script):
            result = self._run(stmt)
        return result

    @staticmethod
    def _parse(sql, method):
        try:
            return method(Parser(sql))
        except RecursionError:
            raise ExecutionError("statement is nested too deeply") from None

    def close(self):
        if self.in_transaction:
            self._rollback()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # -------------------------------------------------------------- dispatch
    def _run(self, stmt):
        handler = getattr(self, "_stmt_" + type(stmt).__name__)
        try:
            result, undo = handler(stmt)
        except (OverflowError, ValueError, ZeroDivisionError, RecursionError) as e:
            raise ExecutionError(f"evaluation error: {e}") from e
        if undo is not None:  # a write statement
            self._persist_after(undo)
        return result

    def _persist_after(self, undo):
        if self._path is not None and not self.in_transaction:
            try:
                storage.write_file(self._path, self._tables)
            except ExecutionError:
                undo()
                raise

    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # ---------------------------------------------------------- transactions
    def _stmt_Txn(self, stmt):
        if stmt.kind == "BEGIN":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._snapshot = (dict(self._tables),
                              [(t, list(t.rows)) for t in self._tables.values()])
            self.in_transaction = True
        elif not self.in_transaction:
            raise ExecutionError("no transaction is active")
        elif stmt.kind == "COMMIT":
            if self._path is not None:
                storage.write_file(self._path, self._tables)
            self._snapshot = None
            self.in_transaction = False
        else:
            self._rollback()
        return [], None

    def _rollback(self):
        tables, saved = self._snapshot
        self._tables = tables
        for t, rows in saved:
            t.rows = rows
        self._snapshot = None
        self.in_transaction = False

    # ------------------------------------------------------------------- DDL
    def _stmt_CreateTable(self, stmt):
        if stmt.name.lower() in self._tables:
            if stmt.if_not_exists:
                return [], lambda: None
            raise ExecutionError(f"table already exists: {stmt.name}")
        cols, seen, has_pk = [], set(), False
        for d in stmt.columns:
            if d.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {d.name}")
            seen.add(d.name.lower())
            if d.primary_key:
                if has_pk:
                    raise ExecutionError(f"multiple primary keys for table {stmt.name}")
                has_pk = True
            col = Column(d.name, d.type, d.primary_key, d.not_null or d.primary_key,
                         d.unique or d.primary_key, d.default)
            # DEFAULT must pass the type check (NULL is always acceptable here)
            default = Table(stmt.name, [col]).check_value(
                Column(col.name, col.type), col.default)
            cols.append(Column(col.name, col.type, col.primary_key, col.not_null,
                               col.unique, default))
        old = dict(self._tables)
        self._tables[stmt.name.lower()] = Table(stmt.name, cols)
        return [], lambda: setattr(self, "_tables", old)

    def _stmt_DropTable(self, stmt):
        if stmt.name.lower() not in self._tables:
            if stmt.if_exists:
                return [], lambda: None
            raise ExecutionError(f"no such table: {stmt.name}")
        old = dict(self._tables)
        del self._tables[stmt.name.lower()]
        return [], lambda: setattr(self, "_tables", old)

    # ------------------------------------------------------------------ DML
    def _single_scope(self, table):
        scope = Scope()
        scope.add(table.name, table)
        return scope

    def _stmt_Insert(self, stmt):
        table = self._table(stmt.table)
        ncols = len(table.columns)
        if stmt.columns is None:
            targets = list(range(ncols))
        else:
            targets, seen = [], set()
            for name in stmt.columns:
                idx = table.index.get(name.lower())
                if idx is None:
                    raise ExecutionError(f"no such column: {name}")
                if idx in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(idx)
                targets.append(idx)
        comp = Compiler(_EMPTY_SCOPE)
        compiled = [[comp.compile(e) for e in row] for row in stmt.rows]

        unique_cols = [i for i, c in enumerate(table.columns) if c.unique]
        seen_values = None
        new_rows = []
        for exprs in compiled:
            if len(exprs) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(exprs)}")
            row = [c.default for c in table.columns]
            for idx, f in zip(targets, exprs):
                row[idx] = f(())
            for i, col in enumerate(table.columns):
                row[i] = table.check_value(col, row[i])
            if unique_cols:
                if seen_values is None:
                    seen_values = {i: {r[i] for r in table.rows if r[i] is not None}
                                   for i in unique_cols}
                for i in unique_cols:
                    v = row[i]
                    if v is None:
                        continue
                    if v in seen_values[i]:
                        raise table.unique_error(table.columns[i])
                    seen_values[i].add(v)
            new_rows.append(row)
        before = len(table.rows)
        table.rows.extend(new_rows)
        return [], lambda: table.rows.__delitem__(slice(before, None))

    def _stmt_Update(self, stmt):
        table = self._table(stmt.table)
        scope = self._single_scope(table)
        comp = Compiler(scope)
        targets, seen = [], set()
        for name, e in stmt.sets:
            idx = table.index.get(name.lower())
            if idx is None:
                raise ExecutionError(f"no such column: {name}")
            if idx in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(idx)
            targets.append((idx, comp.compile(e)))
        where = comp.compile(stmt.where) if stmt.where is not None else None
        ordered = sorted(targets, key=lambda t: t[0])
        old_rows = table.rows
        new_rows = []
        for row in old_rows:
            if where is not None and not truthy(where(row)):
                new_rows.append(row)
                continue
            values = {idx: f(row) for idx, f in targets}
            new = list(row)
            for idx, _ in ordered:
                new[idx] = table.check_value(table.columns[idx], values[idx])
            new_rows.append(new)
        for idx, _ in ordered:
            col = table.columns[idx]
            if col.unique:
                seen_vals = set()
                for r in new_rows:
                    v = r[idx]
                    if v is None:
                        continue
                    if v in seen_vals:
                        raise table.unique_error(col)
                    seen_vals.add(v)
        table.rows = new_rows
        return [], lambda: setattr(table, "rows", old_rows)

    def _stmt_Delete(self, stmt):
        table = self._table(stmt.table)
        where = None
        if stmt.where is not None:
            where = Compiler(self._single_scope(table)).compile(stmt.where)
        old_rows = table.rows
        if where is None:
            new_rows = []
        else:
            new_rows = [r for r in old_rows if not truthy(where(r))]
        table.rows = new_rows
        return [], lambda: setattr(table, "rows", old_rows)

    # --------------------------------------------------------------- SELECT
    def _stmt_Select(self, s):
        scope = Scope()
        data = []  # row lists of each FROM table
        join_plans = []  # (left?, condition or None)
        if s.source is not None:
            for ref, join in [(s.source, None)] + [(j.ref, j) for j in s.joins]:
                table = self._table(ref.name)
                qual = ref.alias or ref.name
                if scope.has(qual):
                    raise ExecutionError(f"table name specified more than once: {qual}")
                scope.add(qual, table)
                data.append(table)
                cond = None
                if join is not None:
                    cond = Compiler(scope).compile(join.on)
                join_plans.append((join.left if join else False, cond))

        # output items
        items = []  # (name, node, explicit alias lower or None)
        for it in s.items:
            if it.star:
                if not scope.entries:
                    raise ExecutionError("no tables specified")
                found = False
                for q, table, offset in scope.entries:
                    if it.qual is not None and q != it.qual.lower():
                        continue
                    found = True
                    for i, col in enumerate(table.columns):
                        items.append((col.name, nodes.ResolvedCol(offset + i), None))
                if not found:
                    raise ExecutionError(f"no such table: {it.qual}")
            elif it.alias is not None:
                items.append((it.alias, it.expr, it.alias.lower()))
            elif isinstance(it.expr, nodes.Col):
                _, col = scope.resolve(it.expr.qual, it.expr.name)
                items.append((col.name, it.expr, None))
            else:
                items.append((it.text, it.expr, None))

        # ORDER BY targets
        alias_pos = {}
        for i, (_, _, a) in enumerate(items):
            if a is not None:
                alias_pos.setdefault(a, i)
        order = []  # (kind, value, desc)
        for e, desc in s.order_by:
            if isinstance(e, nodes.Lit) and e.is_int:
                if not 1 <= e.value <= len(items):
                    raise ExecutionError(f"ORDER BY position {e.value} out of range")
                order.append(("out", e.value - 1, desc))
            elif isinstance(e, nodes.Col) and e.qual is None and e.name.lower() in alias_pos:
                order.append(("out", alias_pos[e.name.lower()], desc))
            else:
                order.append(("expr", e, desc))

        is_agg = (bool(s.group_by) or s.having is not None
                  or any(contains_aggregate(n) for _, n, _ in items)
                  or any(contains_aggregate(v) for k, v, _ in order if k == "expr"))

        # WHERE
        row_comp = Compiler(scope)
        where = row_comp.compile(s.where) if s.where is not None else None

        if is_agg:
            group_fns = [row_comp.compile(e) for e in s.group_by]
            group_cols = set()
            for e in s.group_by:
                if isinstance(e, nodes.Col):
                    group_cols.add(scope.resolve(e.qual, e.name)[0])
            comp = Compiler(scope, "group", frozenset(group_cols))
        else:
            comp = row_comp
        out_fns = [comp.compile(n) for _, n, _ in items]
        having = comp.compile(s.having) if s.having is not None else None
        order_fns = [(k, comp.compile(v) if k == "expr" else v, d) for k, v, d in order]

        # ---- execution
        rows = self._join(data, join_plans)
        if where is not None:
            rows = [r for r in rows if truthy(where(r))]
        if is_agg:
            if s.group_by:
                groups = {}
                for r in rows:
                    groups.setdefault(tuple(f(r) for f in group_fns), []).append(r)
                sources = list(groups.values())
            else:
                sources = [rows]
            if having is not None:
                sources = [g for g in sources if truthy(having(g))]
        else:
            sources = rows
        produced = [(tuple(f(src) for f in out_fns), src) for src in sources]
        if s.distinct:
            seen, unique = set(), []
            for out, src in produced:
                if out not in seen:
                    seen.add(out)
                    unique.append((out, src))
            produced = unique
        if order_fns:
            produced = self._order(produced, order_fns)
        result = [out for out, _ in produced]
        if s.offset:
            result = result[s.offset:]
        if s.limit is not None:
            result = result[:s.limit]
        self.columns = [name for name, _, _ in items]
        return result, None

    @staticmethod
    def _join(tables, plans):
        if not tables:
            return [[]]
        rows = [list(r) for r in tables[0].rows]
        for table, (left, cond) in zip(tables[1:], plans[1:]):
            width = len(table.columns)
            joined = []
            for l in rows:
                matched = False
                for r in table.rows:
                    combo = l + r
                    if truthy(cond(combo)):
                        joined.append(combo)
                        matched = True
                if left and not matched:
                    joined.append(l + [None] * width)
            rows = joined
        return rows

    @staticmethod
    def _order(produced, order_fns):
        keys = []
        for kind, v, _ in order_fns:
            if kind == "out":
                keys.append([out[v] for out, _ in produced])
            else:
                keys.append([v(src) for _, src in produced])
        idx = list(range(len(produced)))
        for col, (_, _, desc) in zip(reversed(keys), reversed(order_fns)):
            if len({type(v) is str for v in col if v is not None}) > 1:
                raise ExecutionError("cannot order mixed numbers and text")
            idx.sort(key=lambda j: _sort_key(col[j]), reverse=desc)
        return [produced[j] for j in idx]
