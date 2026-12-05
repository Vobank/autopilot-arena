"""Table model and the on-disk file format."""
import json
import os
import tempfile
from dataclasses import dataclass, replace

from .errors import ExecutionError


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: object = None


@dataclass(frozen=True)
class Table:
    """A table. Instances are never mutated; DML swaps in a copy with new ``rows``."""
    name: str
    columns: tuple
    rows: tuple = ()

    def with_rows(self, rows):
        return replace(self, rows=tuple(rows))

    def index(self, name):
        for i, c in enumerate(self.columns):
            if c.name.lower() == name.lower():
                return i
        raise ExecutionError(f"no such column: {name}")


def serialize(tables):
    lines = ["MINISQL 1"]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key, "not_null": c.not_null,
                 "unique": c.unique, "default": c.default} for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def save(path, tables):
    """Atomically write the database; raise ExecutionError (file untouched) on OSError."""
    data = serialize(tables)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError as e:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}") from e


def load(path):
    """Read a database file into an ordered dict of lower-case name -> Table."""
    try:
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise ExecutionError(f"corrupt database file: {e}") from e
    if text == "":
        return {}
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    try:
        if lines[0].strip() != "MINISQL 1":
            raise ValueError("bad header")
        tables, pos = {}, 1
        while pos < len(lines):
            head = json.loads(lines[pos])
            cols = tuple(Column(**{k: c[k] for k in
                                   ("name", "type", "primary_key", "not_null", "unique", "default")})
                         for c in head["columns"])
            n = head["rows"]
            if not isinstance(n, int) or n < 0 or pos + n > len(lines) - 1:
                raise ValueError("wrong row count")
            rows = []
            for line in lines[pos + 1:pos + 1 + n]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise ValueError("bad row")
                rows.append(tuple(row))
            tables[head["table"].lower()] = Table(head["table"], cols, tuple(rows))
            pos += 1 + n
        return tables
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as e:
        raise ExecutionError(f"corrupt database file: {e}") from e
