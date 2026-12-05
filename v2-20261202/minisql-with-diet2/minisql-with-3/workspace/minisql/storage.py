"""Table model and the on-disk file format."""

import json
import os
import tempfile
from collections import namedtuple

from .errors import ExecutionError

HEADER = "MINISQL 1"
TYPES = ("INTEGER", "REAL", "TEXT")

# default: None (no default) or a 1-tuple holding the stored value
Column = namedtuple("Column", "name type primary_key not_null unique default")


class Table:
    """A table. Instances are never mutated after creation: statements build
    a new Table (sharing nothing mutable) and swap it into the catalog."""

    def __init__(self, name, columns, rows=()):
        self.name = name
        self.columns = list(columns)
        self.rows = list(rows)
        self.index = {c.name.lower(): i for i, c in enumerate(self.columns)}

    def with_rows(self, rows):
        return Table(self.name, self.columns, rows)


def coerce(col, value, table_name=None):
    """Check `value` for storing into `col`; return the stored value.

    Raises ExecutionError on a type mismatch or NOT NULL violation.
    """
    if value is None:
        if col.not_null and table_name is not None:
            raise ExecutionError(f"NOT NULL constraint failed: {table_name}.{col.name}")
        return None
    if isinstance(value, str):
        got = "TEXT"
    elif isinstance(value, int):
        got = "INTEGER"
    else:
        got = "REAL"
    if col.type == "REAL" and got != "TEXT":
        return float(value)
    if got != col.type:
        raise ExecutionError(
            f"type mismatch for column {col.name}: expected {col.type}, got {got}")
    return value


def dumps(catalog):
    """Serialize a catalog (dict of tables in creation order) to text."""
    lines = [HEADER]
    for t in catalog.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique,
                 "default": None if c.default is None else c.default[0]}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(row) for row in t.rows)
    return "\n".join(lines) + "\n"


def write_file(path, catalog):
    """Atomically replace `path` with the serialized catalog."""
    path = os.fspath(path)
    tmp = None
    try:
        data = dumps(catalog)
        directory = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as e:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}") from e


def _corrupt(detail):
    return ExecutionError(f"corrupt database file: {detail}")


def read_file(path):
    """Load a catalog from `path`; a missing file gives an empty catalog."""
    path = os.fspath(path)
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except UnicodeDecodeError as e:
        raise _corrupt("not valid UTF-8") from e
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    if text == "":
        return {}
    try:
        return _parse(text)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError) as e:
        raise _corrupt(str(e)) from e


def _parse(text):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise ValueError("bad header")
    catalog = {}
    pos = 1
    while pos < len(lines):
        head = json.loads(lines[pos])
        pos += 1
        if not isinstance(head, dict):
            raise ValueError("expected a table header")
        name, raw_cols, nrows = head["table"], head["columns"], head["rows"]
        if (not isinstance(name, str) or not isinstance(raw_cols, list) or not raw_cols
                or type(nrows) is not int or nrows < 0):
            raise ValueError("bad table header")
        cols = []
        for rc in raw_cols:
            ctype = rc["type"]
            default = rc["default"]
            col = Column(rc["name"], ctype, rc["primary_key"], rc["not_null"],
                         rc["unique"], None)
            if (not isinstance(col.name, str) or ctype not in TYPES
                    or not all(type(x) is bool for x in col[2:5])):
                raise ValueError("bad column")
            if default is not None:
                default = _load_value(col, default)
                col = col._replace(default=(default,))
            cols.append(col)
        key = name.lower()
        if key in catalog or len({c.name.lower() for c in cols}) != len(cols):
            raise ValueError("duplicate name")
        if pos + nrows > len(lines):
            raise ValueError("wrong row count")
        rows = []
        for line in lines[pos:pos + nrows]:
            raw = json.loads(line)
            if not isinstance(raw, list) or len(raw) != len(cols):
                raise ValueError("bad row")
            rows.append([_load_value(c, v) for c, v in zip(cols, raw)])
        pos += nrows
        if sum(c.primary_key for c in cols) > 1:
            raise ValueError("multiple primary keys")
        for i, c in enumerate(cols):
            vals = [r[i] for r in rows]
            if c.not_null and None in vals:
                raise ValueError("NULL in NOT NULL column")
            nn = [v for v in vals if v is not None]
            if c.unique and len(set(nn)) != len(nn):
                raise ValueError("duplicate value in UNIQUE column")
        catalog[key] = Table(name, cols, rows)
    return catalog


def _load_value(col, v):
    if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float, str))):
        raise ValueError("bad value")
    if isinstance(v, float) and v != v:
        raise ValueError("NaN is not a valid value")
    try:
        return coerce(col, v)
    except ExecutionError as e:
        raise ValueError(str(e)) from e
