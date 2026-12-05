"""Reading and writing the database file."""

import json
import os

from .errors import ExecutionError
from .table import Column, Table

HEADER = "MINISQL 1"
_TYPES = ("INTEGER", "REAL", "TEXT")


def _corrupt(detail):
    return ExecutionError(f"corrupt database file: {detail}")


def serialize(tables):
    """Return the file text for an ordered mapping of tables."""
    lines = [HEADER]
    for t in tables.values():
        cols = [
            {"name": c.name, "type": c.type, "primary_key": c.primary_key,
             "not_null": c.not_null, "unique": c.unique, "default": c.default}
            for c in t.columns
        ]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(row) for row in t.rows)
    return "\n".join(lines) + "\n"


def write_file(path, tables):
    """Atomically replace ``path`` with the serialized database."""
    text = serialize(tables)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    except OSError as e:
        raise ExecutionError(f"cannot write database file: {e}") from e


def _parse_column(obj):
    try:
        col = Column(
            name=obj["name"], type=obj["type"], primary_key=obj["primary_key"],
            not_null=obj["not_null"], unique=obj["unique"], default=obj["default"])
    except (KeyError, TypeError):
        raise _corrupt("bad column definition") from None
    if (not isinstance(col.name, str) or col.type not in _TYPES
            or not all(isinstance(x, bool) for x in (col.primary_key, col.not_null, col.unique))):
        raise _corrupt("bad column definition")
    _check_cell(col, col.default)
    return col


def _check_cell(col, v):
    if v is None:
        return v
    ok = {"INTEGER": type(v) is int, "REAL": type(v) in (int, float),
          "TEXT": type(v) is str}[col.type]
    if not ok:
        raise _corrupt("value does not match column type")
    return float(v) if col.type == "REAL" else v


def _check_constraints(table):
    for i, col in enumerate(table.columns):
        values = [r[i] for r in table.rows]
        if col.not_null and None in values:
            raise _corrupt("NULL in NOT NULL column")
        if col.unique:
            present = [v for v in values if v is not None]
            if len(set(present)) != len(present):
                raise _corrupt("duplicate value in UNIQUE column")


def read_file(path):
    """Load tables (ordered dict keyed by lower-case name); missing file -> empty."""
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8") from None
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    if text == "":
        return {}
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        raise _corrupt("bad header")
    tables = {}
    pos = 1
    try:
        while pos < len(lines):
            head = json.loads(lines[pos])
            pos += 1
            if (not isinstance(head, dict) or not isinstance(head.get("table"), str)
                    or not isinstance(head.get("columns"), list)
                    or type(head.get("rows")) is not int or head["rows"] < 0):
                raise _corrupt("bad table header")
            table = Table(head["table"], [_parse_column(c) for c in head["columns"]])
            if table.name.lower() in tables or len(table.index) != len(table.columns):
                raise _corrupt("duplicate name")
            n = head["rows"]
            if pos + n > len(lines):
                raise _corrupt("wrong row count")
            for line in lines[pos:pos + n]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(table.columns):
                    raise _corrupt("bad row")
                table.rows.append([_check_cell(c, v) for c, v in zip(table.columns, row)])
            pos += n
            _check_constraints(table)
            tables[table.name.lower()] = table
    except (ValueError, RecursionError) as e:  # bad JSON, int-size errors, absurd nesting
        raise _corrupt(f"bad JSON ({e})") from None
    return tables
