"""The Database: statement execution, transactions and persistence."""
import os

from . import storage
from .errors import ExecutionError
from .expr import Resolver, Scope, ev, has_agg, truth
from .model import Column, Table, coerce
from .parser import parse_one, parse_script


class Database:
    """An in-memory SQL database, optionally backed by a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = os.fspath(path) if path is not None else None
        self._tables = {}
        self._txn = None
        if self._path is not None and os.path.exists(self._path):
            self._tables = storage.load(self._path)

    # ---- public API ----
    def execute(self, sql):
        """Execute exactly one statement; returns rows for SELECT, else []."""
        _check_text(sql)
        return self._run(_parsed(parse_one, sql))

    def executescript(self, sql):
        """Parse all statements, then run them; returns the last result."""
        _check_text(sql)
        result = []
        for stmt in _parsed(parse_script, sql):
            result = self._run(stmt)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._tables = self._txn
            self._txn = None
            self.in_transaction = False

    # ---- dispatch ----
    def _snapshot(self):
        return {k: t.copy() for k, t in self._tables.items()}

    def _run(self, s):
        try:
            if s.kind == "select":
                rows, names = self._select(s)
                self.columns = names
                return rows
            return getattr(self, "_do_" + s.kind)(s)
        except (OverflowError, RecursionError) as e:
            raise ExecutionError(f"evaluation failed: {e}") from e

    def _mutating(self, fn, s):
        """Run a state-changing statement atomically, persisting afterwards."""
        snap = self._snapshot()
        try:
            fn(s)
            if not self.in_transaction:
                self._save()
        except (Exception, RecursionError):
            self._tables = snap
            raise
        return []

    def _save(self):
        if self._path is not None:
            storage.save(self._path, self._tables)

    # ---- transactions ----
    def _do_begin(self, s):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._txn = self._snapshot()
        self.in_transaction = True
        return []

    def _do_commit(self, s):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._save()
        self._txn = None
        self.in_transaction = False
        return []

    def _do_rollback(self, s):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._tables = self._txn
        self._txn = None
        self.in_transaction = False
        return []

    # ---- DDL ----
    def _do_create(self, s):
        return self._mutating(self._create, s)

    def _create(self, s):
        if s.name.lower() in self._tables:
            if s.if_not_exists:
                return
            raise ExecutionError(f"table already exists: {s.name}")
        cols, seen, pks = [], set(), 0
        for c in s.columns:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
            pks += c.pk
            if pks > 1:
                raise ExecutionError(f"multiple primary keys for table {s.name}")
            col = Column(c.name, c.type, c.pk, c.not_null, c.unique, None)
            if c.has_default:
                col.default = coerce(s.name, col, c.default)
            cols.append(col)
        self._tables[s.name.lower()] = Table(s.name, cols)

    def _do_drop(self, s):
        return self._mutating(self._drop, s)

    def _drop(self, s):
        if s.name.lower() not in self._tables:
            if s.if_exists:
                return
            raise ExecutionError(f"no such table: {s.name}")
        del self._tables[s.name.lower()]

    # ---- DML ----
    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    def _do_insert(self, s):
        return self._mutating(self._insert, s)

    def _insert(self, s):
        t = self._table(s.name)
        if s.columns is None:
            targets = list(range(len(t.columns)))
        else:
            targets, seen = [], set()
            for name in s.columns:
                i = t.index(name)
                if i is None:
                    raise ExecutionError(f"no such column: {name}")
                if i in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(i)
                targets.append(i)
        res = Resolver(Scope())
        rows = [[res.bind(e) for e in row] for row in s.rows]
        uniq = {i: {r[i] for r in t.rows if r[i] is not None}
                for i, c in enumerate(t.columns) if c.unique}
        for row in rows:
            if len(row) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(row)}")
            vals = [c.default for c in t.columns]
            for i, e in zip(targets, row):
                vals[i] = ev(e, (), None)
            vals = [coerce(t.name, c, v) for c, v in zip(t.columns, vals)]
            for i, seen in uniq.items():
                if vals[i] is not None and vals[i] in seen:
                    raise ExecutionError(
                        f"UNIQUE constraint failed: {t.name}.{t.columns[i].name}")
            for i, seen in uniq.items():
                if vals[i] is not None:
                    seen.add(vals[i])
            t.rows.append(tuple(vals))

    def _single_scope(self, t):
        sc = Scope()
        sc.add(t.name, t)
        return Resolver(sc)

    def _do_update(self, s):
        return self._mutating(self._update, s)

    def _update(self, s):
        t = self._table(s.name)
        res = self._single_scope(t)
        sets, seen = [], set()
        for name, e in s.sets:
            i = t.index(name)
            if i is None:
                raise ExecutionError(f"no such column: {name}")
            if i in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(i)
            sets.append((i, res.bind(e)))
        sets.sort(key=lambda p: p[0])
        where = res.bind(s.where) if s.where is not None else None
        new_rows = []
        for row in t.rows:
            if where is not None and truth(ev(where, row, None)) is not True:
                new_rows.append(row)
                continue
            vals = list(row)
            for i, e in sets:
                vals[i] = coerce(t.name, t.columns[i], ev(e, row, None))
            new_rows.append(tuple(vals))
        for i in sorted(seen):
            c = t.columns[i]
            if c.unique:
                vals = [r[i] for r in new_rows if r[i] is not None]
                if len(set(vals)) != len(vals):
                    raise ExecutionError(f"UNIQUE constraint failed: {t.name}.{c.name}")
        t.rows = new_rows

    def _do_delete(self, s):
        return self._mutating(self._delete, s)

    def _delete(self, s):
        t = self._table(s.name)
        if s.where is None:
            t.rows = []
            return
        where = self._single_scope(t).bind(s.where)
        t.rows = [r for r in t.rows if truth(ev(where, r, None)) is not True]

    # ---- SELECT ----
    def _select(self, s):
        scope = Scope()
        rows = [()]
        if s.refs:
            for idx, (name, alias) in enumerate(s.refs):
                t = self._table(name)
                scope.add(alias or name, t)
                if idx == 0:
                    rows = list(t.rows)
                    continue
                kind, on_raw = s.joins[idx - 1]
                on = Resolver(scope).bind(on_raw)
                nulls = (None,) * len(t.columns)
                out = []
                for left in rows:
                    hit = False
                    for right in t.rows:
                        cand = left + right
                        if truth(ev(on, cand, None)) is True:
                            out.append(cand)
                            hit = True
                    if not hit and kind == "left":
                        out.append(left + nulls)
                rows = out
        plain = Resolver(scope)
        if s.where is not None:
            where = plain.bind(s.where)
            rows = [r for r in rows if truth(ev(where, r, None)) is True]

        # classify ORDER BY items against the output list
        order_exprs = []
        out_aliases = {}
        # output item expansion (names resolved later for aggregates)
        outputs = []  # (raw expr or ('colidx', i), name)
        for it in s.items:
            if it.star:
                matched = False
                for q, t, off in scope.entries:
                    if it.qualifier is None or q == it.qualifier.lower():
                        matched = True
                        for i, c in enumerate(t.columns):
                            outputs.append((("bound", ("col", off + i)), c.name, None))
                if not matched:
                    raise ExecutionError(
                        f"no such table: {it.qualifier}" if it.qualifier else "no tables specified")
            else:
                if it.alias is not None:
                    name = it.alias
                    out_aliases.setdefault(it.alias.lower(), len(outputs))
                elif it.expr[0] == "col":
                    name = None
                else:
                    name = it.text
                outputs.append((("raw", it.expr), name, it))
        for e, desc in s.order:
            if e[0] == "lit" and type(e[1]) is int:
                if not 1 <= e[1] <= len(outputs):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                order_exprs.append((("out", e[1] - 1), desc))
            elif e[0] == "col" and e[1] is None and e[2].lower() in out_aliases:
                order_exprs.append((("out", out_aliases[e[2].lower()]), desc))
            else:
                order_exprs.append((("raw", e), desc))

        is_agg = bool(s.group) or s.having is not None or any(
            has_agg(o[0][1]) for o in outputs if o[0][0] == "raw") or any(
            has_agg(k[1]) for k, _ in order_exprs if k[0] == "raw")
        group_bound = [plain.bind(g) for g in s.group]
        if is_agg:
            gcols = {g[1] for g in group_bound if g[0] == "col"}
            res = Resolver(scope, allow_agg=True, group_cols=gcols)
        else:
            res = Resolver(scope)

        def bind_out(o):
            if o[0] == "raw":
                return res.bind(o[1])
            if is_agg and o[1][1] not in gcols:
                raise ExecutionError("column must appear in GROUP BY or an aggregate")
            return o[1]

        out_nodes = [bind_out(o[0]) for o in outputs]
        names = []
        for o in outputs:
            if o[1] is not None:
                names.append(o[1])
            else:  # plain column reference: declared name
                names.append(_declared_name(scope, o[2].expr))
        having = res.bind(s.having) if s.having is not None else None
        keys = [(("out", k[1]) if k[0] == "out" else ("expr", res.bind(k[1])), d)
                for k, d in order_exprs]

        # contexts: (representative row, group rows)
        if is_agg:
            if s.group:
                groups = {}
                for r in rows:
                    groups.setdefault(tuple(ev(g, r, None) for g in group_bound), []).append(r)
                ctxs = [(g[0], g) for g in groups.values()]
            else:
                ctxs = [(rows[0] if rows else (None,) * scope.width, rows)]
            if having is not None:
                ctxs = [c for c in ctxs if truth(ev(having, c[0], c[1])) is True]
        else:
            ctxs = [(r, None) for r in rows]

        result = [(tuple(ev(n, c[0], c[1]) for n in out_nodes), c) for c in ctxs]
        if s.distinct:
            seen, kept = set(), []
            for vals, c in result:
                if vals not in seen:
                    seen.add(vals)
                    kept.append((vals, c))
            result = kept
        for pos in range(len(keys) - 1, -1, -1):
            kind, x = keys[pos][0]
            kv = [vals[x] if kind == "out" else ev(x, c[0], c[1]) for vals, c in result]
            if len({isinstance(v, str) for v in kv if v is not None}) > 1:
                raise ExecutionError("cannot order numbers and text together")
            order = sorted(range(len(result)), key=lambda i: (False, 0) if kv[i] is None else (True, kv[i]),
                           reverse=keys[pos][1])
            result = [result[i] for i in order]
        out = [vals for vals, _ in result]
        if s.offset is not None:
            out = out[s.offset:]
        if s.limit is not None:
            out = out[:s.limit]
        return out, names


def _declared_name(scope, expr):
    idx = scope.lookup(expr[1], expr[2])
    for _, t, off in scope.entries:
        if off <= idx < off + len(t.columns):
            return t.columns[idx - off].name


def _parsed(parser, sql):
    try:
        return parser(sql)
    except RecursionError as e:
        raise ExecutionError("statement is nested too deeply") from e


def _check_text(sql):
    if not isinstance(sql, str):
        raise TypeError("SQL must be a str")
