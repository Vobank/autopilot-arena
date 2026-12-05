"""Database: statement execution, transactions and persistence."""
import os

from .errors import ExecutionError
from .expr import Ctx, aggregate, bind, ev, has_aggregate, is_num, keep
from .parser import parse_one, parse_script
from .storage import Column, Table, coerce, read_file, write_file


class Database:
    """An in-memory SQL database, optionally persisted to a file."""

    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self.path = os.fspath(path) if path is not None else None
        self.tables = read_file(self.path) if self.path is not None and os.path.exists(self.path) else {}
        self._tx_snapshot = None

    # -- public API ------------------------------------------------------
    def execute(self, sql):
        """Run exactly one statement; return its rows (SELECT) or ``[]``."""
        _check_text(sql)
        return self._guard(lambda: self._run(parse_one(sql)))

    def executescript(self, sql):
        """Parse every statement, run them in order, return the last result."""
        _check_text(sql)

        def run_all():
            result = []
            for stmt in parse_script(sql):
                result = self._run(stmt)
            return result
        return self._guard(run_all)

    def close(self):
        """Roll back an open transaction."""
        if self.in_transaction:
            self._rollback()

    # -- plumbing --------------------------------------------------------
    @staticmethod
    def _guard(fn):
        try:
            return fn()
        except (OverflowError, RecursionError, MemoryError) as e:
            raise ExecutionError(f"evaluation failed: {type(e).__name__}") from None

    def _snapshot(self):
        return {k: (t, list(t.rows)) for k, t in self.tables.items()}

    def _restore(self, snap):
        self.tables = {}
        for k, (t, rows) in snap.items():
            t.rows = list(rows)
            self.tables[k] = t

    def _rollback(self):
        self._restore(self._tx_snapshot)
        self._tx_snapshot = None
        self.in_transaction = False

    def _save(self):
        try:
            write_file(self.path, self.tables)
        except (OSError, ValueError) as e:
            raise ExecutionError(f"cannot write database file: {e}") from None

    def _table(self, name):
        t = self.tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    def _run(self, stmt):
        kind = stmt[0]
        if kind == "select":
            return self._select(stmt[1])
        if kind == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._tx_snapshot = self._snapshot()
            self.in_transaction = True
            return []
        if kind in ("commit", "rollback"):
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            if kind == "rollback":
                self._rollback()
            else:
                if self.path is not None:
                    self._save()
                self._tx_snapshot = None
                self.in_transaction = False
            return []
        persist = self.path is not None and not self.in_transaction
        snap = self._snapshot() if persist else None
        getattr(self, "_" + kind)(*stmt[1:])
        if persist:
            try:
                self._save()
            except ExecutionError:
                self._restore(snap)
                raise
        return []

    # -- DDL -------------------------------------------------------------
    def _create(self, name, if_not_exists, coldefs):
        if name.lower() in self.tables:
            if if_not_exists:
                return
            raise ExecutionError(f"table already exists: {name}")
        cols, seen, pks = [], set(), 0
        for d in coldefs:
            if d["name"].lower() in seen:
                raise ExecutionError(f"duplicate column name: {d['name']}")
            seen.add(d["name"].lower())
            if d["pk"]:
                pks += 1
                if pks > 1:
                    raise ExecutionError(f"multiple primary keys for table {name}")
            col = Column(d["name"], d["type"], d["pk"], d["not_null"] or d["pk"],
                         d["unique"] or d["pk"], None)
            cols.append(col._replace(default=coerce(col, d["default"])))
        self.tables[name.lower()] = Table(name, cols)

    def _drop(self, name, if_exists):
        if name.lower() not in self.tables:
            if if_exists:
                return
            raise ExecutionError(f"no such table: {name}")
        del self.tables[name.lower()]

    # -- DML -------------------------------------------------------------
    @staticmethod
    def _check_row(t, row):
        """Type check then NOT NULL per column, in table order; returns the stored row."""
        out = []
        for col, v in zip(t.cols, row):
            v = coerce(col, v)
            if v is None and col.not_null:
                raise ExecutionError(f"NOT NULL constraint failed: {t.name}.{col.name}")
            out.append(v)
        return tuple(out)

    def _insert(self, name, colnames, value_rows):
        t = self._table(name)
        if colnames is None:
            targets = list(range(len(t.cols)))
        else:
            targets, seen = [], set()
            for low, written in colnames:
                if low not in t.index:
                    raise ExecutionError(f"no such column: {written}")
                if low in seen:
                    raise ExecutionError(f"duplicate column name: {written}")
                seen.add(low)
                targets.append(t.index[low])
        ctx = Ctx([])
        bound = [[bind(e, ctx) for e in row] for row in value_rows]
        defaults = tuple(c.default for c in t.cols)
        uniq = [i for i, c in enumerate(t.cols) if c.unique]
        seen = {i: set(t.unique_values(i)) if len(value_rows) > 1 else t.unique_values(i) for i in uniq}
        new_rows = []
        for row in bound:
            if len(row) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(row)}")
            vals = list(defaults)
            for i, e in zip(targets, row):
                vals[i] = ev(e, (), None)
            stored = self._check_row(t, vals)
            for i in uniq:
                v = stored[i]
                if v is not None and v in seen[i]:
                    raise ExecutionError(f"UNIQUE constraint failed: {t.name}.{t.cols[i].name}")
            for i in uniq:
                if stored[i] is not None:
                    seen[i].add(stored[i])
            new_rows.append(stored)
        t.rows.extend(new_rows)
        if len(value_rows) > 1:
            t._ucache = {}

    def _update(self, name, sets, where):
        t = self._table(name)
        ctx = Ctx([(t.name.lower(), c.name.lower(), c.name) for c in t.cols])
        targets, seen = [], set()
        for (low, written), _e in sets:
            if low not in t.index:
                raise ExecutionError(f"no such column: {written}")
            if low in seen:
                raise ExecutionError(f"duplicate column name: {written}")
            seen.add(low)
            targets.append(t.index[low])
        exprs = [bind(e, ctx) for _c, e in sets]
        cond = bind(where, ctx) if where is not None else None
        changed = sorted(targets)
        new_rows = []
        for row in t.rows:
            if cond is not None and not keep(ev(cond, row, None)):
                new_rows.append(row)
                continue
            vals = list(row)
            for i, e in zip(targets, exprs):
                vals[i] = ev(e, row, None)
            new_rows.append(self._check_row(t, vals))
        for i in changed:
            if not t.cols[i].unique:
                continue
            vs = [r[i] for r in new_rows if r[i] is not None]
            if len(set(vs)) != len(vs):
                raise ExecutionError(f"UNIQUE constraint failed: {t.name}.{t.cols[i].name}")
        t.rows = new_rows

    def _delete(self, name, where):
        t = self._table(name)
        if where is None:
            t.rows = []
            return
        ctx = Ctx([(t.name.lower(), c.name.lower(), c.name) for c in t.cols])
        cond = bind(where, ctx)
        t.rows = [r for r in t.rows if not keep(ev(cond, r, None))]

    # -- SELECT ----------------------------------------------------------
    def _select(self, q):
        scope, quals, tables, bounds = [], set(), [], []
        for ref in q["from"]:
            t = self._table(ref["name"])
            qual = (ref["alias"] or ref["name"]).lower()
            if qual in quals:
                raise ExecutionError(f"table name specified more than once: {ref['alias'] or ref['name']}")
            quals.add(qual)
            tables.append(t)
            scope.extend((qual, c.name.lower(), c.name) for c in t.cols)
            bounds.append(len(scope))
        # expand * items
        items = []
        for it in q["items"]:
            if it[0] != "star":
                items.append(it)
                continue
            if it[1] is not None and it[1] not in quals:
                raise ExecutionError(f"no such table: {it[2]}")
            cols = [(i, s) for i, s in enumerate(scope) if it[1] is None or s[0] == it[1]]
            if not cols:
                raise ExecutionError("no tables specified")
            for i, (qual, low, declared) in cols:
                items.append(("expr", ("col", qual, low, declared), None, declared, True, i))
        # join ON clauses
        ons = []
        for ref, end in zip(q["from"], bounds):
            ons.append(bind(ref["on"], Ctx(scope[:end])) if ref["on"] is not None else None)
        where = bind(q["where"], Ctx(scope)) if q["where"] is not None else None
        # aggregate mode?
        is_agg = bool(q["group"]) or q["having"] is not None or any(
            has_aggregate(it[1]) for it in items) or any(has_aggregate(o[0]) for o in q["order"])
        group, group_slots = [], None
        if is_agg:
            group = [bind(g, Ctx(scope)) for g in q["group"]]
            group_slots = {g[1] for g in group if g[0] == "slot"}
        aggs = [] if is_agg else None
        ctx = Ctx(scope, aggs, group_slots)
        out_nodes, names = [], []
        for it in items:
            out_nodes.append(bind(it[1], ctx))
            if it[2] is not None:
                names.append(it[2])
            elif it[4]:
                names.append(scope[out_nodes[-1][1]][2])
            else:
                names.append(it[3])
        having = bind(q["having"], ctx) if q["having"] is not None else None
        aliases = {}
        for it, i in zip(items, range(len(items))):
            if it[2] is not None:
                aliases.setdefault(it[2].lower(), i)
        order = []  # (kind, payload, desc)
        for node, pos, ident, desc in q["order"]:
            if pos is not None:
                if not 1 <= pos <= len(items):
                    raise ExecutionError(f"ORDER BY position {pos} out of range")
                order.append(("out", pos - 1, desc))
            elif ident is not None and ident in aliases:
                order.append(("out", aliases[ident], desc))
            else:
                order.append(("expr", bind(node, ctx), desc))

        # --- execution ---
        rows = self._join_rows(q["from"], tables, ons)
        if where is not None:
            rows = [r for r in rows if keep(ev(where, r, None))]
        pairs = []  # (output tuple, context for ORDER BY expressions)
        if not is_agg:
            for r in rows:
                pairs.append((tuple(ev(n, r, None) for n in out_nodes), (r, None)))
        else:
            groups = {}
            if group:
                for r in rows:
                    groups.setdefault(tuple(ev(g, r, None) for g in group), []).append(r)
                glist = list(groups.values())
            else:
                glist = [rows]
            width = len(scope)
            for grp in glist:
                vals = []
                for name, arg in aggs:
                    if arg is None:
                        vals.append(aggregate(name, [1] * len(grp)))
                    else:
                        vals.append(aggregate(name, [ev(arg, r, None) for r in grp]))
                rep = grp[0] if grp else (None,) * width
                if having is not None and not keep(ev(having, rep, vals)):
                    continue
                pairs.append((tuple(ev(n, rep, vals) for n in out_nodes), (rep, vals)))
        if q["distinct"]:
            seen, uniq = set(), []
            for p in pairs:
                if p[0] not in seen:
                    seen.add(p[0])
                    uniq.append(p)
            pairs = uniq
        for kind, payload, desc in reversed(order):
            if kind == "out":
                keys = [p[0][payload] for p in pairs]
            else:
                keys = [ev(payload, p[1][0], p[1][1]) for p in pairs]
            nums = {is_num(k) for k in keys if k is not None}
            if len(nums) > 1:
                raise ExecutionError("cannot order mixed numbers and text")
            decorated = sorted(zip(keys, range(len(pairs))),
                               key=lambda kv: (0, 0) if kv[0] is None else (1, kv[0]),
                               reverse=desc)
            pairs = [pairs[i] for _k, i in decorated]
        result = [p[0] for p in pairs]
        off = q["offset"] or 0
        if q["limit"] is not None:
            result = result[off:off + q["limit"]]
        elif off:
            result = result[off:]
        self.columns = names
        return result

    @staticmethod
    def _join_rows(refs, tables, ons):
        if not refs:
            return [()]
        rows = [tuple(r) for r in tables[0].rows]
        for ref, t, on in zip(refs[1:], tables[1:], ons[1:]):
            pad = (None,) * len(t.cols)
            out = []
            for left in rows:
                matched = False
                for right in t.rows:
                    combined = left + tuple(right)
                    if keep(ev(on, combined, None)):
                        out.append(combined)
                        matched = True
                if not matched and ref["kind"] == "left":
                    out.append(left + pad)
            rows = out
        return rows


def _check_text(sql):
    if not isinstance(sql, str):
        raise TypeError("SQL must be a str")


def connect(path=None):
    """Open (or create lazily) a database; ``path`` may be a str or path-like."""
    return Database(path)
