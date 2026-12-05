"""Database file format: reading and atomically writing the whole database."""
import json
import os
import tempfile

from .errors import ExecutionError
from .model import Column, Table

HEADER = "MINISQL 1"
_TYPES = {"INTEGER": int, "REAL": float, "TEXT": str}
_TYPE_NAMES = {v: k for k, v in _TYPES.items()}


def serialize(tables):
    """Render the tables (dict of Table) as file text."""
    lines = [HEADER]
    for t in tables.values():
        cols = [
            {"name": c.name, "type": _TYPE_NAMES[c.type], "primary_key": c.primary_key,
             "not_null": c.not_null, "unique": c.unique, "default": c.default}
            for c in t.columns
        ]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def _corrupt(detail):
    return ExecutionError(f"corrupt database file: {detail}")


def deserialize(data):
    """Parse file bytes into a dict of lowercase name -> Table."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8") from None
    if not text.strip():
        return {}
    lines = text.split("\n")
    if lines[-1].strip() == "":
        lines.pop()
    if lines[0].strip() != HEADER:
        raise _corrupt("bad header")
    tables, pos = {}, 1
    try:
        while pos < len(lines):
            meta = json.loads(lines[pos])
            pos += 1
            columns = [
                Column(c["name"], _TYPES[c["type"]], bool(c["primary_key"]), bool(c["not_null"]),
                       bool(c["unique"]), c["default"])
                for c in meta["columns"]
            ]
            count = meta["rows"]
            if not isinstance(count, int) or count < 0 or pos + count > len(lines):
                raise _corrupt("wrong row count")
            rows = []
            for line in lines[pos:pos + count]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(columns):
                    raise _corrupt("bad row")
                rows.append(tuple(row))
            pos += count
            name = meta["table"]
            if not isinstance(name, str) or name.lower() in tables:
                raise _corrupt("bad table name")
            tables[name.lower()] = Table(name, columns, rows)
    except ExecutionError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError):
        raise _corrupt("bad content") from None
    return tables


def load(path):
    """Load the database at ``path``; a missing file is an empty database."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from None
    return deserialize(data)


def save(path, tables):
    """Write via a temporary file in the same directory and ``os.replace``."""
    text = serialize(tables)
    directory = os.path.dirname(os.path.abspath(path))
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=os.path.basename(path) + ".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        try:
            mode = os.stat(path).st_mode & 0o777
        except OSError:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError as e:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}") from None
