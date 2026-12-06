"""Table model and the on-disk file format."""

import json
import math
import os
import tempfile

from .errors import ExecutionError
from .expr import type_name

HEADER = "MINISQL 1"
TYPES = ("INTEGER", "REAL", "TEXT")


class Column:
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
        self.index = {c.name.lower(): i for i, c in enumerate(columns)}

    def copy(self):
        """Shallow copy: rows are always replaced, never mutated, so this is a snapshot."""
        return Table(self.name, self.columns, self.rows)


def check_type(table, col, value):
    """Return ``value`` coerced for storage in ``col`` or raise ExecutionError."""
    if value is None:
        return None
    got = type_name(value)
    if got == "REAL" and not math.isfinite(value):
        raise ExecutionError("non-finite REAL values cannot be stored")
    if col.type == "REAL" and got in ("INTEGER", "REAL"):
        return float(value)
    if got != col.type:
        raise ExecutionError(
            f"type mismatch for column {col.name}: expected {col.type}, got {got}")
    return value


def store_value(table, col, value):
    value = check_type(table, col, value)
    if value is None and col.not_null:
        raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
    return value


def serialize(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(r) for r in t.rows)
    return "\n".join(lines) + "\n"


def save(path, tables):
    """Atomically write the database; raise ExecutionError if that fails."""
    tmp = None
    try:
        try:
            data = serialize(tables)
            fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp",
                                       dir=os.path.dirname(os.path.abspath(path)))
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            if tmp is not None:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            raise
    except OSError as e:
        raise ExecutionError(f"cannot write database file: {e}") from e


def _corrupt(why):
    return ExecutionError(f"corrupt database file: {why}")


def _value_ok(col, v):
    if v is None:
        return True
    if col.type == "INTEGER":
        return type(v) is int
    if col.type == "REAL":
        return type(v) is float
    return isinstance(v, str)


def _default_ok(col):
    d = col.default
    if col.type == "REAL":
        return type(d) in (int, float)
    return _value_ok(col, d)


def load(path):
    """Read a database file into an ordered dict of Tables."""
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
        lines = raw.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        raise _corrupt("not UTF-8") from None
    if lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    tables, pos = {}, 1
    try:
        while pos < len(lines):
            meta = json.loads(lines[pos])
            if not isinstance(meta, dict):
                raise _corrupt("unexpected data after table rows")
            pos += 1
            cols = [Column(c["name"], c["type"], c["primary_key"], c["not_null"],
                           c["unique"], c["default"]) for c in meta["columns"]]
            n = meta["rows"]
            name = meta["table"]
            names = [c.name for c in cols]
            flags = [f for c in cols for f in (c.primary_key, c.not_null, c.unique)]
            if (any(not isinstance(x, str) or not x for x in names)
                    or len({x.lower() for x in names}) != len(names)
                    or any(type(f) is not bool for f in flags)
                    or sum(c.primary_key for c in cols) > 1
                    or any(c.default is not None and not _default_ok(c) for c in cols)):
                raise _corrupt("bad column description")
            if (not isinstance(name, str) or not cols or type(n) is not int or n < 0
                    or name.lower() in tables or any(c.type not in TYPES for c in cols)):
                raise _corrupt("bad table description")
            if pos + n > len(lines):
                raise _corrupt("wrong row count")
            rows = []
            for line in lines[pos:pos + n]:
                row = json.loads(line)
                if (not isinstance(row, list) or len(row) != len(cols)
                        or not all(_value_ok(c, v) for c, v in zip(cols, row))):
                    raise _corrupt("bad row")
                rows.append(row)
            pos += n
            for i, c in enumerate(cols):
                vals = [r[i] for r in rows]
                if c.not_null and None in vals:
                    raise _corrupt("NOT NULL violated")
                real = [v for v in vals if v is not None]
                if c.unique and len(set(real)) != len(real):
                    raise _corrupt("UNIQUE violated")
            tables[name.lower()] = Table(name, cols, rows)
    except ExecutionError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
        raise _corrupt(str(e)) from None
    return tables
