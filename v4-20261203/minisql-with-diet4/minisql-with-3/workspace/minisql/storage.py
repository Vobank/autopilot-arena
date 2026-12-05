"""Table model and the on-disk file format."""

import json
import os
import tempfile
from dataclasses import dataclass

from .errors import ExecutionError

HEADER = "MINISQL 1"
TYPES = ("INTEGER", "REAL", "TEXT")


@dataclass(frozen=True)
class Column:
    name: str  # declared spelling
    type: str
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: object = None


class Table:
    """A table; ``rows`` is a list of tuples and is never mutated in place."""

    def __init__(self, name, columns, rows=()):
        self.name = name
        self.columns = list(columns)
        self.rows = list(rows)
        self.index = {c.name.lower(): i for i, c in enumerate(self.columns)}

    def with_rows(self, rows):
        return Table(self.name, self.columns, rows)


def _corrupt(detail):
    return ExecutionError(f"corrupt database file: {detail}")


def _load_value(col, v):
    ok = (v is None
          or (col.type == "INTEGER" and type(v) is int)
          or (col.type == "REAL" and type(v) is float)
          or (col.type == "TEXT" and type(v) is str))
    if not ok:
        raise _corrupt(f"bad value for column {col.name}")
    return v


def serialize(tables):
    """Text of the database file for a dict of tables (creation order)."""
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}, allow_nan=False))
        lines.extend(json.dumps(list(r), allow_nan=False) for r in t.rows)
    return "\n".join(lines) + "\n"


def write_file(path, tables):
    """Atomically write the database; any failure raises ExecutionError."""
    path = os.fspath(path)
    tmp = None
    try:
        text = serialize(tables)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except (OSError, ValueError) as e:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}")


def read_file(path):
    """Load tables from a file; a missing file is an empty database."""
    path = os.fspath(path)
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8")
    if not raw:
        return {}
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if not lines or lines[0].strip() != HEADER:
        raise _corrupt("bad header")
    tables = {}
    pos = 1
    try:
        while pos < len(lines):
            head = json.loads(lines[pos])
            pos += 1
            count = head["rows"]
            cols = [Column(c["name"], c["type"], c["primary_key"], c["not_null"],
                           c["unique"], c["default"]) for c in head["columns"]]
            if (not isinstance(count, int) or isinstance(count, bool) or count < 0
                    or not isinstance(head["table"], str) or not cols
                    or any(c.type not in TYPES or not isinstance(c.name, str) for c in cols)):
                raise _corrupt("bad table header")
            if pos + count > len(lines):
                raise _corrupt("wrong row count")
            rows = []
            for ln in lines[pos:pos + count]:
                row = json.loads(ln)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise _corrupt("bad row")
                rows.append(tuple(_load_value(c, v) for c, v in zip(cols, row)))
            pos += count
            if len({c.name.lower() for c in cols}) != len(cols):
                raise _corrupt("duplicate column")
            for c in cols:
                _load_value(c, c.default)
            for i, c in enumerate(cols):
                vals = [r[i] for r in rows if r[i] is not None]
                if (c.unique or c.primary_key) and len(set(vals)) != len(vals):
                    raise _corrupt("unique violation")
                if (c.not_null or c.primary_key) and len(vals) != len(rows):
                    raise _corrupt("NULL in NOT NULL column")
            key = head["table"].lower()
            if key in tables:
                raise _corrupt("duplicate table")
            tables[key] = Table(head["table"], cols, rows)
    except ExecutionError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise _corrupt("bad data")
    return tables
