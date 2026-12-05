"""Database: statement execution, transactions and persistence."""
import os
from functools import cmp_to_key  # noqa: F401  (kept for clarity of sort strategy)

from . import storage
from .errors import ExecutionError
from .expr import Scope, evaluate, has_agg, is_num, keep, refs_outside_agg, resolve
from .parser import parse
from .storage import Column, Table


def _tname(v):
    return "INTEGER" if isinstance(v, int) else "REAL" if isinstance(v, float) else "TEXT"


def _coerce(col, v):
    """Type check a value for storing in ``col`` (NOT NULL is checked by the caller)."""
    if v is None:
        return None
    ok = {"INTEGER": isinstance(v, int), "REAL": is_num(v), "TEXT": isinstance(v, str)}[col.type]
    if not ok:
        raise ExecutionError(f"type mismatch for column {col.name}: expected {col.type}, got {_tname(v)}")
    return float(v) if col.type == "REAL" else v


def _check_row(table, row, assigned=None):
    out = list(row)
    for i, c in enumerate(table.columns):
        if assigned is not None and i not in assigned:
            continue
        out[i] = _coerce(c, out[i])
        if out[i] is None and (c.not_null or c.primary_key):
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{c.name}")
    return out


def _check_unique(table, rows):
    for i, c in enumerate(table.columns):
        if c.unique or c.primary_key:
            seen = set()
            for r in rows:
                if r[i] is not None:
                    if r[i] in seen:
                        raise ExecutionError(f"UNIQUE constraint failed: {table.name}.{c.name}")
                    seen.add(r[i])


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._tables = {}
        self._snapshot = None
        self._path = os.fspath(path) if path is not None else None
        if self._path is not None and os.path.exists(self._path):
            self._tables = storage.load(self._path)

    # -- public API
    def execute(self, sql):
        """Run exactly one statement; return its rows."""
        return self._run(parse(self._text(sql), True))

    def executescript(self, sql):
        """Parse all statements, then run them in order; return the last result."""
        return self._run(parse(self._text(sql), False))

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._tables, self._snapshot, self.in_transaction = self._snapshot, None, False

    # -- plumbing
    @staticmethod
    def _text(sql):
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")
        return sql

    def _run(self, stmts):
        result = []
        for st in stmts:
            result = self._run_one(st)
        return result

    def _run_one(self, st):
        saved = self._tables
        kind = st["type"]
        try:
            rows = getattr(self, "_do_" + kind)(st)
            if kind != "select" and kind != "commit" and not self.in_transaction and self._path:
                storage.save(self._path, self._tables)
        except (OverflowError, RecursionError) as e:
            self._tables = saved
            raise ExecutionError(str(e) or type(e).__name__) from e
        except BaseException:
            self._tables = saved
            raise
        if kind == "select":
            rows, self.columns = rows
        return rows

    def _find(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- transactions
    def _do_begin(self, st):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._snapshot, self.in_transaction = self._tables, True
        return []

    def _do_commit(self, st):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        if self._path:
            storage.save(self._path, self._tables)
        self._snapshot, self.in_transaction = None, False
        return []

    def _do_rollback(self, st):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._tables, self._snapshot, self.in_transaction = self._snapshot, None, False
        return []

    # -- DDL
    def _do_create(self, st):
        name = st["name"]
        if name.lower() in self._tables:
            if st["if_not_exists"]:
                return []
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
                d = dict(d, not_null=True, unique=True)
            col = Column(**d)
            cols.append(Column(**dict(d, default=_coerce(col, d["default"]))))
        self._tables = {**self._tables, name.lower(): Table(name, tuple(cols))}
        return []

    def _do_drop(self, st):
        if st["name"].lower() not in self._tables:
            if st["if_exists"]:
                return []
            raise ExecutionError(f"no such table: {st['name']}")
        self._tables = {k: v for k, v in self._tables.items() if k != st["name"].lower()}
        return []

    # -- DML
    def _set(self, table):
        self._tables = {**self._tables, table.name.lower(): table}

    @staticmethod
    def _columns_of(table, names):
        idx = []
        for n in names:
            i = table.index(n)
            if i in idx:
                raise ExecutionError(f"duplicate column name: {n}")
            idx.append(i)
        return idx

    def _do_insert(self, st):
        t = self._find(st["table"])
        idx = self._columns_of(t, st["columns"]) if st["columns"] is not None else list(range(len(t.columns)))
        empty = Scope()
        exprs = [[resolve(e, empty) for e in row] for row in st["rows"]]
        rows = list(t.rows)
        for row in exprs:
            if len(row) != len(idx):
                raise ExecutionError(f"expected {len(idx)} values, got {len(row)}")
            new = [c.default for c in t.columns]
            for i, e in zip(idx, row):
                new[i] = evaluate(e, ())
            new = _check_row(t, new)
            _check_unique(t, rows + [tuple(new)])
            rows.append(tuple(new))
        self._set(t.with_rows(rows))
        return []

    def _table_scope(self, t):
        return Scope((t.name.lower(), c.name.lower(), c.name) for c in t.columns)

    def _do_update(self, st):
        t = self._find(st["table"])
        idx = self._columns_of(t, [c for c, _ in st["sets"]])
        scope = self._table_scope(t)
        rhs = [resolve(e, scope) for _, e in st["sets"]]
        where = resolve(st["where"], scope) if st["where"] else None
        order = sorted(range(len(idx)), key=lambda k: idx[k])
        rows = []
        for r in t.rows:
            if where is not None and not keep(evaluate(where, r)):
                rows.append(r)
                continue
            new = list(r)
            vals = [evaluate(e, r) for e in rhs]
            for k in order:
                new[idx[k]] = vals[k]
            rows.append(tuple(_check_row(t, new, set(idx))))
        _check_unique(t, rows)
        self._set(t.with_rows(rows))
        return []

    def _do_delete(self, st):
        t = self._find(st["table"])
        where = resolve(st["where"], self._table_scope(t)) if st["where"] else None
        rows = [r for r in t.rows if where is not None and not keep(evaluate(where, r))]
        self._set(t.with_rows(rows))
        return []

    # -- SELECT
    def _do_select(self, st):
        sources, entries = [], []
        for _, name, alias, _on in st["froms"]:
            t = self._find(name)
            q = (alias or t.name).lower()
            if any(q == s[0] for s in sources):
                raise ExecutionError(f"table name used twice in FROM: {alias or name}")
            sources.append((q, t))
            entries.extend((q, c.name.lower(), c.name) for c in t.columns)
        scope = Scope(entries)

        # output items: (resolved expr, column name, explicit alias lower or None)
        items = []
        for it in st["items"]:
            if it[0] == "star":
                off = 0
                if not sources:
                    raise ExecutionError("no tables specified")
                found = it[1] is None
                for q, t in sources:
                    if it[1] is None or q == it[1].lower():
                        found = True
                        items.extend((("ref", off + i), c.name, None) for i, c in enumerate(t.columns))
                    off += len(t.columns)
                if not found:
                    raise ExecutionError(f"no such table: {it[1]}")
            else:
                _, e, alias, text, plain = it
                re_ = resolve(e, scope, allow_agg=True)
                name = alias or (scope.entries[re_[1]][2] if plain else text)
                items.append((re_, name, alias.lower() if alias else None))

        # joins
        for k, (kind, _n, _a, on) in enumerate(st["froms"]):
            if on is not None:
                width = sum(len(t.columns) for _, t in sources[:k + 1])
                st["froms"][k] = (kind, _n, _a, resolve(on, Scope(entries[:width])))
        rows = [()] if not sources else [tuple(r) for r in sources[0][1].rows]
        for k in range(1, len(sources)):
            kind, on = st["froms"][k][0], st["froms"][k][3]
            right = sources[k][1]
            out = []
            for l in rows:
                hit = False
                for r in right.rows:
                    if keep(evaluate(on, l + r)):
                        out.append(l + r)
                        hit = True
                if not hit and kind == "left":
                    out.append(l + (None,) * len(right.columns))
            rows = out
        if st["where"] is not None:
            w = resolve(st["where"], scope)
            rows = [r for r in rows if keep(evaluate(w, r))]

        group_by = [resolve(g, scope) for g in st["group"]]
        having = resolve(st["having"], scope, allow_agg=True) if st["having"] is not None else None

        # ORDER BY targets: ('out', k) or ('expr', node)
        aliases = {}
        for k, (_, _, a) in enumerate(items):
            if a is not None:
                aliases.setdefault(a, k)
        order = []
        for e, desc in st["order"]:
            if e[0] == "lit" and isinstance(e[1], int):
                if not 1 <= e[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                order.append((("out", e[1] - 1), desc))
            elif e[0] == "col" and e[1] is None and e[2].lower() in aliases:
                order.append((("out", aliases[e[2].lower()]), desc))
            else:
                order.append((("expr", resolve(e, scope, allow_agg=True)), desc))

        agg = bool(st["group"]) or having is not None or any(has_agg(i[0]) for i in items) \
            or any(o[0][0] == "expr" and has_agg(o[0][1]) for o in order)
        if agg:
            ok = {g[1] for g in group_by if g[0] == "ref"}
            nodes = [i[0] for i in items] + ([having] if having is not None else []) + \
                [o[0][1] for o in order if o[0][0] == "expr"]
            for n in nodes:
                used = set()
                refs_outside_agg(n, used)
                if used - ok:
                    raise ExecutionError("column must appear in GROUP BY or be used in an aggregate")
            groups = {}
            for r in rows:
                groups.setdefault(tuple(evaluate(g, r) for g in group_by), []).append(r)
            if not st["group"] and not groups:
                groups[()] = []
            width = len(entries)
            units = [(g[0] if g else (None,) * width, g) for g in groups.values()]
            if having is not None:
                units = [u for u in units if keep(evaluate(having, *u))]
        else:
            units = [(r, None) for r in rows]

        result = [(tuple(evaluate(i[0], *u) for i in items), u) for u in units]
        if st["distinct"]:
            seen, uniq = set(), []
            for out, u in result:
                if out not in seen:
                    seen.add(out)
                    uniq.append((out, u))
            result = uniq
        for (kind, x), desc in reversed(order):
            keys = [out[x] if kind == "out" else evaluate(x, *u) for out, u in result]
            if len({is_num(v) for v in keys if v is not None}) > 1:
                raise ExecutionError("cannot compare numbers with text in ORDER BY")
            keyed = sorted(zip(keys, result), key=lambda p: (0, 0) if p[0] is None else (1, p[0]), reverse=desc)
            result = [r for _, r in keyed]
        out = [o for o, _ in result]
        off = st["offset"] or 0
        out = out[off:] if st["limit"] is None else out[off:off + st["limit"]]
        return out, [i[1] for i in items]
