"""Table model, value coercion and the on-disk text format."""
import json

from .errors import ExecutionError

HEADER = "MINISQL 1"
TYPES = ("INTEGER", "REAL", "TEXT")


class Column:
    __slots__ = ("name", "type", "pk", "not_null", "unique", "default")

    def __init__(self, name, type_, pk=False, not_null=False, unique=False, default=None):
        self.name, self.type = name, type_
        self.pk = pk
        self.not_null = not_null or pk
        self.unique = unique or pk
        self.default = default


class Table:
    """Immutable by convention: rows (a list of tuples) is replaced, never edited."""
    __slots__ = ("name", "columns", "rows")

    def __init__(self, name, columns, rows):
        self.name, self.columns, self.rows = name, columns, rows


def type_name(v):
    return "INTEGER" if type(v) is int else "REAL" if type(v) is float else "TEXT"


def coerce(col, v):
    """Type-check v for column col and return the value to store."""
    if v is None:
        return None
    got = type_name(v)
    if col.type == got:
        return v
    if col.type == "REAL" and got == "INTEGER":
        return float(v)
    raise ExecutionError(
        f"type mismatch for column {col.name}: expected {col.type}, got {got}")


def check_not_null(table_name, col, v):
    if v is None and col.not_null:
        raise ExecutionError(f"NOT NULL constraint failed: {table_name}.{col.name}")


def unique_violation(table_name, col):
    return ExecutionError(f"UNIQUE constraint failed: {table_name}.{col.name}")


# -- serialization ---------------------------------------------------------

def dump(tables):
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.pk, "not_null": c.not_null,
                 "unique": c.unique, "default": c.default} for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    return "\n".join(lines) + "\n"


def _corrupt(why):
    return ExecutionError(f"corrupt database file: {why}")


def load(text):
    """Parse the file text into a dict of lowercase name -> Table."""
    if text == "":
        return {}
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if not lines or lines[0] != HEADER:
        raise _corrupt("bad header")
    tables = {}
    pos = 1
    try:
        while pos < len(lines):
            meta = json.loads(lines[pos])
            pos += 1
            columns = [_load_column(c) for c in meta["columns"]]
            count = meta["rows"]
            name = meta["table"]
            if (not isinstance(name, str) or not columns or type(count) is not int
                    or count < 0 or name.lower() in tables):
                raise _corrupt("bad table definition")
            if pos + count > len(lines):
                raise _corrupt("wrong row count")
            rows = []
            for line in lines[pos:pos + count]:
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(columns):
                    raise _corrupt("bad row")
                rows.append(tuple(coerce(c, v) for c, v in zip(columns, row)))
            pos += count
            tables[name.lower()] = Table(name, columns, rows)
    except ExecutionError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise _corrupt(str(e)) from e
    return tables


def _load_column(c):
    if c["type"] not in TYPES or not isinstance(c["name"], str):
        raise _corrupt("bad column")
    flags = [c["primary_key"], c["not_null"], c["unique"]]
    if not all(isinstance(f, bool) for f in flags):
        raise _corrupt("bad column")
    col = Column(c["name"], c["type"], *flags)
    col.default = coerce(col, c["default"])
    return col
