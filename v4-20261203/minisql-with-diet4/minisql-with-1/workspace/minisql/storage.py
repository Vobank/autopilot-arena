"""Table model and the on-disk file format."""
import json
import os
import tempfile
from collections import namedtuple

from .errors import ExecutionError

Column = namedtuple("Column", "name type pk not_null unique default")
TYPES = ("INTEGER", "REAL", "TEXT")
HEADER = "MINISQL 1"


class Table:
    """Schema is immutable; ``rows`` is only ever replaced, never mutated in place
    (rows themselves are never mutated either), so snapshots are cheap."""

    def __init__(self, name, columns, rows=None):
        self.name = name
        self.columns = columns
        self.rows = rows if rows is not None else []
        self.index = {c.name.lower(): i for i, c in enumerate(columns)}


def check_value(table, ci, v):
    """Type and NOT NULL checks for storing v into column ci; returns the stored value."""
    col = table.columns[ci]
    if v is None:
        if col.not_null:
            raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
        return None
    t = type(v)
    if col.type == "INTEGER" and t is int or col.type == "TEXT" and t is str:
        return v
    if col.type == "REAL" and t in (int, float):
        return float(v)
    got = {int: "INTEGER", float: "REAL", str: "TEXT"}[t]
    raise ExecutionError(f"type mismatch for column {col.name}: expected {col.type}, got {got}")


def serialize(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.pk, "not_null": c.not_null,
                 "unique": c.unique, "default": c.default} for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}, allow_nan=False))
        lines.extend(json.dumps(r, allow_nan=False) for r in t.rows)
    return "\n".join(lines) + "\n"


def save(path, tables):
    """Atomically write the database; raises ExecutionError on OSError."""
    tmp = None
    try:
        data = serialize(tables)
        directory = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=os.path.basename(path) + ".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, os.stat(path).st_mode & 0o777)  # keep the existing file's permissions
        except OSError:
            pass
        os.replace(tmp, path)
    except OSError as e:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}") from None


def load(path):
    """Read a database file into an ordered dict of lower-name -> Table."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from None
    if not raw:
        return {}
    try:
        return _parse(raw.decode("utf-8"))
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as e:
        raise ExecutionError(f"corrupt database file: {e}") from None


def _parse(text):
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != HEADER:
        raise ValueError("bad header")
    tables, pos = {}, 1
    while pos < len(lines):
        meta = json.loads(lines[pos])
        pos += 1
        cols = []
        for c in meta["columns"]:
            if c["type"] not in TYPES:
                raise ValueError("bad column type")
            cols.append(Column(str(c["name"]), c["type"], bool(c["primary_key"]),
                               bool(c["not_null"]), bool(c["unique"]), c["default"]))
        n = meta["rows"]
        if type(n) is not int or n < 0 or pos + n > len(lines) or not isinstance(meta["table"], str):
            raise ValueError("wrong row count")
        table = Table(meta["table"], cols)
        if table.name.lower() in tables or len(table.index) != len(cols) or not cols:
            raise ValueError("duplicate names")
        for line in lines[pos:pos + n]:
            row = json.loads(line)
            if not isinstance(row, list) or len(row) != len(cols):
                raise ValueError("bad row")
            for i, v in enumerate(row):
                row[i] = _restore(cols[i], v)
            table.rows.append(row)
        pos += n
        _validate(table)
        tables[table.name.lower()] = table
    return tables


def _restore(col, v):
    t = type(v)
    if v is None or (col.type == "INTEGER" and t is int) or (col.type == "TEXT" and t is str):
        return v
    if col.type == "REAL" and t in (int, float):
        return float(v)
    raise ValueError("value does not match column type")


def _validate(table):
    """Re-check constraints and defaults of a loaded table."""
    for i, c in enumerate(table.columns):
        if c.default is not None:
            _restore(c, c.default)
        vals = [r[i] for r in table.rows]
        if c.not_null and None in vals:
            raise ValueError(f"NULL in NOT NULL column {c.name}")
        if c.unique:
            nn = [v for v in vals if v is not None]
            if len(set(nn)) != len(nn):
                raise ValueError(f"duplicate values in unique column {c.name}")
