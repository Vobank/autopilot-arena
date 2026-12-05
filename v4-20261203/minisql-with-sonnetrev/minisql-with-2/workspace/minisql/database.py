"""The Database: statement execution, transactions and persistence."""
import os

from . import storage
from .errors import ExecutionError
from .evaluator import (Scope, bind, check_grouped, contains_agg, ev, is_number,
                        truthy)
from .parser import parse_one, parse_script
from .storage import Column, Table, check_value, unique_error

_NO_WRITE = ("select", "begin", "commit", "rollback")


class Database:
    """An in-memory SQL database, optionally backed by a file.

    ``execute``/``executescript`` run SQL text; after a SELECT, ``columns`` holds the
    result column names. Tables are immutable values replaced on change, so a failed
    statement (or ROLLBACK) just restores the previous ``tables`` dict.
    """

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._path = None if path is None else os.fspath(path)
        self._snapshot = None
        self._tables = storage.load(self._path) if self._path is not None else {}

    # -- public API ----------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; returns the rows of a SELECT, else ``[]``."""
        _check_text(sql)
        return self._run([self._parse(parse_one, sql)])

    def executescript(self, sql):
        """Parse all statements, then run them; returns the last statement's rows."""
        _check_text(sql)
        return self._run(self._parse(parse_script, sql))

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._tables = self._snapshot
            self._snapshot = None
            self.in_transaction = False

    @staticmethod
    def _parse(parser, sql):
        try:
            return parser(sql)
        except RecursionError:
            raise ExecutionError("statement is nested too deeply") from None

    # -- running -------------------------------------------------------
    def _run(self, stmts):
        result = []
        for st in stmts:
            saved = dict(self._tables)
            try:
                result = getattr(self, "_do_" + st.kind)(st)
                if st.kind not in _NO_WRITE and not self.in_transaction:
                    self._save()
            except (OverflowError, ValueError, ZeroDivisionError, RecursionError) as e:
                self._tables = saved
                raise ExecutionError(f"evaluation error: {e}") from e
            except BaseException:
                self._tables = saved
                raise
        return result

    def _save(self):
        if self._path is not None:
            storage.write_atomic(self._path, storage.dump(self._tables.values()))

    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- transactions --------------------------------------------------
    def _do_begin(self, st):
        if self.in_transaction:
            raise ExecutionError("cannot start a transaction within a transaction")
        self._snapshot = dict(self._tables)
        self.in_transaction = True
        return []

    def _do_commit(self, st):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._save()  # on failure the transaction stays open
        self._snapshot = None
        self.in_transaction = False
        return []

    def _do_rollback(self, st):
        if not self.in_transaction:
            raise ExecutionError("no transaction is active")
        self._tables = self._snapshot
        self._snapshot = None
        self.in_transaction = False
        return []

    # -- DDL -----------------------------------------------------------
    def _do_create(self, st):
        if st.name.lower() in self._tables:
            if st.if_not_exists:
                return []
            raise ExecutionError(f"table already exists: {st.name}")
        cols, seen = [], set()
        for c in st.columns:
            if c.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {c.name}")
            seen.add(c.name.lower())
            col = Column(c.name, c.type, c.pk, c.not_null or c.pk, c.unique or c.pk)
            default = storage.coerce(col, c.default)
            cols.append(Column(c.name, c.type, c.pk, col.not_null, col.unique, default))
        if sum(c.primary_key for c in cols) > 1:
            raise ExecutionError(f"multiple primary keys for table {st.name}")
        self._tables[st.name.lower()] = Table(st.name, tuple(cols), [])
        return []

    def _do_drop(self, st):
        if st.name.lower() not in self._tables:
            if st.if_exists:
                return []
            raise ExecutionError(f"no such table: {st.name}")
        del self._tables[st.name.lower()]
        return []

    # -- DML -----------------------------------------------------------
    def _do_insert(self, st):
        t = self._table(st.table)
        if st.columns is None:
            targets = list(range(len(t.columns)))
        else:
            targets, seen = [], set()
            for name in st.columns:
                i = t.index_of(name)
                if i is None:
                    raise ExecutionError(f"no such column: {name}")
                if i in seen:
                    raise ExecutionError(f"duplicate column name: {name}")
                seen.add(i)
                targets.append(i)
        empty = Scope([])
        rows = [[bind(e, empty) for e in row] for row in st.rows]
        uniq = _UniqueIndex(t, t.rows)
        new_rows = list(t.rows)
        for exprs in rows:
            if len(exprs) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(exprs)}")
            new = [c.default for c in t.columns]
            for i, e in zip(targets, exprs):
                new[i] = ev(e, [], None)
            new = [check_value(t, c, v) for c, v in zip(t.columns, new)]
            uniq.add(new)
            new_rows.append(new)
        self._tables[t.key] = Table(t.name, t.columns, new_rows)
        return []

    def _do_update(self, st):
        t = self._table(st.table)
        scope = Scope([(t.key, t, 0)])
        targets, seen = [], set()
        for name, expr in st.sets:
            i = t.index_of(name)
            if i is None:
                raise ExecutionError(f"no such column: {name}")
            if i in seen:
                raise ExecutionError(f"duplicate column name: {name}")
            seen.add(i)
            targets.append((i, bind(expr, scope)))
        where = bind(st.where, scope) if st.where is not None else None
        new_rows = []
        for row in t.rows:
            if where is not None and not truthy(ev(where, row, None)):
                new_rows.append(row)
                continue
            new = list(row)
            for i, e in targets:
                new[i] = check_value(t, t.columns[i], ev(e, row, None))
            new_rows.append(new)
        for i, col in enumerate(t.columns):
            if col.unique:
                seen_vals = set()
                for r in new_rows:
                    if r[i] is not None:
                        if r[i] in seen_vals:
                            raise unique_error(t, col)
                        seen_vals.add(r[i])
        self._tables[t.key] = Table(t.name, t.columns, new_rows)
        return []

    def _do_delete(self, st):
        t = self._table(st.table)
        where = bind(st.where, Scope([(t.key, t, 0)])) if st.where is not None else None
        kept = [r for r in t.rows if where is not None and not truthy(ev(where, r, None))]
        self._tables[t.key] = Table(t.name, t.columns, kept)
        return []

    # -- SELECT --------------------------------------------------------
    def _do_select(self, st):
        scope, joins = self._build_scope(st)
        entries = scope.entries
        items, aliases = self._select_items(st, scope)
        group = [bind(g, scope) for g in st.group]
        having = bind(st.having, scope, agg_ok=True) if st.having is not None else None
        order = self._order_items(st, scope, items, aliases)
        where = bind(st.where, scope) if st.where is not None else None

        exprs = [e for e, _ in items] + [o[1] for o in order if o[0] == "expr"]
        if having is not None:
            exprs.append(having)
        aggregate = bool(group) or having is not None or any(contains_agg(e) for e in exprs)
        if aggregate:
            allowed = {g[1] for g in group if g[0] == "slot"}
            for e in exprs:
                check_grouped(e, allowed)

        rows = self._from_rows(entries, joins)
        if where is not None:
            rows = [r for r in rows if truthy(ev(where, r, None))]

        if aggregate:
            groups = {}
            if group:
                for r in rows:
                    groups.setdefault(tuple(ev(g, r, None) for g in group), []).append(r)
            else:
                groups[()] = rows
            sources = [(grp[0] if grp else None, grp) for grp in groups.values()]
            if having is not None:
                sources = [s for s in sources if truthy(ev(having, s[0], s[1]))]
        else:
            sources = [(r, None) for r in rows]
        results = [(tuple(ev(e, rep, grp) for e, _ in items), rep, grp)
                   for rep, grp in sources]

        if st.distinct:
            seen, unique = set(), []
            for res in results:
                if res[0] not in seen:
                    seen.add(res[0])
                    unique.append(res)
            results = unique
        if order:
            results = _sort(results, order)
        out = [r[0] for r in results]
        if st.offset:
            out = out[st.offset:]
        if st.limit is not None:
            out = out[:st.limit]
        self.columns = [name for _, name in items]
        return out

    def _build_scope(self, st):
        entries, seen, offset = [], set(), 0
        for ref in st.tables:
            t = self._table(ref.name)
            q = (ref.alias or ref.name).lower()
            if q in seen:
                raise ExecutionError(f"table name specified more than once: {q}")
            seen.add(q)
            entries.append((q, t, offset))
            offset += len(t.columns)
        scope = Scope(entries)
        joins = [(bind(ref.on, Scope(entries[:k + 1])), ref.left)
                 for k, ref in enumerate(st.tables) if k > 0]
        return scope, joins

    def _select_items(self, st, scope):
        """Return ([(bound expr, output name)], {lower alias: output index})."""
        items, aliases = [], {}
        for it in st.items:
            if it.kind == "expr":
                node = bind(it.expr, scope, agg_ok=True)
                if it.alias is not None:
                    aliases.setdefault(it.alias.lower(), len(items))
                    name = it.alias
                elif node[0] == "slot":
                    name = scope.flat[node[1]].name
                else:
                    name = it.text
                items.append((node, name))
                continue
            if not scope.entries:
                raise ExecutionError("no tables specified")
            chosen = scope.entries
            if it.qualifier is not None:
                chosen = [e for e in scope.entries if e[0] == it.qualifier.lower()]
                if not chosen:
                    raise ExecutionError(f"no such table: {it.qualifier}")
            for _, t, off in chosen:
                items.extend((("slot", off + i), c.name) for i, c in enumerate(t.columns))
        return items, aliases

    def _order_items(self, st, scope, items, aliases):
        """Each ORDER BY item becomes ('out', index, desc) or ('expr', node, desc)."""
        order = []
        for e, desc in st.order:
            if e[0] == "lit" and type(e[1]) is int:
                if not 1 <= e[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                order.append(("out", e[1] - 1, desc))
            elif e[0] == "col" and e[1] is None and e[2].lower() in aliases:
                order.append(("out", aliases[e[2].lower()], desc))
            else:
                order.append(("expr", bind(e, scope, agg_ok=True), desc))
        return order

    @staticmethod
    def _from_rows(entries, joins):
        if not entries:
            return [[]]
        rows = entries[0][1].rows
        for (on, left), (_, right, _) in zip(joins, entries[1:]):
            joined = []
            nulls = [None] * len(right.columns)
            for lrow in rows:
                matched = False
                for rrow in right.rows:
                    combined = lrow + rrow
                    if truthy(ev(on, combined, None)):
                        joined.append(combined)
                        matched = True
                if left and not matched:
                    joined.append(lrow + nulls)
            rows = joined
        return rows


class _UniqueIndex:
    """Tracks the values of UNIQUE columns across existing and newly added rows."""

    def __init__(self, table, rows):
        self.table = table
        self.cols = [(i, c) for i, c in enumerate(table.columns) if c.unique]
        self.seen = {i: {r[i] for r in rows if r[i] is not None} for i, _ in self.cols}

    def add(self, row):
        for i, col in self.cols:
            if row[i] is not None and row[i] in self.seen[i]:
                raise unique_error(self.table, col)
        for i, _ in self.cols:
            if row[i] is not None:
                self.seen[i].add(row[i])


def _sort(results, order):
    """Stable multi-key sort; NULL first; mixed numbers/text in a key is an error."""
    keyed = []
    for res in results:
        keys = []
        for kind, ref, _ in order:
            keys.append(res[0][ref] if kind == "out" else ev(ref, res[1], res[2]))
        keyed.append((keys, res))
    for pos in range(len(order)):
        vals = [k[0][pos] for k in keyed if k[0][pos] is not None]
        if any(isinstance(v, str) for v in vals) and any(is_number(v) for v in vals):
            raise ExecutionError("cannot compare number with text in ORDER BY")
    for pos in reversed(range(len(order))):
        keyed.sort(key=lambda k, p=pos: (0, 0) if k[0][p] is None else (1, k[0][p]),
                   reverse=order[pos][2])
    return [res for _, res in keyed]


def _check_text(sql):
    if not isinstance(sql, str):
        raise TypeError("SQL must be a str")
