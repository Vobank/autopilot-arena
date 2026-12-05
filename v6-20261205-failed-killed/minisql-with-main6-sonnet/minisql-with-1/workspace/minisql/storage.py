"""Reading and writing the database file."""
import json
import os
import tempfile

from .errors import ExecutionError
from .model import Column, Table

HEADER = "MINISQL 1"


def _corrupt(detail):
    return ExecutionError(f"corrupt database file: {detail}")


def save(path, tables):
    """Atomically write all tables to ``path`` (temp file + os.replace)."""
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    data = ("\n".join(lines) + "\n").encode("utf-8")
    tmp = None
    try:
        directory = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=os.path.basename(path) + ".",
                                   suffix=".tmp")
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
        raise ExecutionError(f"cannot write database file: {e}") from e


def _check_value(col, v):
    if v is None:
        return None
    if col.type == "INTEGER" and type(v) is int:
        return v
    if col.type == "REAL" and type(v) in (int, float):
        return float(v)
    if col.type == "TEXT" and type(v) is str:
        return v
    raise _corrupt(f"bad value for column {col.name}")


def load(path):
    """Read ``path`` into a dict of lower-case name -> Table (empty if missing)."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    if not raw:
        return {}
    try:
        lines = raw.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        raise _corrupt("not UTF-8") from None
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    tables, i = {}, 1
    try:
        while i < len(lines):
            head = json.loads(lines[i])
            i += 1
            if not isinstance(head, dict) or not isinstance(head.get("table"), str) \
                    or not isinstance(head.get("columns"), list) \
                    or type(head.get("rows")) is not int or head["rows"] < 0:
                raise _corrupt("bad table header")
            cols = []
            for c in head["columns"]:
                if not isinstance(c, dict) or not isinstance(c.get("name"), str) \
                        or c.get("type") not in ("INTEGER", "REAL", "TEXT") \
                        or any(type(c.get(k)) is not bool
                               for k in ("primary_key", "not_null", "unique")) or "default" not in c:
                    raise _corrupt("bad column")
                col = Column(c["name"], c["type"], c["primary_key"], c["not_null"], c["unique"])
                col.default = _check_value(col, c["default"])
                cols.append(col)
            key = head["table"].lower()
            if key in tables or not cols:
                raise _corrupt("bad table")
            if len({c.name.lower() for c in cols}) != len(cols)                     or sum(c.primary_key for c in cols) > 1:
                raise _corrupt("bad schema")
            if i + head["rows"] > len(lines):
                raise _corrupt("wrong row count")
            rows = []
            for line in lines[i:i + head["rows"]]:
                r = json.loads(line)
                if not isinstance(r, list) or len(r) != len(cols):
                    raise _corrupt("bad row")
                rows.append(tuple(_check_value(c, v) for c, v in zip(cols, r)))
            i += head["rows"]
            for k, c in enumerate(cols):
                vals = [r[k] for r in rows if r[k] is not None]
                if (c.not_null and len(vals) != len(rows))                         or (c.unique and len(set(vals)) != len(vals)):
                    raise _corrupt(f"constraint violated in column {c.name}")
            tables[key] = Table(head["table"], cols, rows)
    except (ValueError, RecursionError) as e:  # includes json.JSONDecodeError
        raise _corrupt(str(e)) from None
    return tables
