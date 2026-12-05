"""Reading and writing the MINISQL text file format."""
import json
import os
import tempfile

from .errors import ExecutionError
from .expr import Column, Table

HEADER = "MINISQL 1"
TYPES = ("INTEGER", "REAL", "TEXT")
_COLUMN_KEYS = ("name", "type", "primary_key", "not_null", "unique", "default")


def _corrupt(detail):
    return ExecutionError(f"corrupt database file: {detail}")


def dumps(tables):
    """Serialize a {key: Table} mapping to the file text."""
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(row), allow_nan=False) for row in t.rows)
    return "\n".join(lines) + "\n"


def save(tables, path):
    """Atomically replace ``path`` with the serialized database."""
    tmp = None
    try:
        text = dumps(tables)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   prefix=os.path.basename(path) + ".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except (OSError, ValueError) as e:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}") from None


def _check_value(col, v):
    if v is None:
        if col.not_null:
            raise _corrupt(f"NULL in NOT NULL column {col.name}")
        return None
    t = type(v)
    if col.type == "INTEGER" and t is int or col.type == "TEXT" and t is str:
        return v
    if col.type == "REAL" and t in (int, float):
        return float(v)
    raise _corrupt(f"bad value in column {col.name}")


def _reject_constant(name):
    raise ValueError(name)


def _parse_table(line):
    try:
        head = json.loads(line, parse_constant=_reject_constant)
    except ValueError:
        raise _corrupt("bad JSON") from None
    if (not isinstance(head, dict) or type(head.get("table")) is not str
            or not isinstance(head.get("columns"), list) or not head["columns"]
            or type(head.get("rows")) is not int or head["rows"] < 0):
        raise _corrupt("bad table header")
    cols, names = [], set()
    for c in head["columns"]:
        if (not isinstance(c, dict) or any(k not in c for k in _COLUMN_KEYS)
                or type(c["name"]) is not str or c["type"] not in TYPES
                or any(type(c[k]) is not bool for k in ("primary_key", "not_null", "unique"))):
            raise _corrupt("bad column definition")
        if not c["name"] or c["name"].lower() in names:
            raise _corrupt("bad or duplicate column name")
        names.add(c["name"].lower())
        col = Column(c["name"], c["type"], c["primary_key"], c["not_null"], c["unique"])
        col.default = _check_value(col, c["default"]) if c["default"] is not None else None
        cols.append(col)
    return head["table"], cols, head["rows"]


def loads(text):
    """Parse file text into a {key: Table} mapping."""
    if text == "":
        return {}
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    tables, i = {}, 1
    while i < len(lines):
        name, cols, count = _parse_table(lines[i])
        if name.lower() in tables:
            raise _corrupt(f"duplicate table {name}")
        if i + count >= len(lines):
            raise _corrupt("wrong row count")
        rows = []
        for line in lines[i + 1:i + 1 + count]:
            try:
                raw = json.loads(line, parse_constant=_reject_constant)
            except ValueError:
                raise _corrupt("bad JSON") from None
            if not isinstance(raw, list) or len(raw) != len(cols):
                raise _corrupt("bad row")
            rows.append(tuple(_check_value(c, v) for c, v in zip(cols, raw)))
        for k, c in enumerate(cols):
            vals = [r[k] for r in rows if r[k] is not None]
            if c.unique and len(set(vals)) != len(vals):
                raise _corrupt(f"duplicate values in unique column {c.name}")
        if sum(c.primary_key for c in cols) > 1:
            raise _corrupt("multiple primary keys")
        tables[name.lower()] = Table(name, cols, rows)
        i += count + 1
    return tables


def load(path):
    """Load the database at ``path``; a missing file is an empty database."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from None
    try:
        return loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8") from None
    except RecursionError:
        raise _corrupt("nesting too deep") from None
