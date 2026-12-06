"""The Database: statement execution, transactions and persistence."""

import os

from . import storage
from .errors import ExecutionError
from .expr import Compiler, Scope, contains_aggregate, truth
from .parser import parse
from .storage import Column, Table, store_value


def _sort_key(v):
    return (0, 0) if v is None else (1, v)


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self.path = None if path is None else os.fspath(path)
        self._tables = storage.load(self.path) if self.path is not None else {}
        self._txn_snapshot = None

    # -- public API
    def execute(self, sql):
        """Run exactly one statement; return its rows (SELECT) or []."""
        return self._run_all(sql, single=True)

    def executescript(self, sql):
        """Parse every statement, run them in order, return the last result."""
        return self._run_all(sql, single=False)

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._tables = self._txn_snapshot
            self._txn_snapshot = None
            self.in_transaction = False

    # -- driver
    def _run_all(self, sql, single):
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        result = []
        for stmt in parse(sql, single):
            result = self._run(stmt)
        return result

    def _snapshot(self):
        return {k: t.copy() for k, t in self._tables.items()}

    def _run(self, stmt):
        kind = stmt[0]
        before = self._snapshot()
        try:
            result = getattr(self, "_do_" + kind)(*stmt[1:])
            if kind not in ("select", "begin", "rollback") and not self.in_transaction:
                self._persist()
        except ExecutionError:
            self._restore(before, kind)
            raise
        except (OverflowError, ValueError, ZeroDivisionError, RecursionError, MemoryError) as e:
            self._restore(before, kind)
            raise ExecutionError(f"evaluation failed: {e}") from e
        except BaseException:
            self._restore(before, kind)
            raise
        if kind == "select":
            self.columns, result = result
        return result

    def _restore(self, before, kind):
        self._tables = before
        if kind == "commit" and self._txn_snapshot is not None:
            self.in_transaction = True  # a failed COMMIT leaves the transaction open

    def _persist(self):
        if self.path is not None:
            storage.save(self.path, self._tables)

    # -- transactions
    def _do_begin(self):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._txn_snapshot = self._snapshot()
        self.in_transaction = True
        return []

    def _do_commit(self):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self.in_transaction = False
        self._persist()
        self._txn_snapshot = None
        return []

    def _do_rollback(self):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._tables = self._txn_snapshot
        self._txn_snapshot = None
        self.in_transaction = False
        return []

    # -- DDL
    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    def _do_create(self, name, if_not_exists, coldefs):
        if name.lower() in self._tables:
            if if_not_exists:
                return []
            raise ExecutionError(f"table already exists: {name}")
        cols, seen, has_pk = [], set(), False
        for d in coldefs:
            if d.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {d.name}")
            seen.add(d.name.lower())
            if d.primary_key:
                if has_pk:
                    raise ExecutionError(f"multiple primary keys for table {name}")
                has_pk = True
            col = Column(d.name, d.type, d.primary_key, d.not_null, d.unique, d.default)
            storage.check_type(None, col, d.default)
            cols.append(col)
        self._tables[name.lower()] = Table(name, cols)
        return []

    def _do_drop(self, name, if_exists):
        if name.lower() not in self._tables:
            if if_exists:
                return []
            raise ExecutionError(f"no such table: {name}")
        del self._tables[name.lower()]
        return []

    # -- DML
    @staticmethod
    def _unique_error(table, col):
        return ExecutionError(f"UNIQUE constraint failed: {table.name}.{col.name}")

    def _columns_of(self, table, names):
        idxs = []
        for n in names:
            i = table.index.get(n.lower())
            if i is None:
                raise ExecutionError(f"no such column: {n}")
            if i in idxs:
                raise ExecutionError(f"duplicate column name: {n}")
            idxs.append(i)
        return idxs

    def _do_insert(self, tname, names, rows):
        table = self._table(tname)
        if names is None:
            idxs = list(range(len(table.columns)))
        else:
            idxs = self._columns_of(table, names)
        comp = Compiler(Scope())
        fns = [[comp.compile(e) for e in row] for row in rows]
        uniques = [(i, c) for i, c in enumerate(table.columns) if c.unique]
        seen = {i: {r[i] for r in table.rows if r[i] is not None} for i, _ in uniques}
        new_rows = []
        for row in fns:
            if len(row) != len(idxs):
                raise ExecutionError(f"expected {len(idxs)} values, got {len(row)}")
            given = dict(zip(idxs, (f([]) for f in row)))
            out = []
            for i, col in enumerate(table.columns):
                out.append(store_value(table, col, given[i] if i in given else col.default))
            for i, col in uniques:
                if out[i] is not None and out[i] in seen[i]:
                    raise self._unique_error(table, col)
                if out[i] is not None:
                    seen[i].add(out[i])
            new_rows.append(out)
        table.rows = table.rows + new_rows
        return []

    def _single_scope(self, table):
        return Scope([(table.name.lower(), table, 0)])

    def _do_update(self, tname, sets, where):
        table = self._table(tname)
        idxs = self._columns_of(table, [c for c, _ in sets])
        comp = Compiler(self._single_scope(table))
        fns = [comp.compile(e) for _, e in sets]
        wf = comp.compile(where) if where is not None else None
        new_rows = []
        for row in table.rows:
            if wf is not None and not truth(wf(row)):
                new_rows.append(row)
                continue
            new = list(row)
            for i, f in zip(idxs, fns):
                new[i] = store_value(table, table.columns[i], f(row))
            new_rows.append(new)
        for i in sorted(idxs):
            col = table.columns[i]
            if col.unique:
                vals = [r[i] for r in new_rows if r[i] is not None]
                if len(set(vals)) != len(vals):
                    raise self._unique_error(table, col)
        table.rows = new_rows
        return []

    def _do_delete(self, tname, where):
        table = self._table(tname)
        if where is None:
            table.rows = []
            return []
        wf = Compiler(self._single_scope(table)).compile(where)
        table.rows = [r for r in table.rows if not truth(wf(r))]
        return []

    # -- SELECT
    def _do_select(self, sel):
        entries, tables, offset = [], [], 0
        refs = [(sel.table, sel.alias)] + [(j.table, j.alias) for j in sel.joins] \
            if sel.table is not None else []
        for tname, alias in refs:
            t = self._table(tname)
            qual = (alias or tname).lower()
            if any(q == qual for q, _, _ in entries):
                raise ExecutionError(f"table name specified more than once: {alias or tname}")
            entries.append((qual, t, offset))
            tables.append(t)
            offset += len(t.columns)
        scope = Scope(entries)

        # join
        rows = [[]]
        if tables:
            rows = [list(r) for r in tables[0].rows]
        on_fns = [Compiler(scope.limited(k + 2)).compile(j.on) for k, j in enumerate(sel.joins)]
        for k, j in enumerate(sel.joins):
            right = tables[k + 1]
            pad = [None] * len(right.columns)
            joined = []
            for left in rows:
                matched = False
                for r in right.rows:
                    cand = left + r
                    if truth(on_fns[k](cand)):
                        joined.append(cand)
                        matched = True
                if j.left and not matched:
                    joined.append(left + pad)
            rows = joined

        # select list
        items = []  # (name, node)
        for it in sel.items:
            if it[0] == "star":
                chosen = entries
                if it[1] is not None:
                    chosen = [e for e in entries if e[0] == it[1].lower()]
                    if not chosen:
                        raise ExecutionError(f"no such table: {it[1]}")
                elif not entries:
                    raise ExecutionError("no tables specified")
                for _, t, off in chosen:
                    for i, c in enumerate(t.columns):
                        items.append((c.name, ("colidx", off + i)))
            else:
                _, node, alias, text = it
                if alias is not None:
                    name = alias
                elif node[0] == "col":
                    name = scope.declared(scope.resolve(node[1], node[2]))
                else:
                    name = text
                items.append((name, node))

        alias_idx = {}
        pos = 0
        for it in sel.items:
            if it[0] == "star":
                pos += sum(len(t.columns) for q, t, _ in entries
                           if it[1] is None or q == it[1].lower())
            else:
                if it[2] is not None:
                    alias_idx.setdefault(it[2].lower(), pos)
                pos += 1

        # classify ORDER BY entries
        order = []  # (kind, payload, desc)
        for node, desc in sel.order:
            if node[0] == "lit" and type(node[1]) is int:
                if not 1 <= node[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {node[1]} out of range")
                order.append(("out", node[1] - 1, desc))
            elif node[0] == "col" and node[1] is None and node[2].lower() in alias_idx:
                order.append(("out", alias_idx[node[2].lower()], desc))
            else:
                order.append(("expr", node, desc))

        is_agg = bool(sel.group or sel.having is not None
                      or any(contains_aggregate(n) for _, n in items)
                      or any(contains_aggregate(p) for k, p, _ in order if k == "expr"))

        row_comp = Compiler(scope)
        wf = row_comp.compile(sel.where) if sel.where is not None else None
        if is_agg:
            group_fns = [row_comp.compile(g) for g in sel.group]
            group_cols = {scope.resolve(g[1], g[2]) for g in sel.group if g[0] == "col"}
            comp = Compiler(scope, group_cols)
        else:
            comp = row_comp
        item_fns = [comp.compile(n) for _, n in items]
        having = comp.compile(sel.having) if sel.having is not None else None
        order_fns = [(comp.compile(p) if k == "expr" else p, k, d) for k, p, d in order]

        # execute
        if wf is not None:
            rows = [r for r in rows if truth(wf(r))]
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
        pairs = [(tuple(f(e) for f in item_fns), e) for e in envs]
        if sel.distinct:
            seen, kept = set(), []
            for p in pairs:
                if p[0] not in seen:
                    seen.add(p[0])
                    kept.append(p)
            pairs = kept
        if order_fns:
            idx = list(range(len(pairs)))
            keyed = []
            for fn, kind, desc in order_fns:
                keys = [p[0][fn] if kind == "out" else fn(p[1]) for p in pairs]
                if len({isinstance(k, str) for k in keys if k is not None}) > 1:
                    raise ExecutionError("ORDER BY mixes numbers and text")
                keyed.append((keys, desc))
            for keys, desc in reversed(keyed):
                idx.sort(key=lambda i: _sort_key(keys[i]), reverse=desc)
            pairs = [pairs[i] for i in idx]
        out = [p[0] for p in pairs]
        start = sel.offset or 0
        if sel.limit is not None:
            out = out[start:start + sel.limit]
        return [name for name, _ in items], out
