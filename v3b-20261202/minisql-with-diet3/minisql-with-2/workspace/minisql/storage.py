"""Schema objects and the on-disk file format."""

import json
import os
import tempfile
from types import SimpleNamespace

from .errors import ExecutionError

HEADER = "MINISQL 1"
TYPES = ("INTEGER", "REAL", "TEXT")


class Table:
    """A table: declared name, column definitions and rows (tuples).

    ``rows`` is always replaced, never mutated in place, so that snapshots
    taken for transactions and statement atomicity are just references.
    """

    def __init__(self, name, columns, rows=()):
        self.name = name
        self.columns = columns
        self.rows = list(rows)
        self.index = {c.name.lower(): i for i, c in enumerate(columns)}


def make_column(name, type_, primary_key=False, not_null=False, unique=False, default=None):
    return SimpleNamespace(name=name, type=type_, primary_key=primary_key,
                           not_null=not_null or primary_key,
                           unique=unique or primary_key, default=default)


def dump(tables):
    """Serialize ``tables`` (iterable of Table) to the file format text."""
    lines = [HEADER]
    for t in tables:
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def write_file(path, tables):
    """Atomically write the database; raises ExecutionError on OSError."""
    text = dump(tables)
    tmp = None
    try:
        directory = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(prefix=".minisql-", suffix=".tmp", dir=directory)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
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
    """Load tables (list of Table in creation order) from ``path``."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    if not data:
        return []
    try:
        return _parse(data.decode("utf-8"))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
        if isinstance(e, ExecutionError):
            raise
        raise _corrupt(str(e)) from e


def _parse(text):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    tables, seen, pos = [], set(), 1
    while pos < len(lines):
        head = json.loads(lines[pos])
        pos += 1
        if not isinstance(head, dict) or not isinstance(head["table"], str):
            raise _corrupt("bad table header")
        count = head["rows"]
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise _corrupt("bad row count")
        cols, names = [], set()
        for c in head["columns"]:
            if c["type"] not in TYPES or not isinstance(c["name"], str):
                raise _corrupt("bad column")
            col = make_column(c["name"], c["type"], bool(c["primary_key"]),
                              bool(c["not_null"]), bool(c["unique"]), c["default"])
            if col.name.lower() in names:
                raise _corrupt("duplicate column")
            names.add(col.name.lower())
            cols.append(col)
        if not cols or head["table"].lower() in seen:
            raise _corrupt("bad table")
        seen.add(head["table"].lower())
        if pos + count > len(lines):
            raise _corrupt("wrong row count")
        rows = []
        for line in lines[pos:pos + count]:
            row = json.loads(line)
            if not isinstance(row, list) or len(row) != len(cols):
                raise _corrupt("bad row")
            rows.append(tuple(row))
        pos += count
        tables.append(Table(head["table"], cols, rows))
    return tables
