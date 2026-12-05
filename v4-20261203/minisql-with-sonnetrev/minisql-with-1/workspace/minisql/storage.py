"""Whole-database file persistence (``MINISQL 1`` text format)."""

import json
import os
import tempfile

from .catalog import Column, Table
from .errors import ExecutionError

HEADER = "MINISQL 1"
_COLUMN_KEYS = ("name", "type", "primary_key", "not_null", "unique", "default")


def serialize(tables):
    """Render ``{key: Table}`` as the file text."""
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def write_file(path, tables):
    """Atomically replace ``path`` with the serialized database; ExecutionError on OSError."""
    data = serialize(tables).encode("utf-8")
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".minisql-", suffix=".tmp",
                                   dir=os.path.dirname(os.path.abspath(path)))
        with os.fdopen(fd, "wb") as f:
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
        raise ExecutionError(f"cannot write database file: {e}") from None


def _corrupt(why):
    return ExecutionError(f"corrupt database file: {why}")


def _value_ok(col, v):
    if v is None:
        return True
    if col.type == "TEXT":
        return isinstance(v, str)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    return col.type == "REAL" or isinstance(v, int)


def read_file(path):
    """Load a database file into ``{key: Table}``; an empty file is an empty database."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from None
    if not raw:
        return {}
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8") from None
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    pos = 1

    def next_json(what):
        nonlocal pos
        if pos >= len(lines):
            raise _corrupt(f"missing {what}")
        try:
            val = json.loads(lines[pos])
        except ValueError:
            raise _corrupt(f"bad JSON in {what}") from None
        pos += 1
        return val

    tables = {}
    while pos < len(lines):
        head = next_json("table header")
        try:
            if not isinstance(head, dict) or not isinstance(head["table"], str):
                raise TypeError
            nrows = head["rows"]
            if isinstance(nrows, bool) or not isinstance(nrows, int) or nrows < 0:
                raise TypeError
            cols = []
            for c in head["columns"]:
                if not all(k in c for k in _COLUMN_KEYS) or c["type"] not in ("INTEGER", "REAL", "TEXT"):
                    raise TypeError
                col = Column(c["name"], c["type"], bool(c["primary_key"]), bool(c["not_null"]),
                             bool(c["unique"]), c["default"])
                if not isinstance(col.name, str):
                    raise TypeError
                cols.append(col)
            if not cols:
                raise TypeError
        except (KeyError, TypeError):
            raise _corrupt("bad table header") from None
        if head["table"].lower() in tables:
            raise _corrupt("duplicate table")
        rows = []
        for _ in range(nrows):
            row = next_json("row")
            if (not isinstance(row, list) or len(row) != len(cols)
                    or not all(_value_ok(c, v) for c, v in zip(cols, row))):
                raise _corrupt("bad row")
            rows.append(tuple(float(v) if c.type == "REAL" and v is not None else v
                              for c, v in zip(cols, row)))
        tables[head["table"].lower()] = Table(head["table"], cols, rows)
    return tables
