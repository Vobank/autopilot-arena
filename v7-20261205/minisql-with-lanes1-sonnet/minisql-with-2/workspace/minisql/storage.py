"""Table model and the on-disk file format."""

import json
import os
import tempfile
from collections import namedtuple

from .errors import ExecutionError
from .expr import type_name

HEADER = "MINISQL 1"
TYPES = ("INTEGER", "REAL", "TEXT")

Column = namedtuple("Column", "name type primary_key not_null unique default")


class Table:
    """An immutable-by-convention table: mutations build a new Table."""

    def __init__(self, name, columns, rows=()):
        self.name = name
        self.columns = columns
        self.rows = list(rows)
        self.index = {c.name.lower(): i for i, c in enumerate(columns)}

    def with_rows(self, rows):
        return Table(self.name, self.columns, rows)


def coerce(col, value):
    """Type-check ``value`` for ``col`` and return the value to store."""
    if value is None:
        return None
    t = col.type
    ok = ((t == "INTEGER" and isinstance(value, int))
          or (t == "REAL" and isinstance(value, (int, float)))
          or (t == "TEXT" and isinstance(value, str)))
    if not ok:
        raise ExecutionError(
            f"type mismatch for column {col.name}: expected {t}, got {type_name(value)}")
    return float(value) if t == "REAL" else value


def check_row(table, values):
    """Type and NOT NULL checks for a full row; returns the coerced row tuple."""
    out = []
    for col, v in zip(table.columns, values):
        v = coerce(col, v)
        if v is None and (col.not_null or col.primary_key):
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
        out.append(v)
    return tuple(out)


def unique_error(table, col):
    return ExecutionError(f"UNIQUE constraint failed: {table.name}.{col.name}")


def check_unique(table, rows):
    """Check UNIQUE columns over the final ``rows`` (first violating column wins)."""
    for i, col in enumerate(table.columns):
        if col.unique or col.primary_key:
            seen = set()
            for r in rows:
                v = r[i]
                if v is not None:
                    if v in seen:
                        raise unique_error(table, col)
                    seen.add(v)


# -- persistence -----------------------------------------------------------

def serialize(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)},
                                allow_nan=False))
        lines.extend(json.dumps(list(r), allow_nan=False) for r in t.rows)
    return "\n".join(lines) + "\n"


def write_file(path, tables):
    """Atomically replace ``path`` with the serialized database."""
    try:
        data = serialize(tables)
    except ValueError as e:  # NaN / Infinity cannot be stored as JSON
        raise ExecutionError(f"cannot store value: {e}") from e
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   prefix=".minisql-", suffix=".tmp")
    except OSError as e:
        raise ExecutionError(f"cannot write database file: {e}") from e
    try:
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    except OSError as e:
        raise ExecutionError(f"cannot write database file: {e}") from e


def _corrupt(detail):
    return ExecutionError(f"corrupt database file: {detail}")


def read_file(path):
    """Load tables (dict keyed by lower-case name) from ``path``; {} if missing."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    if not raw:
        return {}
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not UTF-8") from None
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != HEADER:
        raise _corrupt("bad header")
    tables = {}
    pos = 1
    try:
        while pos < len(lines):
            meta = json.loads(lines[pos])
            pos += 1
            columns = [Column(c["name"], c["type"], c["primary_key"], c["not_null"],
                              c["unique"], c["default"]) for c in meta["columns"]]
            count = meta["rows"]
            if (not isinstance(meta["table"], str) or not isinstance(count, int)
                    or isinstance(count, bool) or count < 0 or not columns
                    or any(c.type not in TYPES or not isinstance(c.name, str) for c in columns)):
                raise ValueError("bad table description")
            if pos + count > len(lines):
                raise ValueError("wrong row count")
            table = Table(meta["table"], columns)
            rows = []
            for line in lines[pos:pos + count]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(columns):
                    raise ValueError("bad row")
                rows.append(coerce_loaded(table, row))
            pos += count
            if table.name.lower() in tables or len(table.index) != len(columns):
                raise ValueError("duplicate name")
            if any(not all(isinstance(f, bool) for f in c[2:5]) for c in columns) or                     sum(c.primary_key for c in columns) > 1:
                raise ValueError("bad column flags")
            table = table.with_rows([check_row(table, r) for r in rows])
            check_unique(table, table.rows)
            tables[table.name.lower()] = table
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError,
            ExecutionError) as e:
        raise _corrupt(str(e)) from None
    return tables


def coerce_loaded(table, row):
    out = []
    for col, v in zip(table.columns, row):
        if isinstance(v, bool) or isinstance(v, (list, dict)):
            raise ValueError("bad value")
        out.append(coerce(col, v))
    return tuple(out)
