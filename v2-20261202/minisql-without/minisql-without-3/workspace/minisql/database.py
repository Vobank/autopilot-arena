"""The Database: statement execution, transactions, persistence."""
import os

from . import storage
from .errors import ExecutionError
from .expr import Compiler, Scope, has_agg, truth, type_name
from .parser import parse_one, parse_script
from .schema import Column, Table


def _check_text(sql):
    if not isinstance(sql, str):
        raise TypeError("sql must be a str")


class Database:
    def __init__(self, path=None):
        self.columns = []
        self.in_transaction = False
        self._tables = {}  # lower name -> Table, in creation order
        self._saved = None
        self._path = os.fspath(path) if path is not None else None
        if self._path is not None and os.path.exists(self._path):
            self._tables = storage.load(self._path)

    # -- public API
    def execute(self, sql):
        _check_text(sql)
        return self._run(parse_one(sql))

    def executescript(self, sql):
        _check_text(sql)
        result = []
        for stmt in parse_script(sql):
            result = self._run(stmt)
        return result

    def close(self):
        if self.in_transaction:
            self._restore(self._saved)
            self.in_transaction, self._saved = False, None

    # -- snapshots (rows lists are replaced, never mutated, so references suffice)
    def _snapshot(self):
        return {k: (t, t.rows) for k, t in self._tables.items()}

    def _restore(self, snap):
        self._tables.clear()
        for k, (t, rows) in snap.items():
            t.rows = rows
            self._tables[k] = t

    def _persist(self):
        if self._path is not None:
            storage.save(self._path, self._tables)

    # -- dispatch
    def _run(self, stmt):
        kind = stmt[0]
        if kind == "begin":
            if self.in_transaction:
                raise ExecutionError("cannot start a transaction within a transaction")
            self._saved, self.in_transaction = self._snapshot(), True
            return []
        if kind in ("commit", "rollback"):
            if not self.in_transaction:
                raise ExecutionError("no transaction is active")
            if kind == "commit":
                self._persist()
            else:
                self._restore(self._saved)
            self.in_transaction, self._saved = False, None
            return []
        snap = self._snapshot()
        try:
            if kind == "select":
                cols, rows = self._select(stmt[1])
                self.columns = cols
                return rows
            getattr(self, "_" + kind)(stmt)
            if not self.in_transaction:
                self._persist()
            return []
        except ExecutionError:
            self._restore(snap)
            raise
        except (ArithmeticError, ValueError, RecursionError) as e:
            self._restore(snap)
            raise ExecutionError(str(e) or type(e).__name__) from e

    def _table(self, name):
        t = self._tables.get(name.lower())
        if t is None:
            raise ExecutionError(f"no such table: {name}")
        return t

    # -- DDL
    def _create(self, stmt):
        _, name, defs, if_not_exists = stmt
        if name.lower() in self._tables:
            if if_not_exists:
                return
            raise ExecutionError(f"table already exists: {name}")
        cols, seen = [], set()
        for d in defs:
            if d.name.lower() in seen:
                raise ExecutionError(f"duplicate column name: {d.name}")
            seen.add(d.name.lower())
            cols.append(Column(d.name, d.type, d.pk, d.nn, d.unique, d.default))
        if sum(c.pk for c in cols) > 1:
            raise ExecutionError(f"multiple primary keys for table {name}")
        for c in cols:
            self._coerce(c, c.default)
        self._tables[name.lower()] = Table(name, cols)

    def _drop(self, stmt):
        _, name, if_exists = stmt
        if name.lower() not in self._tables:
            if if_exists:
                return
            raise ExecutionError(f"no such table: {name}")
        del self._tables[name.lower()]

    # -- row checks
    @staticmethod
    def _coerce(col, v):
        if v is None:
            return None
        if col.type == "INTEGER" and isinstance(v, int):
            return v
        if col.type == "REAL" and isinstance(v, (int, float)):
            return float(v)
        if col.type == "TEXT" and isinstance(v, str):
            return v
        raise ExecutionError(f"type mismatch for column {col.name}: expected {col.type}, "
                             f"got {type_name(v)}")

    def _check_value(self, t, col, v):
        v = self._coerce(col, v)
        if v is None and col.nn:
            raise ExecutionError(f"NOT NULL constraint failed: {t.name}.{col.name}")
        return v

    @staticmethod
    def _unique_violation(t, i):
        raise ExecutionError(f"UNIQUE constraint failed: {t.name}.{t.columns[i].name}")

    # -- DML
    def _insert(self, stmt):
        _, tname, colnames, rows_ast = stmt
        t = self._table(tname)
        if colnames is None:
            targets = list(range(len(t.columns)))
        else:
            targets = []
            for c in colnames:
                i = t.index(c)
                if i is None:
                    raise ExecutionError(f"no such column: {c}")
                if i in targets:
                    raise ExecutionError(f"duplicate column name: {c}")
                targets.append(i)
        comp = Compiler(Scope([]))
        compiled = [[comp.compile(e) for e in row] for row in rows_ast]
        uniq = [i for i, c in enumerate(t.columns) if c.unique]
        seen = {i: {r[i] for r in t.rows if r[i] is not None} for i in uniq}
        new = list(t.rows)
        for row in compiled:
            if len(row) != len(targets):
                raise ExecutionError(f"expected {len(targets)} values, got {len(row)}")
            vals = [f(None, None) for f in row]
            full = [c.default for c in t.columns]
            for i, v in zip(targets, vals):
                full[i] = v
            full = [self._check_value(t, c, v) for c, v in zip(t.columns, full)]
            for i in uniq:
                if full[i] is not None:
                    if full[i] in seen[i]:
                        self._unique_violation(t, i)
                    seen[i].add(full[i])
            new.append(tuple(full))
        t.rows = new

    def _update(self, stmt):
        _, tname, sets, where_ast = stmt
        t = self._table(tname)
        comp = Compiler(Scope([(tname, t, 0)]))
        targets = []
        for c, e in sets:
            i = t.index(c)
            if i is None:
                raise ExecutionError(f"no such column: {c}")
            if any(i == j for j, _ in targets):
                raise ExecutionError(f"duplicate column name: {c}")
            targets.append((i, comp.compile(e)))
        targets.sort(key=lambda x: x[0])
        where = comp.compile(where_ast) if where_ast is not None else None
        new = []
        for row in t.rows:
            if where is None or truth(where(row, None)):
                vals = [(i, f(row, None)) for i, f in targets]
                out = list(row)
                for i, v in vals:
                    out[i] = self._check_value(t, t.columns[i], v)
                row = tuple(out)
            new.append(row)
        for i, _ in targets:
            if t.columns[i].unique:
                seen = set()
                for r in new:
                    if r[i] is not None:
                        if r[i] in seen:
                            self._unique_violation(t, i)
                        seen.add(r[i])
        t.rows = new

    def _delete(self, stmt):
        _, tname, where_ast = stmt
        t = self._table(tname)
        if where_ast is None:
            t.rows = []
            return
        where = Compiler(Scope([(tname, t, 0)])).compile(where_ast)
        t.rows = [r for r in t.rows if not truth(where(r, None))]

    # -- SELECT
    def _select(self, s):
        refs = ([s.source] + [(j[1], j[2]) for j in s.joins]) if s.source else []
        entries, quals, off = [], set(), 0
        for name, alias in refs:
            t = self._table(name)
            q = alias or name
            if q.lower() in quals:
                raise ExecutionError(f"duplicate table name in FROM: {q}")
            quals.add(q.lower())
            entries.append((q, t, off))
            off += len(t.columns)
        scope = Scope(entries)
        plain = Compiler(scope)
        join_conds = [Compiler(Scope(entries[:k + 2])).compile(j[3])
                      for k, j in enumerate(s.joins)]

        # output items
        items = []  # (name, ast, explicit alias)
        for it in s.items:
            if it[0] == "star":
                chosen = entries if it[1] is None else [e for e in entries
                                                        if e[0].lower() == it[1].lower()]
                if not chosen:
                    raise ExecutionError(f"no such table: {it[1]}" if it[1] else
                                         "no tables specified")
                for q, t, _ in chosen:
                    items += [(c.name, ("col", q, c.name), None) for c in t.columns]
            else:
                _, e, alias, text = it
                name = alias or (scope.declared(scope.resolve(e[1], e[2]))
                                 if e[0] == "col" else text)
                items.append((name, e, alias))
        where = plain.compile(s.where) if s.where is not None else None
        groups = [plain.compile(g) for g in s.group]

        aliases = {}
        for k, (_, _, alias) in enumerate(items):
            if alias:
                aliases.setdefault(alias.lower(), k)
        order_terms = []  # (output index or None, compiled or None, desc)
        order_asts = []
        for e, desc in s.order:
            if e[0] == "lit" and isinstance(e[1], int):
                if not 1 <= e[1] <= len(items):
                    raise ExecutionError(f"ORDER BY position {e[1]} out of range")
                order_terms.append((e[1] - 1, None, desc))
            elif e[0] == "col" and e[1] is None and e[2].lower() in aliases:
                order_terms.append((aliases[e[2].lower()], None, desc))
            else:
                order_asts.append(e)
                order_terms.append((None, e, desc))

        is_agg = (bool(s.group) or s.having is not None
                  or any(has_agg(e) for _, e, _ in items) or has_agg(order_asts))
        group_idxs = None
        if is_agg:
            group_idxs = {scope.resolve(g[1], g[2]) for g in s.group if g[0] == "col"}
        post = Compiler(scope, is_agg, group_idxs)
        out_fns = [post.compile(e) for _, e, _ in items]
        having = post.compile(s.having) if s.having is not None else None
        order_terms = [(k, post.compile(e) if e is not None else None, d)
                       for k, e, d in order_terms]

        # rows
        rows = [()] if not refs else list(self._tables[refs[0][0].lower()].rows)
        for (kind, name, _, _), cond in zip(s.joins, join_conds):
            right = self._tables[name.lower()]
            pad = (None,) * len(right.columns)
            joined = []
            for left in rows:
                matched = False
                for r in right.rows:
                    comb = left + r
                    if truth(cond(comb, None)):
                        joined.append(comb)
                        matched = True
                if kind == "left" and not matched:
                    joined.append(left + pad)
            rows = joined
        if where is not None:
            rows = [r for r in rows if truth(where(r, None))]

        if is_agg:
            if groups:
                buckets = {}
                for r in rows:
                    buckets.setdefault(tuple(g(r, None) for g in groups), []).append(r)
                units = [(g[0], g) for g in buckets.values()]
            else:
                units = [(rows[0] if rows else None, rows)]
        else:
            units = [(r, None) for r in rows]
        if having is not None:
            units = [u for u in units if truth(having(*u))]

        results = [(tuple(f(*u) for f in out_fns), u) for u in units]
        if s.distinct:
            seen, kept = set(), []
            for res in results:
                if res[0] not in seen:
                    seen.add(res[0])
                    kept.append(res)
            results = kept
        if order_terms:
            keyed = [(res, [res[0][k] if k is not None else f(*res[1])
                            for k, f, _ in order_terms]) for res in results]
            for pos in range(len(order_terms) - 1, -1, -1):
                col = [kv[pos] for _, kv in keyed if kv[pos] is not None]
                if len({isinstance(v, str) for v in col}) > 1:
                    raise ExecutionError("cannot order number and text values")
                keyed.sort(key=lambda p: (0, 0) if p[1][pos] is None else (1, p[1][pos]),
                           reverse=order_terms[pos][2])
            results = [res for res, _ in keyed]
        out = [res[0] for res in results]
        if s.offset:
            out = out[s.offset:]
        if s.limit is not None:
            out = out[:s.limit]
        return [name for name, _, _ in items], out
