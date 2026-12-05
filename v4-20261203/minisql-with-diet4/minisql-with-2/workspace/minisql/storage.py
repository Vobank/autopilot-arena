"""File persistence: a line-based format (header, then per table a JSON header line and row lines)."""

import json
import os
import tempfile

from .errors import ExecutionError
from .schema import Column, Table, check_unique

HEADER = "MINISQL 1"
_COLUMN_KEYS = ("name", "type", "primary_key", "not_null", "unique", "default")


def dumps(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{k: getattr(c, k) for k in _COLUMN_KEYS} for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def save(path, tables):
    """Atomically write the whole database; raises ExecutionError on OSError."""
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   prefix=os.path.basename(path) + ".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(dumps(tables))
        os.replace(tmp, path)
    except (OSError, ValueError) as e:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}") from None


def _corrupt(why):
    return ExecutionError(f"corrupt database file: {why}")


def _valid(col, v):
    if v is None:
        return not col.not_null
    kinds = {"INTEGER": (int,), "REAL": (int, float), "TEXT": (str,)}[col.type]
    return type(v) in kinds


def _check_columns(cols):
    names = set()
    for c in cols:
        flags = (c.primary_key, c.not_null, c.unique)
        if (c.type not in ("INTEGER", "REAL", "TEXT") or not isinstance(c.name, str)
                or c.name.lower() in names or any(type(f) is not bool for f in flags)
                or not _valid(Column("d", c.type), c.default)):
            raise _corrupt("bad column")
        names.add(c.name.lower())


def load(path):
    """Read a database file into {lower_name: Table}; a missing file gives an empty database."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8") from None
    if not text:
        return {}
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != HEADER:
        raise _corrupt("bad header")
    tables, pos = {}, 1
    try:
        while pos < len(lines):
            head = json.loads(lines[pos])
            pos += 1
            cols = [Column(**{k: c[k] for k in _COLUMN_KEYS}) for c in head["columns"]]
            _check_columns(cols)
            n = head["rows"]
            if not isinstance(n, int) or isinstance(n, bool) or n < 0 or pos + n > len(lines):
                raise _corrupt("wrong row count")
            rows = []
            for line in lines[pos:pos + n]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise _corrupt("bad row")
                if not all(_valid(c, v) for c, v in zip(cols, row)):
                    raise _corrupt("bad value")
                rows.append(tuple(float(v) if c.type == "REAL" and v is not None else v
                                  for c, v in zip(cols, row)))
            pos += n
            if not isinstance(head["table"], str) or head["table"].lower() in tables:
                raise _corrupt("bad table name")
            table = Table(head["table"], cols, rows)
            try:
                check_unique(table, rows)
            except ExecutionError:
                raise _corrupt("constraint violated") from None
            tables[head["table"].lower()] = table
    except ExecutionError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError):
        raise _corrupt("bad content") from None
    return tables
