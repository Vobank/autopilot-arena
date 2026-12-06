"""Whole-database file format (see README) with atomic writes."""
import json
import os
import tempfile

from .errors import ExecutionError
from .table import Column, Table

_HEADER = "MINISQL 1"
_TYPES = {"INTEGER": int, "REAL": float, "TEXT": str}


def dumps(tables):
    out = [_HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        out.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        out.extend(json.dumps(r) for r in t.rows)
    return "\n".join(out) + "\n"


def save(path, tables):
    """Write atomically via a temporary file; raises ExecutionError on OSError."""
    data = dumps(tables)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   prefix=os.path.basename(path) + ".", suffix=".tmp")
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


def _value(typ, v):
    if v is None:
        return None
    if isinstance(v, bool):
        raise _corrupt("bad value")
    if typ == "REAL" and isinstance(v, (int, float)):
        return float(v)
    if not isinstance(v, _TYPES[typ]):
        raise _corrupt("value does not match column type")
    return v


def load(path):
    """Return the tables dict stored at ``path``."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not UTF-8") from None
    if not text.strip():
        return {}
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if lines[0].rstrip("\r") != _HEADER:
        raise _corrupt("bad header")
    tables, pos = {}, 1
    try:
        while pos < len(lines):
            head = json.loads(lines[pos])
            pos += 1
            cols = [Column(c["name"], c["type"], c["primary_key"], c["not_null"], c["unique"],
                           c["default"]) for c in head["columns"]]
            n = head["rows"]
            if not isinstance(head["table"], str) or not cols or type(n) is not int or n < 0:
                raise _corrupt("bad table header")
            if any(c.type not in _TYPES or not isinstance(c.name, str) for c in cols):
                raise _corrupt("bad column")
            t = Table(head["table"], cols)
            if t.name.lower() in tables or len(t.colmap) != len(cols):
                raise _corrupt("duplicate name")
            if pos + n > len(lines):
                raise _corrupt("wrong row count")
            for line in lines[pos:pos + n]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise _corrupt("bad row")
                t.rows.append([_value(c.type, v) for c, v in zip(cols, row)])
            pos += n
            tables[t.name.lower()] = t
    except ExecutionError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
        raise _corrupt(str(e)) from None
    return tables
