"""Tables, column checks, snapshots and the on-disk format."""

import json
import os
import tempfile

from .errors import ExecutionError
from .evaluator import is_num, type_name

TYPES = ("INTEGER", "REAL", "TEXT")
HEADER = "MINISQL 1"


class Column:
    __slots__ = ("name", "type", "primary_key", "not_null", "unique", "default")

    def __init__(self, name, type_, primary_key=False, not_null=False, unique=False, default=None):
        self.name = name
        self.type = type_
        self.primary_key = primary_key
        self.not_null = not_null or primary_key
        self.unique = unique or primary_key
        self.default = default


class Table:
    def __init__(self, name, columns, rows=None):
        self.name = name
        self.columns = columns
        self.rows = rows if rows is not None else []

    def copy(self):
        return Table(self.name, self.columns, list(self.rows))


def check_type(col, value):
    """Type check for storing ``value`` in ``col``; returns the value to store."""
    if value is None:
        return None
    got = type_name(value)
    if col.type == got or (col.type == "REAL" and got == "INTEGER"):
        try:
            return float(value) if col.type == "REAL" else value
        except OverflowError:
            raise ExecutionError(f"value too large for column {col.name}") from None
    raise ExecutionError(f"type mismatch for column {col.name}: expected {col.type}, got {got}")


def check_row(table, values):
    """Type and NOT NULL checks for a complete row; returns the stored tuple."""
    out = []
    for col, v in zip(table.columns, values):
        v = check_type(col, v)
        if v is None and col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
        out.append(v)
    return tuple(out)


def snapshot(tables):
    """Cheap copy of the database state (rows are immutable tuples)."""
    return {k: t.copy() for k, t in tables.items()}


# -- persistence --------------------------------------------------------

def save(path, tables):
    try:
        data = _serialize(tables)
    except (ValueError, OverflowError) as e:
        raise ExecutionError(f"cannot serialize database: {e}") from None
    _write_atomic(path, data)


def _serialize(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def _write_atomic(path, data):
    directory = os.path.dirname(os.path.abspath(path))
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException as e:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        if not isinstance(e, (OSError, ValueError, OverflowError)):
            raise
        raise ExecutionError(f"cannot write database file: {e}") from None


def _corrupt(why):
    return ExecutionError(f"corrupt database file: {why}")


def load(path):
    """Read a database file; returns the tables dict (empty if no file)."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "rb") as f:
            text = f.read().decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8") from None
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from None
    if text == "":
        return {}
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if not lines:
        return {}
    if lines[0].strip() != HEADER:
        raise _corrupt("bad header")
    tables = {}
    i = 1
    while i < len(lines):
        try:
            meta = json.loads(lines[i])
            name, rows_n = meta["table"], meta["rows"]
            cols = [Column(c["name"], c["type"], c["primary_key"], c["not_null"], c["unique"],
                           c["default"]) for c in meta["columns"]]
            ok = (isinstance(name, str) and type(rows_n) is int and rows_n >= 0 and cols
                  and all(isinstance(c.name, str) and c.type in TYPES for c in cols))
            if ok and not all(type(f) is bool for c in cols for f in
                              (c.primary_key, c.not_null, c.unique)):
                ok = False
            if ok and sum(c.primary_key for c in cols) > 1:
                ok = False
            names = [c.name.lower() for c in cols]
            if ok and len(set(names)) != len(names):
                ok = False
            if ok:
                for c in cols:
                    if type(c.default) not in (int, float, str, type(None)):
                        ok = False
                    elif c.default is not None:
                        check_type(c, c.default)
        except (ValueError, KeyError, TypeError, ExecutionError, RecursionError):
            raise _corrupt("bad table header") from None
        if not ok or name.lower() in tables:
            raise _corrupt("bad table header")
        i += 1
        if i + rows_n > len(lines):
            raise _corrupt("wrong row count")
        rows = []
        for ln in lines[i:i + rows_n]:
            try:
                vals = json.loads(ln)
                if not isinstance(vals, list) or len(vals) != len(cols):
                    raise ValueError
                if any(type(v) not in (int, float, str, type(None)) or v != v for v in vals):
                    raise ValueError
                rows.append(tuple(check_type(c, v) for c, v in zip(cols, vals)))
            except (ValueError, ExecutionError, RecursionError):
                raise _corrupt("bad row") from None
        i += rows_n
        table = Table(name, cols, rows)
        try:
            for r in rows:
                check_row(table, r)
            from .executor import _check_unique
            _check_unique(table, rows)
        except ExecutionError:
            raise _corrupt("constraint violation") from None
        tables[name.lower()] = table
    return tables
