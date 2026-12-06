"""File format: reading and atomically writing the whole database."""
import json
import os

from .errors import ExecutionError
from .model import Column, Table

HEADER = "MINISQL 1"
TYPES = ("INTEGER", "REAL", "TEXT")


def serialize(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.pk, "not_null": c.not_null,
                 "unique": c.unique, "default": c.default} for c in t.cols]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def write_file(path, tables):
    """Write via a temporary file + os.replace; ExecutionError on OSError."""
    tmp = None
    try:
        data = serialize(tables).encode("utf-8")
        import tempfile
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except (OSError, ValueError, OverflowError) as e:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}") from e


def _corrupt(why):
    return ExecutionError(f"corrupt database file: {why}")


def read_file(path):
    """Return {lower name: Table}; empty dict if the file is missing."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    if not raw:
        return {}
    try:
        return _parse(raw.decode("utf-8"))
    except ExecutionError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError,
            RecursionError) as e:
        raise _corrupt(repr(e)) from e


def _parse(text):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    pos, tables = 1, {}
    while pos < len(lines):
        meta = json.loads(lines[pos])
        pos += 1
        n = meta["rows"]
        if type(n) is not int or n < 0 or pos + n > len(lines):
            raise _corrupt("wrong row count")
        cols = []
        for c in meta["columns"]:
            if c["type"] not in TYPES:
                raise _corrupt("bad column type")
            cols.append(Column(c["name"], c["type"], bool(c["primary_key"]),
                               bool(c["not_null"]), bool(c["unique"]), c["default"]))
        if sum(c.pk for c in cols) > 1:
            raise _corrupt("multiple primary keys")
        for c in cols:
            _check_value(c, c.default)
        if len({c.name.lower() for c in cols}) != len(cols):
            raise _corrupt("duplicate column name")
        if not isinstance(meta["table"], str) or not cols:
            raise _corrupt("bad table")
        rows = []
        for ln in lines[pos:pos + n]:
            row = json.loads(ln)
            if not isinstance(row, list) or len(row) != len(cols):
                raise _corrupt("bad row")
            for c, v in zip(cols, row):
                _check_value(c, v)
            rows.append(tuple(float(v) if (c.type == "REAL" and v is not None) else v
                              for c, v in zip(cols, row)))
        pos += n
        for i, c in enumerate(cols):
            vals = [r[i] for r in rows if r[i] is not None]
            if (c.not_null and len(vals) != len(rows)) or (c.unique and len(set(vals)) != len(vals)):
                raise _corrupt("constraint violated")
        key = meta["table"].lower()
        if key in tables:
            raise _corrupt("duplicate table")
        tables[key] = Table(meta["table"], cols, rows)
    return tables


def _check_value(col, v):
    ok = (v is None or (col.type == "INTEGER" and type(v) is int)
          or (col.type == "REAL" and type(v) in (int, float))
          or (col.type == "TEXT" and type(v) is str))
    if not ok:
        raise _corrupt("value does not match column type")
