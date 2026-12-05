"""File persistence: serialization, atomic writes, loading."""
import json
import os
import tempfile

from .errors import ExecutionError
from .model import Column, Table

HEADER = "MINISQL 1"
_TYPES = ("INTEGER", "REAL", "TEXT")


def serialize(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def save(path, tables):
    """Write atomically; raises ExecutionError (and leaves the old file) on OSError."""
    data = serialize(tables)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError as e:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}") from e


def _corrupt(why):
    return ExecutionError(f"corrupt database file: {why}")


def _check_value(col, v):
    if v is None:
        return None
    if col.type == "INTEGER" and type(v) is int:
        return v
    if col.type == "REAL" and type(v) in (int, float):
        return float(v)
    if col.type == "TEXT" and type(v) is str:
        return v
    raise _corrupt(f"bad value for column {col.name}")


def load(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    if not raw:
        return {}
    try:
        lines = raw.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        raise _corrupt("not UTF-8") from None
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
            cols = [Column(c["name"], c["type"], bool(c["primary_key"]), bool(c["not_null"]),
                           bool(c["unique"]), c["default"]) for c in meta["columns"]]
            if any(c.type not in _TYPES or not isinstance(c.name, str) for c in cols):
                raise _corrupt("bad column definition")
            count = meta["rows"]
            if type(count) is not int or count < 0 or pos + count > len(lines):
                raise _corrupt("wrong row count")
            rows = []
            for line in lines[pos:pos + count]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise _corrupt("bad row")
                rows.append(tuple(_check_value(c, v) for c, v in zip(cols, row)))
            pos += count
            name = meta["table"]
            if not isinstance(name, str) or name.lower() in tables:
                raise _corrupt("bad table name")
            tables[name.lower()] = Table(name, cols, rows)
    except ExecutionError:
        raise
    except (ValueError, KeyError, TypeError) as e:
        raise _corrupt(str(e)) from None
    return tables
