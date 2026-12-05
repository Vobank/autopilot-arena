# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.db") to persist
db.executescript("""
    CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0);
    INSERT INTO t (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
rows = db.execute("SELECT name, score FROM t ORDER BY id DESC")  # [('bob', 0.0), ('ann', 0.0)]
print(db.columns)                   # ['name', 'score']
```

## API

- `connect(path=None) -> Database`; `path` may be a `str` or path-like. A missing file is
  created on the first write; an empty file is an empty database.
- `Database.execute(sql)` runs exactly one statement (optional trailing `;`) and returns a
  list of tuples (SELECT) or `[]`. `executescript(sql)` parses all statements first, runs them
  in order and returns the last result. A non-`str` argument raises `TypeError`.
- `Database.columns` – output column names of the last successful SELECT.
- `Database.in_transaction`, `Database.close()` (rolls back an open transaction).

## Errors

- `SQLError(ValueError)` – lexical/syntax errors; `.line`, `.column` (1-based);
  `str(e) == "<line>:<column>: <message>"`.
- `ExecutionError(Exception)` – everything else (unknown tables/columns, type and
  constraint violations, corrupt files, write failures...). Statements are atomic.

## Supported SQL

`CREATE TABLE [IF NOT EXISTS]` (INTEGER/REAL/TEXT, PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT),
`DROP TABLE [IF EXISTS]`, `INSERT`, `UPDATE`, `DELETE`, `SELECT` (DISTINCT, INNER/LEFT JOIN,
WHERE, GROUP BY, HAVING, ORDER BY, LIMIT/OFFSET, `COUNT/SUM/AVG/MIN/MAX`, `UPPER LOWER LENGTH
ABS TYPEOF COALESCE`), `BEGIN/COMMIT/ROLLBACK`. Expressions use three-valued logic
(`AND OR NOT IS NULL IN BETWEEN LIKE ||` and arithmetic). Integer division truncates toward
zero; division by zero yields NULL; nothing short-circuits.

## Persistence format

UTF-8 text: `MINISQL 1`, then per table one JSON header line
(`table`, `columns`, `rows`) followed by one JSON array per row. Every successful
non-SELECT statement outside a transaction (and `COMMIT`) rewrites the file atomically
(temporary file + `os.replace`); on write failure the statement is undone and
`ExecutionError` is raised. Malformed files raise `ExecutionError("corrupt database file...")`.

## Layout and tests

`minisql/lexer.py`, `parser.py` (syntax), `expr.py` (name resolution and evaluation),
`database.py` (statements, transactions), `storage.py` (table model, file format).
Run tests: `python -m unittest discover -s tests`.

## Limits and design notes

- Statements are copy-on-write: every INSERT/UPDATE/DELETE costs O(table size)
  (about 0.5 s for 5,000 single-row inserts). Use multi-row `VALUES` for bulk loads.
- `execute()` ignores semicolons before the statement and allows one after it.
- Deeply nested expressions raise `ExecutionError` instead of crashing.
