"""Whole-database file format: reading and atomically writing."""

import json
import os
import tempfile

from .errors import ExecutionError

HEADER = "MINISQL 1"


class Column:
    __slots__ = ("name", "type", "primary_key", "not_null", "unique", "default")

    def __init__(self, name, type_, primary_key=False, not_null=False, unique=False, default=None):
        self.name = name
        self.type = type_
        self.primary_key = primary_key
        self.not_null = not_null or primary_key
        self.unique = unique or primary_key
        self.default = default


class Table:
    """A table. ``rows`` is replaced, never mutated, so snapshots are cheap."""

    def __init__(self, name, columns, rows=()):
        self.name = name
        self.columns = columns
        self.rows = list(rows)

    def with_rows(self, rows):
        return Table(self.name, self.columns, rows)


def dumps(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def write(path, tables):
    """Write atomically; raises OSError on failure (temp file removed)."""
    data = dumps(tables)
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _corrupt(why):
    return ExecutionError("corrupt database file: " + why)


def _check_value(col, v):
    if v is None:
        return v
    if col.type == "INTEGER" and type(v) is int:
        return v
    if col.type == "REAL" and type(v) in (int, float):
        return float(v)
    if col.type == "TEXT" and type(v) is str:
        return v
    raise _corrupt("bad value for column " + col.name)


def read(path):
    """Return an ordered dict of lower-case name -> Table."""
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            text = f.read()
    except UnicodeDecodeError:
        raise _corrupt("not UTF-8")
    except OSError as e:
        raise ExecutionError("cannot read database file: %s" % e)
    if text == "":
        return {}
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    tables = {}
    pos = 1

    def load(line):
        try:
            return json.loads(line)
        except (ValueError, RecursionError):
            raise _corrupt("bad JSON")

    while pos < len(lines):
        meta = load(lines[pos])
        pos += 1
        try:
            cols = [Column(c["name"], c["type"], c["primary_key"], c["not_null"], c["unique"], c["default"])
                    for c in meta["columns"]]
            name, count = meta["table"], meta["rows"]
            if not isinstance(name, str) or type(count) is not int or count < 0 or not cols \
                    or any(c.type not in ("INTEGER", "REAL", "TEXT") or not isinstance(c.name, str) for c in cols):
                raise TypeError
        except (KeyError, TypeError):
            raise _corrupt("bad table description")
        if pos + count > len(lines) or name.lower() in tables:
            raise _corrupt("wrong row count")
        rows = []
        for line in lines[pos:pos + count]:
            r = load(line)
            if not isinstance(r, list) or len(r) != len(cols):
                raise _corrupt("bad row")
            rows.append([_check_value(c, v) for c, v in zip(cols, r)])
        pos += count
        for c in cols:
            c.default = _check_value(c, c.default)
        tables[name.lower()] = Table(name, cols, rows)
    return tables
