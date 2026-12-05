"""The Database: statement execution, transactions and persistence hooks."""

import os

from . import storage
from .catalog import Column, Table, coerce, type_name
from .errors import ExecutionError, SQLError
from .expr import Compiler, GroupState, Scope, compare, has_agg, isnum, truth
from .parser import parse_script, parse_single

_PY_ERRORS = (OverflowError, ValueError, ZeroDivisionError, RecursionError, ArithmeticError)


class Database:
    """An in-memory SQL database, optionally mirrored to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = None if path is None else os.fspath(path)
        self._tables = {}  # lower-case name -> Table, in creation order
        self._txn_snapshot = None
        if self._path is not None and os.path.exists(self._path):
            self._tables = storage.read_file(self._path)

    # -- public API ----------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; return its rows (SELECT) or ``[]``."""
        self._check_text(sql)
        return self._guard(lambda: self._run(self._parse(parse_single, sql)))

    def executescript(self, sql):
        """Parse all statements first, then run them; return the last result."""
        self._check_text(sql)
        stmts = self._parse(parse_script, sql)
        result = []
        for stmt in stmts:
            result = self._guard(lambda s=stmt: self._run(s))
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._rollback_state()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- plumbing --------------------------------------------------------
    @staticmethod
    def _check_text(sql):
        if not isinstance(sql, str):
            raise TypeError("SQL must be a str")

    def _parse(self, fn, sql):
        try:
            return fn(sql)
        except RecursionError:
            raise ExecutionError("statement too deeply nested") from None

    @staticmethod
    def _guard(fn):
        try:
            return fn()
        except SQLError:
            raise
        except _PY_ERRORS as e:
            raise ExecutionError(f"{type(e).__name__}: {e}") from None

    def _snapshot(self):
        return {k: (t, list(t.rows)) for k, t in self._tables.items()}

    def _restore(self, snap):
        self._tables = {}
        for k, (t, rows) in snap.items():
            t.rows = rows
            t.invalidate()
            self._tables[k] = t

    def _rollback_state(self):
        self._restore(self._txn_snapshot)
        self._txn_snapshot = None
        self.in_transaction = False

    def _save(self):
        if self._path is not None:
            storage.write_file(self._path, self._tables)

    def _run(self, stmt):
        kind = stmt["kind"]
        if kind == "select":
            rows, names = self._select(stmt)
            self.columns = names
            return rows
        if kind in ("begin", "commit", "rollback"):
            return self._transaction(kind)
        autocommit = not self.in_transaction and self._path is not None
        before = self._snapshot() if autocommit else None
        getattr(self, "_" + kind)(stmt)
        if autocommit:
            try:
                self._save()
            except ExecutionError:
                self._restore(before)
                raise
        return []

    def _transaction(self, kind):
        if kind == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._txn_snapshot = self._snapshot()
            self.in_transaction = True
        elif not self.in_transaction:
            raise ExecutionError("no transaction is active")
        elif kind == "commit":
            self._save()  # on failure the transaction stays open
            self._txn_snapshot = None
            self.in_transaction = False
        else:
            self._rollback_state()
        return []

    # -- DDL -------------------------------------------------------------
    def _create(self, st):
        name = st["name"]
        if name.lower() in self._tables:
            if st["if_not_exists"]:
                return
            raise ExecutionError(f"table already exists: {name}")
        cols, seen, has_pk = [], set(), False
        for d in st["columns"]:
            if d["name"].lower() in seen:
                raise ExecutionError(f"duplicate column name: {d['name']}")
            seen.add(d["name"].lower())
            if d["primary_key"]:
                if has_pk:
                    raise ExecutionError(f"multiple primary keys for table {name}")
                has_pk = True
            col = Column(d["name"], d["type"], d["primary_key"], d["not_null"], d["unique"])
            col.default = coerce(col, d["default"])
            cols.append(col)
        self._tables[name.lower()] = Table(name, cols)

    def _drop(self, st):
        key = st["name"].lower()
        if key not in self._tables:
            if st["if_exists"]:
                return
            raise ExecutionError(f"no such table: {st['name']}")
        del self._tables[key]

    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- INSERT / UPDATE / DELETE -------------------------------------------
    @staticmethod
    def _check_not_null(col, table, value):
        if value is None and col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")

    def _insert(self, st):
        t = self._table(st["table"])
        if st["columns"] is None:
            targets = list(range(len(t.columns)))
        else:
            targets, seen = [], set()
            for c in st["columns"]:
                lc = c.lower()
                if lc not in t.pos:
                    raise ExecutionError(f"no such column: {c}")
                if lc in seen:
                    raise ExecutionError(f"duplicate column name: {c}")
                seen.add(lc)
                targets.append(t.pos[lc])
        comp = Compiler(Scope([]))
        rows = [[comp.compile(e) for e in row] for row in st["rows"]]
        uniq = t.unique_positions()
        index = t.index() if uniq else {}
        pending = {i: set() for i in uniq}
        new_rows = []
        for fns in rows:
            if len(fns) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(fns)}")
            given = {pos: f(()) for pos, f in zip(targets, fns)}
            out = []
            for i, col in enumerate(t.columns):
                v = coerce(col, given[i] if i in given else col.default)
                self._check_not_null(col, t, v)
                out.append(v)
            for i in uniq:
                v = out[i]
                if v is not None and (v in index[i] or v in pending[i]):
                    raise ExecutionError(f"UNIQUE constraint failed: {t.name}.{t.columns[i].name}")
            for i in uniq:
                if out[i] is not None:
                    pending[i].add(out[i])
            new_rows.append(tuple(out))
        t.rows.extend(new_rows)
        for i in uniq:
            index[i] |= pending[i]

    def _single_scope(self, t):
        return Scope([(t.name.lower(), t)])

    def _update(self, st):
        t = self._table(st["table"])
        scope = self._single_scope(t)
        comp = Compiler(scope)
        targets, seen = [], set()
        for c, e in st["sets"]:
            lc = c.lower()
            if lc not in t.pos:
                raise ExecutionError(f"no such column: {c}")
            if lc in seen:
                raise ExecutionError(f"duplicate column name: {c}")
            seen.add(lc)
            targets.append((t.pos[lc], comp.compile(e)))
        where = comp.compile(st["where"]) if st["where"] is not None else None
        new_rows = []
        for row in t.rows:
            if where is not None and not truth(where(row)):
                new_rows.append(row)
                continue
            vals = [(i, f(row)) for i, f in targets]
            new = list(row)
            for i, v in vals:
                new[i] = coerce(t.columns[i], v)
                self._check_not_null(t.columns[i], t, new[i])
            new_rows.append(tuple(new))
        changed = sorted({i for i, _ in targets})
        for i, col in enumerate(t.columns):
            if i in changed and col.unique:
                vals = [r[i] for r in new_rows if r[i] is not None]
                if len(set(vals)) != len(vals):
                    raise ExecutionError(f"UNIQUE constraint failed: {t.name}.{col.name}")
        t.rows = new_rows
        t.invalidate()

    def _delete(self, st):
        t = self._table(st["table"])
        if st["where"] is None:
            t.rows = []
        else:
            where = Compiler(self._single_scope(t)).compile(st["where"])
            t.rows = [r for r in t.rows if not truth(where(r))]
        t.invalidate()

    # -- SELECT ----------------------------------------------------------------
    def _select(self, st):
        refs = [st["from"]] + [j["ref"] for j in st["joins"]] if st["from"] else []
        tables, keys = [], set()
        for r in refs:
            t = self._table(r["name"])
            key = (r["alias"] or r["name"]).lower()
            if key in keys:
                raise ExecutionError(f"table name specified more than once: {r['alias'] or r['name']}")
            keys.add(key)
            tables.append((key, t))
        scope = Scope(tables)
        plain = Compiler(scope)

        ons = [Compiler(scope.prefix(n + 1)).compile(j["on"]) for n, j in enumerate(st["joins"], start=1)]

        # select list: (AST node, output name or None, explicit alias, source position for '*')
        items = []
        for it in st["items"]:
            if it["star"]:
                q = it["qual"]
                if not tables:
                    raise ExecutionError("no tables specified")
                chosen = [(t, off) for (k, t), off in zip(tables, scope.offsets)
                          if q is None or k == q.lower()]
                if not chosen:
                    raise ExecutionError(f"no such table: {q}")
                for t, off in chosen:
                    for i, c in enumerate(t.columns):
                        items.append((None, c.name, None, off + i))
            else:
                node, alias = it["expr"], it["alias"]
                name = alias if alias is not None else (
                    None if node[0] == "col" and not it["text"].startswith("(") else it["text"])
                items.append((node, name, alias, None))

        is_agg = bool(st["group"]) or st["having"] is not None or any(
            has_agg(n) for n, _, _, _ in items if n is not None) or any(
            has_agg(e) for e, _ in st["order"])
        state = GroupState() if is_agg else None
        group_cols = set()
        if is_agg:
            for g in st["group"]:
                if g[0] == "col":
                    group_cols.add(scope.resolve(g[1], g[2], g[3]))
        comp = Compiler(scope, state, group_cols)

        for g in st["group"]:
            plain.compile(g)  # aggregates are not allowed here
        where = plain.compile(st["where"]) if st["where"] is not None else None
        having = comp.compile(st["having"]) if st["having"] is not None else None

        out_fns, names = [], []
        for node, name, alias, pos in items:
            if node is None:
                if is_agg and pos not in group_cols:
                    raise ExecutionError(f"column {name} must appear in GROUP BY or inside an aggregate")
                out_fns.append(lambda row, p=pos: row[p])
            else:
                out_fns.append(comp.compile(node))
                if name is None:
                    name = self._declared_name(scope, scope.resolve(node[1], node[2], node[3]))
            names.append(name)
        aliases = {}
        for k, (_, _, alias, _) in enumerate(items):
            if alias is not None:
                aliases.setdefault(alias.lower(), k)

        order = []  # (fn over (row) or None, output position or None, desc)
        for e, desc in st["order"]:
            if e[0] == "lit" and type(e[1]) is int:
                if not 1 <= e[1] <= len(out_fns):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                order.append((None, e[1] - 1, desc))
            elif e[0] == "col" and e[1] is None and e[2].lower() in aliases:
                order.append((None, aliases[e[2].lower()], desc))
            else:
                order.append((comp.compile(e), None, desc))

        # joins
        rows = [()]
        if tables:
            rows = [tuple(r) for r in tables[0][1].rows]
        for n, j in enumerate(st["joins"], start=1):
            on = ons[n - 1]
            right = tables[n][1]
            pad = (None,) * len(right.columns)
            joined = []
            for left in rows:
                matched = False
                for r in right.rows:
                    combined = left + r
                    if truth(on(combined)):
                        joined.append(combined)
                        matched = True
                if j["left"] and not matched:
                    joined.append(left + pad)
            rows = joined

        # evaluate
        if where is not None:
            rows = [r for r in rows if truth(where(r))]
        if is_agg:
            if st["group"]:
                gfns = [plain.compile(g) for g in st["group"]]
                groups = {}
                for r in rows:
                    groups.setdefault(tuple(g(r) for g in gfns), []).append(r)
                group_rows = list(groups.values())
            else:
                group_rows = [rows]
            width = scope.width
            units = []
            for grp in group_rows:
                state.rows = grp
                units.append((grp[0] if grp else (None,) * width, grp))
        else:
            units = [(r, None) for r in rows]

        entries = []
        for row, grp in units:
            if is_agg:
                state.rows = grp
                if having is not None and not truth(having(row)):
                    continue
            out = tuple(f(row) for f in out_fns)
            keys = [out[pos] if fn is None else fn(row) for fn, pos, _ in order]
            entries.append((out, keys))

        if st["distinct"]:
            seen, kept = set(), []
            for out, keys in entries:
                if out not in seen:
                    seen.add(out)
                    kept.append((out, keys))
            entries = kept
        for k in range(len(order) - 1, -1, -1):
            col = [e[1][k] for e in entries]
            if len({isnum(v) for v in col if v is not None}) > 1:
                raise ExecutionError("cannot order numbers and text together")
            entries.sort(key=lambda e, k=k: (e[1][k] is not None, e[1][k] if e[1][k] is not None else 0),
                         reverse=order[k][2])
        result = [e[0] for e in entries]
        if st["offset"]:
            result = result[st["offset"]:]
        if st["limit"] is not None:
            result = result[:st["limit"]]
        return result, names

    @staticmethod
    def _declared_name(scope, idx):
        for (_, t), off in zip(scope.tables, scope.offsets):
            if off <= idx < off + len(t.columns):
                return t.columns[idx - off].name
        raise AssertionError(idx)


def connect(path=None):
    """Open (or create lazily) a database; ``path`` may be a str or path-like."""
    return Database(path)
