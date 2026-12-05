"""File persistence: serialize/load the whole database, atomic replace on write."""
import json
import os
import tempfile

from .errors import ExecutionError
from .schema import Column, Table, check_unique_all, coerce

HEADER = "MINISQL 1"


def serialize(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [
            {"name": c.name, "type": c.type, "primary_key": c.primary_key, "not_null": c.not_null,
             "unique": c.unique, "default": c.default}
            for c in t.columns
        ]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def write_file(path, tables):
    """Write via a temporary file in the same directory and ``os.replace``."""
    text = serialize(tables)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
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
        raise ExecutionError(f"cannot write database file: {e}") from None


def _corrupt(why):
    return ExecutionError(f"corrupt database file: {why}")


_TYPES = {"INTEGER": int, "REAL": float, "TEXT": str}


def _column(d):
    try:
        name, typ = d["name"], d["type"]
        flags = [d[k] for k in ("primary_key", "not_null", "unique")]
        default = d["default"]
    except (KeyError, TypeError):
        raise _corrupt("bad column definition") from None
    if not isinstance(name, str) or typ not in _TYPES or not all(isinstance(f, bool) for f in flags):
        raise _corrupt("bad column definition")
    return Column(name, typ, *flags, default)


def _check_value(col, v):
    if v is None:
        return
    want = _TYPES[col.type]
    ok = type(v) is want or (want is float and type(v) is int)
    if not ok:
        raise _corrupt(f"bad value for column {col.name}")


def load_file(path):
    """Read a database file; returns an ordered dict of lower-case name -> Table."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8") from None
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from None
    tables = {}
    if text == "":
        return tables
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    pos = 1
    while pos < len(lines):
        try:
            head = json.loads(lines[pos])
            cols = [_column(c) for c in head["columns"]]
            count, name = head["rows"], head["table"]
        except ExecutionError:
            raise
        except (ValueError, KeyError, TypeError):
            raise _corrupt("bad table header") from None
        if not isinstance(name, str) or type(count) is not int or count < 0 or not cols:
            raise _corrupt("bad table header")
        pos += 1
        if pos + count > len(lines):
            raise _corrupt("wrong row count")
        rows = []
        for line in lines[pos:pos + count]:
            try:
                row = json.loads(line)
            except ValueError:
                raise _corrupt("bad row") from None
            if not isinstance(row, list) or len(row) != len(cols):
                raise _corrupt("bad row")
            for c, v in zip(cols, row):
                _check_value(c, v)
            rows.append(tuple(float(v) if c.type == "REAL" and v is not None else v for c, v in zip(cols, row)))
        pos += count
        if name.lower() in tables:
            raise _corrupt("duplicate table")
        table = Table(name, cols, rows)
        if len(table.index) != len(cols) or sum(c.primary_key for c in cols) > 1:
            raise _corrupt("bad columns")
        try:
            for row in rows:
                for c, v in zip(cols, row):
                    coerce(table, c, v)
            check_unique_all(table, rows)
        except ExecutionError as e:
            raise _corrupt(str(e)) from None
        tables[name.lower()] = table
    return tables
