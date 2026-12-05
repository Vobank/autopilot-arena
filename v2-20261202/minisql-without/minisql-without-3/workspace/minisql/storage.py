"""File persistence (see README of the task for the format)."""
import json
import os
import tempfile

from .errors import ExecutionError
from .schema import Column, Table

HEADER = "MINISQL 1"


def dump(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.pk, "not_null": c.nn,
                 "unique": c.unique, "default": c.default} for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def save(path, tables):
    """Atomically write the database; raises ExecutionError on OSError."""
    data = dump(tables)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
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


def load(path):
    with open(path, "rb") as f:
        raw = f.read()
    if not raw:
        return {}
    try:
        lines = raw.decode("utf-8").split("\n")
        if lines[-1] == "":
            lines.pop()
        if lines[0] != HEADER:
            raise _corrupt("bad header")
        tables, pos = {}, 1
        while pos < len(lines):
            head = json.loads(lines[pos])
            pos += 1
            cols = [Column(c["name"], c["type"], c["primary_key"], c["not_null"], c["unique"],
                           c["default"]) for c in head["columns"]]
            if any(c.type not in ("INTEGER", "REAL", "TEXT") for c in cols):
                raise _corrupt("bad column type")
            t = Table(head["table"], cols)
            n = head["rows"]
            if not isinstance(n, int) or pos + n > len(lines):
                raise _corrupt("wrong row count")
            for line in lines[pos:pos + n]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise _corrupt("bad row")
                t.rows.append(tuple(float(v) if c.type == "REAL" and isinstance(v, int)
                                    else v for c, v in zip(cols, row)))
            pos += n
            if t.name.lower() in tables:
                raise _corrupt("duplicate table")
            tables[t.name.lower()] = t
        return tables
    except ExecutionError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise _corrupt(str(e)) from e
