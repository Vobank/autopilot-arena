"""Whole-database file persistence (see README for the format)."""

import json
import os
import tempfile

from .catalog import Column, Table, check_type
from .errors import ExecutionError

HEADER = "MINISQL 1"


def dumps(tables):
    """Serialize a ``{lower_name: Table}`` mapping to the file format."""
    lines = [HEADER]
    for t in tables.values():
        cols = [dict(name=c.name, type=c.type, primary_key=c.primary_key,
                     not_null=c.not_null, unique=c.unique, default=c.default)
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(r) for r in t.rows)
    return "\n".join(lines) + "\n"


def save(path, tables):
    """Atomically write the database; raises OSError on failure."""
    data = dumps(tables)
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".minisql-", suffix=".tmp")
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
    return ExecutionError(f"corrupt database file: {why}")


def load(path):
    """Read a database file into a ``{lower_name: Table}`` mapping."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    if not raw:
        return {}
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not UTF-8") from None
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    tables = {}
    i = 1
    try:
        while i < len(lines):
            meta = json.loads(lines[i])
            i += 1
            name, ncols, nrows = meta["table"], meta["columns"], meta["rows"]
            if (not isinstance(name, str) or not isinstance(ncols, list) or not ncols
                    or type(nrows) is not int or nrows < 0 or name.lower() in tables):
                raise _corrupt("bad table header")
            cols = []
            for c in ncols:
                col = Column(c["name"], c["type"], c["primary_key"], c["not_null"],
                             c["unique"], c["default"])
                if (not isinstance(col.name, str) or col.type not in ("INTEGER", "REAL", "TEXT")
                        or any(type(x) is not bool for x in col[2:5])):
                    raise _corrupt("bad column")
                cols.append(col)
            if i + nrows > len(lines):
                raise _corrupt("wrong row count")
            rows = []
            for line in lines[i:i + nrows]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise _corrupt("bad row")
                rows.append([check_type(c, v) if v is not None else None
                             for c, v in zip(cols, row)])
            i += nrows
            tables[name.lower()] = Table(name, cols, rows)
    except ExecutionError as e:
        if str(e).startswith("corrupt database file"):
            raise
        raise _corrupt(str(e)) from None
    except (ValueError, KeyError, TypeError, IndexError) as e:
        raise _corrupt(str(e)) from None
    return tables
