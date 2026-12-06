"""Database: statement execution, transactions and persistence."""
import os

import sys

from . import storage
from .errors import ExecutionError, SQLError
from .expr import Cx, Scope, compile_expr, has_agg, is_num, truth
from .model import Column, Table, check_not_null, check_type
from .parser import parse_script, parse_single


sys.setrecursionlimit(max(sys.getrecursionlimit(), 30000))


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self.tables = {}
        self._txn = None
        self._path = None if path is None else os.fspath(path)
        if self._path is not None:
            self.tables = storage.read_file(self._path)

    # -- public API ----------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; returns rows (SELECT) or []."""
        _check_str(sql)
        return self._guarded(self._run, _parse(parse_single, sql))

    def executescript(self, sql):
        """Parse all statements, then run them; returns the last result."""
        _check_str(sql)
        result = []
        for stmt in _parse(parse_script, sql):
            result = self._guarded(self._run, stmt)
        return result

    @staticmethod
    def _guarded(fn, *args):
        try:
            return fn(*args)
        except RecursionError:
            raise ExecutionError("expression too deeply nested") from None

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._restore(self._txn)
            self._txn, self.in_transaction = None, False

    # -- state ---------------------------------------------------------
    def _snapshot(self):
        return {k: (t, t.rows) for k, t in self.tables.items()}

    def _restore(self, snap):
        self.tables = {k: t for k, (t, _) in snap.items()}
        for t, rows in snap.values():
            t.rows = rows

    def _persist(self):
        if self._path is not None:
            storage.write_file(self._path, self.tables)

    def _run(self, st):
        kind = st["kind"]
        if kind == "select":
            try:
                rows, names = self._select(st)
            except ArithmeticError as e:
                raise ExecutionError(str(e)) from e
            self.columns = names
            return rows
        if kind == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._txn, self.in_transaction = self._snapshot(), True
        elif kind == "commit":
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            self._persist()
            self._txn, self.in_transaction = None, False
        elif kind == "rollback":
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            self._restore(self._txn)
            self._txn, self.in_transaction = None, False
        else:
            snap = self._snapshot()
            try:
                getattr(self, "_" + kind)(st)
                if not self.in_transaction:
                    self._persist()
            except ArithmeticError as e:
                self._restore(snap)
                raise ExecutionError(str(e)) from e
            except BaseException:
                self._restore(snap)
                raise
        return []

    def _table(self, name):
        t = self.tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- DDL -----------------------------------------------------------
    def _create(self, st):
        if st["name"].lower() in self.tables:
            if st["if_not_exists"]:
                return
            raise ExecutionError(f"table already exists: {st['name']}")
        cols, seen, pks = [], set(), 0
        for c in st["cols"]:
            if c["name"].lower() in seen:
                raise ExecutionError(f"duplicate column name: {c['name']}")
            seen.add(c["name"].lower())
            if c["pk"]:
                pks += 1
                if pks > 1:
                    raise ExecutionError(f"multiple primary keys for table {st['name']}")
            col = Column(c["name"], c["type"], c["pk"], c["not_null"], c["unique"])
            col.default = check_type(col, c["default"])
            cols.append(col)
        self.tables[st["name"].lower()] = Table(st["name"], cols)

    def _drop(self, st):
        if st["name"].lower() not in self.tables:
            if st["if_exists"]:
                return
            raise ExecutionError(f"no such table: {st['name']}")
        del self.tables[st["name"].lower()]

    # -- DML -----------------------------------------------------------
    @staticmethod
    def _column_indexes(t, names):
        idxs = []
        for n in names:
            i = t.index.get(n.lower())
            if i is None:
                raise ExecutionError(f"no such column: {n}")
            if i in idxs:
                raise ExecutionError(f"duplicate column name: {n}")
            idxs.append(i)
        return idxs

    @staticmethod
    def _unique_error(t, i):
        return ExecutionError(f"UNIQUE constraint failed: {t.name}.{t.cols[i].name}")

    def _insert(self, st):
        t = self._table(st["name"])
        if st["cols"] is None:
            target = list(range(len(t.cols)))
        else:
            target = self._column_indexes(t, st["cols"])
        cx = Cx(None)
        rows_f = [[compile_expr(e, cx) for e in row] for row in st["rows"]]
        seen = {i: {r[i] for r in t.rows if r[i] is not None}
                for i, c in enumerate(t.cols) if c.unique}
        new = []
        for fs in rows_f:
            if len(fs) != len(target):
                raise ExecutionError(f"expected {len(target)} values, got {len(fs)}")
            vals = {i: f((), None) for i, f in zip(target, fs)}
            row = []
            for i, c in enumerate(t.cols):
                v = check_type(c, vals[i] if i in vals else c.default)
                check_not_null(t, c, v)
                row.append(v)
            for i in seen:
                if row[i] is not None and row[i] in seen[i]:
                    raise self._unique_error(t, i)
            for i in seen:
                if row[i] is not None:
                    seen[i].add(row[i])
            new.append(tuple(row))
        t.rows = t.rows + new

    def _update(self, st):
        t = self._table(st["name"])
        idxs = self._column_indexes(t, [c for c, _ in st["sets"]])
        cx = Cx(Scope([(t.name.lower(), t, 0)]))
        fs = [compile_expr(e, cx) for _, e in st["sets"]]
        where = compile_expr(st["where"], cx) if st["where"] is not None else None
        out = []
        for row in t.rows:
            if where is not None and not truth(where(row, None)):
                out.append(row)
                continue
            vals = [f(row, None) for f in fs]
            new = list(row)
            for i, v in zip(idxs, vals):
                new[i] = v
            for i, c in enumerate(t.cols):
                new[i] = check_type(c, new[i])
                check_not_null(t, c, new[i])
            out.append(tuple(new))
        for i in sorted(idxs):
            if t.cols[i].unique:
                vals = [r[i] for r in out if r[i] is not None]
                if len(set(vals)) != len(vals):
                    raise self._unique_error(t, i)
        t.rows = out

    def _delete(self, st):
        t = self._table(st["name"])
        if st["where"] is None:
            t.rows = []
            return
        where = compile_expr(st["where"], Cx(Scope([(t.name.lower(), t, 0)])))
        t.rows = [r for r in t.rows if not truth(where(r, None))]

    # -- SELECT --------------------------------------------------------
    def _select(self, st):
        entries, tables, width = [], [], 0
        for name, alias in st["tables"]:
            t = self._table(name)
            q = (alias or name).lower()
            if any(e[0] == q for e in entries):
                raise ExecutionError(f"table name specified more than once: {alias or name}")
            entries.append((q, t, width))
            tables.append(t)
            width += len(t.cols)
        scope = Scope(entries)
        # joins
        rows = [()]
        if tables:
            rows = list(tables[0].rows)
            for k, (left, on_node) in enumerate(st["joins"], start=1):
                on = compile_expr(on_node, Cx(Scope(entries[:k + 1])))
                rnull = (None,) * len(tables[k].cols)
                new = []
                for lrow in rows:
                    hit = False
                    for rrow in tables[k].rows:
                        c = lrow + rrow
                        if truth(on(c, None)):
                            new.append(c)
                            hit = True
                    if left and not hit:
                        new.append(lrow + rnull)
                rows = new
        # select items
        items = []  # (node, name, explicit alias)
        for it in st["items"]:
            if it[0] == "star":
                if not entries:
                    raise ExecutionError("no tables specified")
                matched = False
                for q, t, off in entries:
                    if it[1] is None or it[1].lower() == q:
                        matched = True
                        items.extend((("idx", off + j, c.name), c.name, None)
                                     for j, c in enumerate(t.cols))
                if not matched:
                    raise ExecutionError(f"no such table: {it[1]}")
            else:
                node = it[1]
                if it[2] is not None:
                    name = it[2]
                elif node[0] == "col":
                    name = _decl_name(entries, scope.resolve(node[1], node[2]))
                else:
                    name = it[3]
                items.append((node, name, it[2]))
        names = [n for _, n, _ in items]
        # ordering spec
        order = []  # (kind, value, desc)
        for node, desc in st["order"]:
            if node[0] == "lit" and type(node[1]) is int:
                if not 1 <= node[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {node[1]} out of range")
                order.append(("out", node[1] - 1, desc))
                continue
            if node[0] == "col" and node[1] is None:
                pos = next((i for i, (_, _, a) in enumerate(items)
                            if a is not None and a.lower() == node[2].lower()), None)
                if pos is not None:
                    order.append(("out", pos, desc))
                    continue
            order.append(("expr", node, desc))
        is_agg = bool(st["group"]) or st["having"] is not None or any(
            has_agg(n) for n, _, _ in items) or any(has_agg(o[1]) for o in order
                                                    if o[0] == "expr")
        plain = Cx(scope)
        where = compile_expr(st["where"], plain) if st["where"] is not None else None
        group_f = [compile_expr(g, plain) for g in st["group"]]
        if is_agg:
            gidx = {scope.resolve(g[1], g[2]) for g in st["group"] if g[0] == "col"}
            cx = Cx(scope, True, gidx)
        else:
            cx = plain
        having = compile_expr(st["having"], cx) if st["having"] is not None else None
        out_f = [compile_expr(n, cx) for n, _, _ in items]
        keys_f = [(k, compile_expr(v, cx) if k == "expr" else v, d) for k, v, d in order]
        # run
        if where is not None:
            rows = [r for r in rows if truth(where(r, None))]
        if is_agg:
            if group_f:
                groups = {}
                for r in rows:
                    groups.setdefault(tuple(g(r, None) for g in group_f), []).append(r)
                ctxs = [(g[0], g) for g in groups.values()]
            else:
                ctxs = [(rows[0] if rows else None, rows)]
            if having is not None:
                ctxs = [c for c in ctxs if truth(having(*c))]
        else:
            ctxs = [(r, None) for r in rows]
        pairs = [(tuple(f(*c) for f in out_f), c) for c in ctxs]
        if st["distinct"]:
            seen, uniq = set(), []
            for p in pairs:
                if p[0] not in seen:
                    seen.add(p[0])
                    uniq.append(p)
            pairs = uniq
        if keys_f:
            pairs = _sort(pairs, keys_f)
        res = [p[0] for p in pairs]
        lo = st["offset"] or 0
        hi = None if st["limit"] is None else lo + st["limit"]
        return res[lo:hi], names


def _decl_name(entries, idx):
    for _, t, off in entries:
        if off <= idx < off + len(t.cols):
            return t.cols[idx - off].name


def _sort(pairs, keys_f):
    keys = []
    for p in pairs:
        keys.append([p[0][v] if k == "out" else v(*p[1]) for k, v, _ in keys_f])
    for pos in range(len(keys_f)):
        col = [k[pos] for k in keys if k[pos] is not None]
        if any(is_num(v) for v in col) and any(type(v) is str for v in col):
            raise ExecutionError("cannot order numbers and text together")
    idxs = list(range(len(pairs)))
    for pos in reversed(range(len(keys_f))):
        idxs.sort(key=lambda i: (0, 0) if keys[i][pos] is None else (1, keys[i][pos]),
                  reverse=keys_f[pos][2])
    return [pairs[i] for i in idxs]


def _parse(fn, sql):
    try:
        return fn(sql)
    except RecursionError:
        raise SQLError("expression too deeply nested", 1, 1) from None


def _check_str(sql):
    if not isinstance(sql, str):
        raise TypeError("sql must be a str")
