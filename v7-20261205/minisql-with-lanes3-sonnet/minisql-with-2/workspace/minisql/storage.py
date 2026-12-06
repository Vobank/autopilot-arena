"""Whole-database file format: reading and atomic writing."""
import json
import os
import tempfile

from .catalog import Column, Table
from .errors import ExecutionError

HEADER = "MINISQL 1"
_TYPES = ("INTEGER", "REAL", "TEXT")


def dumps(catalog):
    lines = [HEADER]
    for table in catalog.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.pk, "not_null": c.not_null,
                 "unique": c.unique, "default": c.default} for c in table.columns]
        lines.append(json.dumps({"table": table.name, "columns": cols, "rows": len(table.rows)}))
        for row in table.rows:
            lines.append(json.dumps(list(row)))
    return "\n".join(lines) + "\n"


def save(catalog, path):
    """Write ``catalog`` to ``path`` via a temp file and ``os.replace``."""
    try:
        data = dumps(catalog)
        directory = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=os.path.basename(path) + ".", suffix=".tmp")
    except (OSError, ValueError) as e:
        raise ExecutionError("cannot write database file: %s" % e)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise ExecutionError("cannot write database file: %s" % e)


def _corrupt(msg):
    return ExecutionError("corrupt database file: %s" % msg)


def _valid(col, v):
    if v is None:
        return True
    if type(v) is float and v != v:
        return False
    if col.type == "INTEGER":
        return type(v) is int
    if col.type == "REAL":
        return type(v) in (int, float)
    return type(v) is str


def _validate(table):
    """Re-check the invariants the catalog enforces."""
    cols = table.columns
    if len({c.name.lower() for c in cols}) != len(cols) or sum(c.pk for c in cols) > 1:
        raise ValueError("bad column set")
    for c in cols:
        if c.pk and not (c.not_null and c.unique):
            raise ValueError("bad primary key")
        if c.default is not None and not _valid(c, c.default):
            raise ValueError("bad default")
    for i, c in enumerate(cols):
        seen = set()
        for r in table.rows:
            v = r[i]
            if v != v or (v is None and c.not_null):
                raise ValueError("value violates constraint")
            if c.unique and v is not None:
                if v in seen:
                    raise ValueError("duplicate in unique column")
                seen.add(v)


def load(path):
    """Read a database file into an ordered dict of tables (lower name -> Table)."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ExecutionError("cannot read database file: %s" % e)
    if not raw:
        return {}
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not UTF-8")
    lines = text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    catalog, pos = {}, 1
    try:
        while pos < len(lines):
            head = json.loads(lines[pos])
            pos += 1
            if not isinstance(head, dict):
                raise ValueError("table header must be an object")
            cols = []
            for c in head["columns"]:
                if c["type"] not in _TYPES or not isinstance(c["name"], str):
                    raise ValueError("bad column")
                cols.append(Column(c["name"], c["type"], bool(c["primary_key"]), bool(c["not_null"]),
                                   bool(c["unique"]), c["default"]))
            name, count = head["table"], head["rows"]
            if not isinstance(name, str) or type(count) is not int or count < 0 or not cols:
                raise ValueError("bad table header")
            if name.lower() in catalog:
                raise ValueError("duplicate table")
            if pos + count > len(lines):
                raise ValueError("wrong row count")
            table = Table(name, cols)
            for _ in range(count):
                row = json.loads(lines[pos])
                pos += 1
                if not isinstance(row, list) or len(row) != len(cols):
                    raise ValueError("bad row")
                for c, v in zip(cols, row):
                    if not _valid(c, v):
                        raise ValueError("bad value")
                table.rows.append(tuple(float(v) if c.type == "REAL" and v is not None else v
                                        for c, v in zip(cols, row)))
            _validate(table)
            catalog[name.lower()] = table
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as e:
        raise _corrupt(str(e))
    return catalog
