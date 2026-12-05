"""File persistence: a line-oriented text format (see README)."""
import json
import os
import tempfile

from .catalog import Column, Table, TYPES
from .errors import ExecutionError

HEADER = "MINISQL 1"


def dump(tables):
    """Serialize ``{key: Table}`` to the file text."""
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.pk, "not_null": c.not_null,
                 "unique": c.unique, "default": c.default} for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(row) for row in t.rows)
    return "\n".join(lines) + "\n"


def write_file(path, text):
    """Atomically replace ``path`` with ``text``; any OSError becomes ExecutionError."""
    directory = os.path.dirname(os.path.abspath(path))
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=os.path.basename(path) + ".",
                                   suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {exc}") from exc


def _corrupt(reason):
    return ExecutionError(f"corrupt database file: {reason}")


def read_file(path):
    """Load ``{key: Table}`` from ``path`` (an empty file is an empty database)."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as exc:
        raise ExecutionError(f"cannot read database file: {exc}") from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8") from None
    if text == "":
        return {}
    return _parse(text)


def _json(line):
    try:
        return json.loads(line)
    except ValueError:
        raise _corrupt("bad JSON") from None


def _parse(text):
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if not lines or lines[0].strip() != HEADER:
        raise _corrupt("bad header")
    tables, pos = {}, 1
    while pos < len(lines):
        meta = _json(lines[pos])
        pos += 1
        table = _build_table(meta)
        n = meta["rows"]
        if pos + n > len(lines):
            raise _corrupt("wrong row count")
        for line in lines[pos:pos + n]:
            table.rows.append(_check_row(table, _json(line)))
        pos += n
        key = table.name.lower()
        if key in tables:
            raise _corrupt("duplicate table")
        tables[key] = table
    return tables


def _build_table(meta):
    try:
        if not isinstance(meta["table"], str) or type(meta["rows"]) is not int or meta["rows"] < 0:
            raise ValueError
        cols = []
        for c in meta["columns"]:
            col = Column(c["name"], c["type"], bool(c["primary_key"]), bool(c["not_null"]),
                         bool(c["unique"]), c["default"])
            if not isinstance(col.name, str) or col.type not in TYPES:
                raise ValueError
            col.default = col.coerce(col.default)
            cols.append(col)
        if not cols or len({c.name.lower() for c in cols}) != len(cols):
            raise ValueError
    except (KeyError, TypeError, ValueError, ExecutionError):
        raise _corrupt("bad table description") from None
    return Table(meta["table"], cols)


def _check_row(table, row):
    if not isinstance(row, list) or len(row) != len(table.columns):
        raise _corrupt("wrong row width")
    out = []
    for col, v in zip(table.columns, row):
        if isinstance(v, bool):
            raise _corrupt("bad value")
        try:
            out.append(col.coerce(v))
        except ExecutionError:
            raise _corrupt("value does not match column type") from None
    return out
