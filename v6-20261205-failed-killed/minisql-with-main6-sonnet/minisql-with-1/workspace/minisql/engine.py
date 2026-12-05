"""Statement execution."""
import os

from . import storage
from .errors import ExecutionError
from .expr import Compiler, has_aggregate, truth
from .model import Column, Table, coerce
from .parser import parse_all, parse_one


class Scope:
    """Columns of the joined source row: entries (qualifier, name, declared), all lower-case
    except the declared name."""

    def __init__(self, cols=()):
        self.cols = list(cols)

    def resolve(self, qual, name):
        n = name.lower()
        q = qual.lower() if qual is not None else None
        hits = [i for i, c in enumerate(self.cols) if c[1] == n and (q is None or c[0] == q)]
        shown = name if qual is None else f"{qual}.{name}"
        if not hits:
            raise ExecutionError(f"no such column: {shown}")
        if len(hits) > 1:
            raise ExecutionError(f"ambiguous column name: {shown}")
        return hits[0]


def _sort_key(v):
    return (0, 0) if v is None else (2, v) if isinstance(v, str) else (1, v)


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self.path = None if path is None else os.fspath(path)
        self._snapshot = None
        # name.lower() -> Table; replaced wholesale (never mutated) so snapshots are cheap.
        self.tables = storage.load(self.path) if self.path is not None else {}

    # -- public API
    def execute(self, sql):
        """Run exactly one statement; returns rows for SELECT, else []."""
        self._check_text(sql)
        return self._run(parse_one(sql))

    def executescript(self, sql):
        """Parse all statements, then run them; returns the last result."""
        self._check_text(sql)
        result = []
        for st in parse_all(sql):
            result = self._run(st)
        return result

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._rollback()

    @staticmethod
    def _check_text(sql):
        if not isinstance(sql, str):
            raise TypeError("sql must be a str")

    # -- dispatch
    def _run(self, st):
        try:
            if st.kind == "select":
                rows, cols = self._select(st)
                self.columns = cols
                return rows
            before = self.tables
            result = getattr(self, "_" + st.kind)(st)
            if st.kind not in ("begin", "rollback", "commit"):
                self._autosave(before)
            return result
        except ExecutionError:
            raise
        except (ArithmeticError, ValueError, RecursionError) as e:
            raise ExecutionError(f"evaluation failed: {e}") from e

    def _autosave(self, before):
        if self.path is not None and not self.in_transaction:
            try:
                storage.save(self.path, self.tables)
            except ExecutionError:
                self.tables = before
                raise

    # -- transactions
    def _begin(self, st):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self.in_transaction = True
        self._snapshot = self.tables
        return []

    def _commit(self, st):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        if self.path is not None:
            storage.save(self.path, self.tables)
        self.in_transaction = False
        self._snapshot = None
        return []

    def _rollback(self, st=None):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self.tables = self._snapshot
        self.in_transaction = False
        self._snapshot = None
        return []

    # -- DDL
    def _create(self, st):
        key = st.name.lower()
        if key in self.tables:
            if st.if_not_exists:
                return []
            raise ExecutionError(f"table already exists: {st.name}")
        cols, seen, pk = [], set(), False
        for c in st.columns:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
            if c.primary_key:
                if pk:
                    raise ExecutionError(f"multiple primary keys for table {st.name}")
                pk = True
            col = Column(c.name, c.type, c.primary_key, c.not_null, c.unique)
            col.default = coerce(col, c.default)
            cols.append(col)
        self.tables = {**self.tables, key: Table(st.name, cols, [])}
        return []

    def _drop(self, st):
        key = st.name.lower()
        if key not in self.tables:
            if st.if_exists:
                return []
            raise ExecutionError(f"no such table: {st.name}")
        self.tables = {k: t for k, t in self.tables.items() if k != key}
        return []

    # -- DML
    def _table(self, name):
        t = self.tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    @staticmethod
    def _table_scope(t):
        return Scope((t.name.lower(), c.name.lower(), c.name) for c in t.columns)

    @staticmethod
    def _column_index(t, name):
        for i, c in enumerate(t.columns):
            if c.name.lower() == name.lower():
                return i
        raise ExecutionError(f"no such column: {name}")

    @staticmethod
    def _unique_error(t, i):
        return ExecutionError(f"UNIQUE constraint failed: {t.name}.{t.columns[i].name}")

    def _check_not_null(self, t, i, v):
        if v is None and t.columns[i].not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {t.name}.{t.columns[i].name}")

    def _insert(self, st):
        t = self._table(st.table)
        if st.columns is None:
            targets = list(range(len(t.columns)))
        else:
            targets, seen = [], set()
            for name in st.columns:
                i = self._column_index(t, name)
                if i in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(i)
                targets.append(i)
        comp = Compiler(Scope())
        compiled = [[comp.compile(e) for e in row] for row in st.rows]
        uniq = [i for i, c in enumerate(t.columns) if c.unique]
        seen_vals = {i: {r[i] for r in t.rows if r[i] is not None} for i in uniq}
        rows = list(t.rows)
        for fs in compiled:
            if len(fs) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(fs)}")
            given = dict(zip(targets, (f((), None) for f in fs)))
            row = []
            for i, c in enumerate(t.columns):
                v = coerce(c, given[i] if i in given else c.default)
                self._check_not_null(t, i, v)
                row.append(v)
            for i in uniq:
                v = row[i]
                if v is not None:
                    if v in seen_vals[i]:
                        raise self._unique_error(t, i)
                    seen_vals[i].add(v)
            rows.append(tuple(row))
        self.tables = {**self.tables, st.table.lower(): Table(t.name, t.columns, rows)}
        return []

    def _update(self, st):
        t = self._table(st.table)
        scope = self._table_scope(t)
        targets, seen = [], set()
        for name, _ in st.sets:
            i = self._column_index(t, name)
            if i in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(i)
            targets.append(i)
        comp = Compiler(scope)
        fs = [comp.compile(e) for _, e in st.sets]
        where = comp.compile(st.where) if st.where is not None else None
        order = sorted(range(len(targets)), key=lambda k: targets[k])
        rows = []
        for row in t.rows:
            if where is not None and not truth(where(row, None)):
                rows.append(row)
                continue
            new = list(row)
            vals = [f(row, None) for f in fs]
            for k in order:
                i = targets[k]
                v = coerce(t.columns[i], vals[k])
                self._check_not_null(t, i, v)
                new[i] = v
            rows.append(tuple(new))
        for i in sorted(seen):
            if t.columns[i].unique:
                vals = [r[i] for r in rows if r[i] is not None]
                if len(set(vals)) != len(vals):
                    raise self._unique_error(t, i)
        self.tables = {**self.tables, st.table.lower(): Table(t.name, t.columns, rows)}
        return []

    def _delete(self, st):
        t = self._table(st.table)
        if st.where is None:
            rows = []
        else:
            where = Compiler(self._table_scope(t)).compile(st.where)
            rows = [r for r in t.rows if not truth(where(r, None))]
        self.tables = {**self.tables, st.table.lower(): Table(t.name, t.columns, rows)}
        return []

    # -- SELECT
    def _select(self, st):
        refs = [] if st.from_ is None else [st.from_] + [j.table for j in st.joins]
        sources, quals, cols, ranges = [], set(), [], []
        for ref in refs:
            t = self._table(ref.name)
            q = ref.alias or ref.name
            if q.lower() in quals:
                raise ExecutionError(f"table name specified more than once: {q}")
            quals.add(q.lower())
            ranges.append((q.lower(), len(cols)))
            cols.extend((q.lower(), c.name.lower(), c.name) for c in t.columns)
            sources.append(t)
        scope = Scope(cols)
        ons = []
        for k, j in enumerate(st.joins):
            partial = Scope(cols[:ranges[k + 1][1] + len(sources[k + 1].columns)])
            ons.append(Compiler(partial).compile(j.on))
        plain = Compiler(scope)
        where = plain.compile(st.where) if st.where is not None else None

        # output items
        items = []  # (name, ast, explicit_alias)
        for it in st.items:
            if not it.star:
                if it.expr[0] == "col" and not it.alias:
                    name = cols[scope.resolve(it.expr[1], it.expr[2])][2]
                else:
                    name = it.alias or it.text
                items.append((name, it.expr, it.alias))
                continue
            if not sources:
                raise ExecutionError("no tables specified")
            hit = False
            for (q, _), t in zip(ranges, sources):
                if it.qual is None or it.qual.lower() == q:
                    hit = True
                    items.extend((c.name, ("col", q, c.name), None) for c in t.columns)
            if not hit:
                raise ExecutionError(f"no such table: {it.qual}")
        aliases = {}
        for i, (_, _, alias) in enumerate(items):
            if alias:
                aliases.setdefault(alias.lower(), i)

        order = []  # (kind, payload, desc)
        for o in st.order:
            e = o.expr
            if e[0] == "lit" and type(e[1]) is int:
                if not 1 <= e[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                order.append(("pos", e[1] - 1, o.desc))
            elif e[0] == "col" and e[1] is None and e[2].lower() in aliases:
                order.append(("pos", aliases[e[2].lower()], o.desc))
            else:
                order.append(("expr", e, o.desc))

        is_agg = bool(st.group) or st.having is not None or any(
            has_aggregate(a) for _, a, _ in items) or any(
            has_aggregate(p) for k, p, _ in order if k == "expr")
        group_fs = [plain.compile(g) for g in st.group]
        if is_agg:
            gcols = {scope.resolve(g[1], g[2]) for g in st.group if g[0] == "col"}
            comp = Compiler(scope, gcols)
        else:
            comp = plain
        item_fs = [comp.compile(a) for _, a, _ in items]
        having = comp.compile(st.having) if st.having is not None else None
        key_fs = [None if k == "pos" else comp.compile(p) for k, p, _ in order]

        # rows
        rows = [()] if not sources else list(sources[0].rows)
        for k, j in enumerate(st.joins):
            right, on, joined = sources[k + 1].rows, ons[k], []
            nulls = (None,) * len(sources[k + 1].columns)
            for left in rows:
                matched = False
                for r in right:
                    combined = left + r
                    if truth(on(combined, None)):
                        joined.append(combined)
                        matched = True
                if not matched and j.left:
                    joined.append(left + nulls)
            rows = joined
        if where is not None:
            rows = [r for r in rows if truth(where(r, None))]

        # entries: (source row, group)
        if is_agg:
            if st.group:
                groups = {}
                for r in rows:
                    groups.setdefault(tuple(f(r, None) for f in group_fs), []).append(r)
                glist = list(groups.values())
            else:
                glist = [rows]
            blank = (None,) * len(cols)
            entries = [(g[0] if g else blank, g) for g in glist]
            if having is not None:
                entries = [e for e in entries if truth(having(*e))]
        else:
            entries = [(r, None) for r in rows]

        out = []
        for e in entries:
            vals = tuple(f(*e) for f in item_fs)
            keys = [vals[p] if k == "pos" else f(*e)
                    for (k, p, _), f in zip(order, key_fs)]
            out.append((vals, keys))
        if st.distinct:
            seen, kept = set(), []
            for o in out:
                if o[0] not in seen:
                    seen.add(o[0])
                    kept.append(o)
            out = kept
        for pos in range(len(order) - 1, -1, -1):
            kinds = {isinstance(o[1][pos], str) for o in out if o[1][pos] is not None}
            if len(kinds) > 1:
                raise ExecutionError("cannot order mixed numbers and text")
            out.sort(key=lambda o: _sort_key(o[1][pos]), reverse=order[pos][2])
        result = [o[0] for o in out]
        if st.limit is not None:
            result = result[st.offset or 0:][:st.limit]
        return result, [n for n, _, _ in items]
