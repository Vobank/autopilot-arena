"""Table model, value coercion and the on-disk format."""
import json
import os
from collections import namedtuple

from .errors import ExecutionError
from .expr import type_name

Column = namedtuple("Column", "name type pk not_null unique default")
TYPES = ("INTEGER", "REAL", "TEXT")


class Table:
    """A table; ``rows`` is a list of tuples. Assigning ``rows`` drops the UNIQUE value caches."""

    def __init__(self, name, cols, rows=None):
        self.name = name
        self.cols = cols
        self._ucache = {}
        self.rows = rows if rows is not None else []
        self.index = {c.name.lower(): i for i, c in enumerate(cols)}

    @property
    def rows(self):
        return self._rows

    @rows.setter
    def rows(self, value):
        self._rows = value
        self._ucache = {}

    def unique_values(self, i):
        """Cached set of the non-NULL values of column ``i`` (kept current by insert)."""
        s = self._ucache.get(i)
        if s is None:
            s = self._ucache[i] = {r[i] for r in self._rows if r[i] is not None}
        return s


def coerce(col, v):
    """Type check (NULL always passes) and normalise REAL columns to float."""
    if v is None:
        return None
    if isinstance(v, bool):
        raise ExecutionError("boolean value")
    ok = (col.type == "INTEGER" and isinstance(v, int)) or \
         (col.type == "REAL" and isinstance(v, (int, float))) or \
         (col.type == "TEXT" and isinstance(v, str))
    if not ok:
        raise ExecutionError(f"type mismatch for column {col.name}: expected {col.type}, "
                             f"got {type_name(v).upper()}")
    return float(v) if col.type == "REAL" else v



def dump(tables):
    """Serialize ``tables`` (dict of Table, creation order) to the file text."""
    lines = ["MINISQL 1"]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.pk, "not_null": c.not_null,
                 "unique": c.unique, "default": c.default} for c in t.cols]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}, allow_nan=False))
        lines.extend(json.dumps(list(r), allow_nan=False) for r in t.rows)
    return "\n".join(lines) + "\n"


def _corrupt(why):
    return ExecutionError(f"corrupt database file: {why}")


def load(text):
    """Parse file text into a dict of Table; raises ExecutionError when corrupt."""
    tables = {}
    if text == "":
        return tables
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != "MINISQL 1":
        raise _corrupt("bad header")
    pos = 1
    try:
        while pos < len(lines):
            head = json.loads(lines[pos])
            pos += 1
            cols = []
            for c in head["columns"]:
                if c["type"] not in TYPES:
                    raise ValueError("bad column type")
                cols.append(Column(c["name"], c["type"], bool(c["primary_key"]),
                                   bool(c["not_null"]), bool(c["unique"]), c["default"]))
            if not cols or len({c.name.lower() for c in cols}) != len(cols):
                raise ValueError("bad column list")
            cols = [c._replace(default=coerce(c, c.default)) for c in cols]
            n = head["rows"]
            if not isinstance(head["table"], str) or not isinstance(n, int) or isinstance(n, bool) \
                    or n < 0 or pos + n > len(lines) or head["table"].lower() in tables:
                raise ValueError("bad table header")
            rows = []
            for line in lines[pos:pos + n]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise ValueError("bad row")
                rows.append(tuple(coerce(c, v) for c, v in zip(cols, row)))
            pos += n
            for i, c in enumerate(cols):
                vals = [r[i] for r in rows if r[i] is not None]
                if (c.not_null and len(vals) != len(rows)) or (c.unique and len(set(vals)) != len(vals)):
                    raise ValueError(f"constraint violated in column {c.name}")
            tables[head["table"].lower()] = Table(head["table"], cols, rows)
    except ExecutionError as e:
        raise _corrupt(str(e)) from None
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
        raise _corrupt(str(e)) from None
    return tables


def read_file(path):
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except UnicodeDecodeError:
        raise _corrupt("not valid UTF-8") from None
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from None
    return load(text)


def write_file(path, tables):
    """Atomically replace ``path``; raises OSError (temporary file already removed)."""
    try:
        text = dump(tables)
    except (ValueError, RecursionError) as e:
        raise OSError(f"cannot serialize database: {e}") from None
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except (OSError, ValueError):
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
