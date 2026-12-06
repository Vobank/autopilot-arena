"""Whole-database file persistence (format ``MINISQL 1``)."""
import json
import os
import tempfile

from .errors import ExecutionError
from .model import Column, Table, coerce, type_name

HEADER = "MINISQL 1"


def save(path, tables):
    """Atomically write ``tables`` (dict of Table) to ``path``."""
    lines = [HEADER]
    for t in tables.values():
        cols = [{"name": c.name, "type": c.type, "primary_key": c.pk, "not_null": c.not_null,
                 "unique": c.unique, "default": c.default} for c in t.columns]
        lines.append(json.dumps({"table": t.name, "columns": cols, "rows": len(t.rows)}))
        lines.extend(json.dumps(list(r)) for r in t.rows)
    data = ("\n".join(lines) + "\n").encode("utf-8")
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   prefix=".minisql-", suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as e:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise ExecutionError(f"cannot write database file: {e}") from e


def load(path):
    """Read a database file; returns dict lower-name -> Table (empty if file is empty)."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ExecutionError(f"cannot read database file: {e}") from e
    if not raw:
        return {}
    try:
        return _parse(raw.decode("utf-8"))
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError,
            RecursionError) as e:
        raise ExecutionError(f"corrupt database file: {e}") from e


def _bad(msg):
    raise ValueError(msg)


def _parse(text):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != HEADER:
        _bad("bad header")
    tables, i = {}, 1
    while i < len(lines):
        head = json.loads(lines[i])
        i += 1
        name, n = head["table"], head["rows"]
        if not isinstance(name, str) or type(n) is not int or n < 0 or not head["columns"]:
            _bad("bad table header")
        cols = []
        for c in head["columns"]:
            if c["type"] not in ("INTEGER", "REAL", "TEXT") or not isinstance(c["name"], str):
                _bad("bad column")
            cols.append(Column(c["name"], c["type"], bool(c["primary_key"]),
                               bool(c["not_null"]), bool(c["unique"]), c["default"]))
        if len({c.key for c in cols}) != len(cols) or sum(c.pk for c in cols) > 1:
            _bad("bad schema")
        for c in cols:
            if c.default is not None or c.not_null:
                try:
                    c.default = coerce(name, c, c.default) if c.default is not None else None
                except ExecutionError as e:
                    raise ValueError(str(e))
        if name.lower() in tables:
            _bad("duplicate table")
        if i + n > len(lines):
            _bad("wrong row count")
        rows = []
        for line in lines[i:i + n]:
            row = json.loads(line)
            if not isinstance(row, list) or len(row) != len(cols):
                _bad("bad row")
            for k, (v, c) in enumerate(zip(row, cols)):
                if v is None or isinstance(v, bool):
                    if v is not None:
                        _bad("bad value")
                    continue
                if isinstance(v, (list, dict)) or (
                        type_name(v) != c.type and not (c.type == "REAL" and type_name(v) == "INTEGER")):
                    _bad("bad value")
                if c.type == "REAL":
                    row[k] = float(v)
            for c, v in zip(cols, row):
                if v is None and c.not_null:
                    _bad("NULL in NOT NULL column")
            rows.append(tuple(row))
        i += n
        for k, c in enumerate(cols):
            vals = [r[k] for r in rows if r[k] is not None]
            if c.unique and len(set(vals)) != len(vals):
                _bad("duplicate value in unique column")
        tables[name.lower()] = Table(name, cols, rows)
    return tables
