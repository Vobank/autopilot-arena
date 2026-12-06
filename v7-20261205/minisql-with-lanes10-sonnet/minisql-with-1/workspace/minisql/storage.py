"""Reading and writing the database file."""
import json
import os
import tempfile

from .errors import ExecutionError
from .lexer import _IDENT, KEYWORDS
from .schema import Column, Table

HEADER = "MINISQL 1"
_TYPES = ("INTEGER", "REAL", "TEXT")
_KEYS = ("name", "type", "primary_key", "not_null", "unique", "default")


def dumps(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def save(path, tables):
    """Atomically replace ``path`` with the serialized database."""
    text = dumps(tables)
    tmp = None
    try:
        directory = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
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


def _value_ok(col, v):
    if v is None:
        return True
    if isinstance(v, bool):
        return False
    if col.type == "INTEGER":
        return isinstance(v, int)
    if col.type == "REAL":
        return isinstance(v, float)
    return isinstance(v, str)


def _is_identifier(name):
    return (isinstance(name, str) and _IDENT.fullmatch(name) is not None
            and name.upper() not in KEYWORDS)


def _column(obj):
    if not isinstance(obj, dict) or any(k not in obj for k in _KEYS):
        raise _corrupt("bad column definition")
    flags = [obj[k] for k in ("primary_key", "not_null", "unique")]
    if (not _is_identifier(obj["name"]) or obj["type"] not in _TYPES
            or not all(isinstance(f, bool) for f in flags)):
        raise _corrupt("bad column definition")
    col = Column(obj["name"], obj["type"], *flags, default=obj["default"])
    if not _value_ok(col, col.default):
        raise _corrupt("bad default value")
    return col


def load(path):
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
        raise _corrupt("not valid UTF-8") from None
    if lines[-1].strip() == "":
        lines.pop()
    if not lines or lines[0].strip() != HEADER:
        raise _corrupt("bad header")
    tables = {}
    pos = 1
    while pos < len(lines):
        try:
            head = json.loads(lines[pos])
        except (ValueError, RecursionError):
            raise _corrupt("bad JSON") from None
        pos += 1
        if (not isinstance(head, dict) or not _is_identifier(head.get("table"))
                or not isinstance(head.get("columns"), list)
                or not isinstance(head.get("rows"), int) or isinstance(head["rows"], bool)
                or head["rows"] < 0):
            raise _corrupt("bad table header")
        cols = [_column(c) for c in head["columns"]]
        if len({c.lname for c in cols}) != len(cols) or head["table"].lower() in tables:
            raise _corrupt("duplicate name")
        n = head["rows"]
        if pos + n > len(lines):
            raise _corrupt("wrong row count")
        rows = []
        for line in lines[pos:pos + n]:
            try:
                row = json.loads(line)
            except ValueError:
                raise _corrupt("bad JSON") from None
            if (not isinstance(row, list) or len(row) != len(cols)
                    or not all(_value_ok(c, v) for c, v in zip(cols, row))):
                raise _corrupt("bad row")
            rows.append(tuple(row))
        pos += n
        if not cols or sum(c.primary_key for c in cols) > 1:
            raise _corrupt("bad schema")
        for i, c in enumerate(cols):
            vals = [r[i] for r in rows]
            if c.not_null and None in vals:
                raise _corrupt("NOT NULL violated")
            if c.unique:
                vals = [v for v in vals if v is not None]
                if len(set(vals)) != len(vals):
                    raise _corrupt("UNIQUE violated")
        tables[head["table"].lower()] = Table(head["table"], cols, rows)
    return tables
