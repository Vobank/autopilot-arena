"""Table model, value checking and the on-disk file format."""
import json
import os
import tempfile
from dataclasses import dataclass

from .errors import ExecutionError
from .evaluator import type_name

HEADER = "MINISQL 1"
TYPES = ("INTEGER", "REAL", "TEXT")


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: object = None

    @property
    def key(self):
        return self.name.lower()


@dataclass(frozen=True)
class Table:
    """Immutable by convention: statements replace ``rows`` with a new list."""

    name: str
    columns: tuple
    rows: list

    @property
    def key(self):
        return self.name.lower()

    def index_of(self, name):
        key = name.lower()
        for i, c in enumerate(self.columns):
            if c.key == key:
                return i
        return None


def coerce(col, value):
    """Type-check ``value`` for ``col`` and return the value to store."""
    if value is None:
        return None
    ok = {"INTEGER": isinstance(value, int), "REAL": isinstance(value, (int, float)),
          "TEXT": isinstance(value, str)}[col.type]
    if not ok:
        raise ExecutionError(f"type mismatch for column {col.name}: expected {col.type}, "
                             f"got {type_name(value)}")
    return float(value) if col.type == "REAL" else value


def check_value(table, col, value):
    """Type check then NOT NULL check; returns the value to store."""
    value = coerce(col, value)
    if value is None and col.not_null:
        raise ExecutionError(f"NOT NULL constraint failed: {table.name}.{col.name}")
    return value


def unique_error(table, col):
    return ExecutionError(f"UNIQUE constraint failed: {table.name}.{col.name}")


# -- persistence -------------------------------------------------------
def dump(tables):
    """Serialize ``tables`` (an iterable of Table) to the file text."""
    lines = [HEADER]
    for t in tables:
        cols = [{"name": c.name, "type": c.type, "primary_key": c.primary_key,
                 "not_null": c.not_null, "unique": c.unique, "default": c.default}
                for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(r) for r in t.rows)
    return "\n".join(lines) + "\n"


def write_atomic(path, text):
    """Write ``text`` to ``path`` through a temporary file and os.replace."""
    directory = os.path.dirname(os.path.abspath(path))
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=os.path.basename(path) + ".",
                                   suffix=".tmp")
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


def _load_column(d):
    keys = ("name", "type", "primary_key", "not_null", "unique", "default")
    if not isinstance(d, dict) or any(k not in d for k in keys):
        raise _corrupt("bad column definition")
    if not isinstance(d["name"], str) or d["type"] not in TYPES or not all(
            isinstance(d[k], bool) for k in ("primary_key", "not_null", "unique")):
        raise _corrupt("bad column definition")
    col = Column(d["name"], d["type"], d["primary_key"], d["not_null"], d["unique"],
                 d["default"])
    try:
        return Column(**{**col.__dict__, "default": coerce(col, d["default"])})
    except ExecutionError:
        raise _corrupt("bad default value") from None


def load(path):
    """Read a database file; returns a dict of lower-case name -> Table."""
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
        lines = [ln.rstrip("\r") for ln in raw.decode("utf-8").split("\n")]
    except UnicodeDecodeError:
        raise _corrupt("not UTF-8") from None
    if lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != HEADER:
        raise _corrupt("bad header")
    tables, pos = {}, 1
    try:
        while pos < len(lines):
            head = json.loads(lines[pos])
            pos += 1
            if not isinstance(head, dict) or not isinstance(head.get("table"), str) \
                    or not isinstance(head.get("columns"), list) \
                    or not isinstance(head.get("rows"), int) or head["rows"] < 0 \
                    or not head["columns"]:
                raise _corrupt("bad table header")
            cols = tuple(_load_column(c) for c in head["columns"])
            if pos + head["rows"] > len(lines):
                raise _corrupt("wrong row count")
            table = Table(head["table"], cols, [])
            for line in lines[pos:pos + head["rows"]]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise _corrupt("bad row")
                table.rows.append(_load_row(table, row))
            pos += head["rows"]
            _validate_table(table)
            if table.key in tables:
                raise _corrupt("duplicate table")
            tables[table.key] = table
    except (ValueError, RecursionError) as e:
        raise _corrupt(f"bad JSON ({e})") from None
    return tables


def _load_row(table, row):
    out = []
    for col, v in zip(table.columns, row):
        if isinstance(v, (bool, list, dict)):
            raise _corrupt("bad value")
        try:
            out.append(check_value(table, col, v))
        except ExecutionError:
            raise _corrupt("value does not match column") from None
    return out


def _validate_table(table):
    """Reject files whose table violates its own schema (duplicates, UNIQUE, names)."""
    names = [c.key for c in table.columns]
    if not table.name or "" in names or len(set(names)) != len(names):
        raise _corrupt("bad table or column names")
    if sum(c.primary_key for c in table.columns) > 1:
        raise _corrupt("multiple primary keys")
    for i, col in enumerate(table.columns):
        if col.primary_key and not (col.not_null and col.unique):
            raise _corrupt("bad primary key definition")
        if col.unique:
            vals = [r[i] for r in table.rows if r[i] is not None]
            if len(set(vals)) != len(vals):
                raise _corrupt("UNIQUE violated in stored rows")
