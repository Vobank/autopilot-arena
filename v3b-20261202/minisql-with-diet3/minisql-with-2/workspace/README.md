# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.mini") to persist to a file
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0);
    INSERT INTO users (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
rows = db.execute("SELECT name, score + 1 FROM users ORDER BY id DESC")
print(rows)        # [('bob', 1.0), ('ann', 1.0)]
print(db.columns)  # ['name', 'score + 1']
```

## API

- `connect(path=None) -> Database`; `path` may be `str` or path-like. A missing file is created on the first write.
- `Database.execute(sql)`: exactly one statement (optional trailing `;`); returns a list of tuples for `SELECT`, else `[]`.
- `Database.executescript(sql)`: parses every statement first (a syntax error runs nothing), then runs them in order and returns the last result.
- `Database.columns`: output column names of the last successful `SELECT` (initially `[]`).
- `Database.in_transaction`, `Database.close()` (rolls back an open transaction).
- Non-`str` input raises `TypeError`.

## Errors

- `SQLError(ValueError)`: every lexical or syntax error; has `line`, `column` (1-based); `str(e) == "<line>:<column>: <message>"`.
- `ExecutionError(Exception)`: everything else (unknown tables/columns, type and constraint violations, bad
  operand types, transaction misuse, persistence failures, corrupt files). Messages such as
  `no such table: t`, `UNIQUE constraint failed: t.c` and `type mismatch for column c: expected INTEGER, got TEXT` are stable.
- Every statement is atomic: if it raises, the database is unchanged.

## SQL supported

`CREATE TABLE [IF NOT EXISTS]` (INTEGER/REAL/TEXT; PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT), `DROP TABLE [IF EXISTS]`,
`INSERT`, `UPDATE`, `DELETE`, `SELECT` (DISTINCT, INNER/LEFT JOIN, WHERE, GROUP BY, HAVING, ORDER BY, LIMIT/OFFSET,
aggregates COUNT/SUM/AVG/MIN/MAX), `BEGIN`/`COMMIT`/`ROLLBACK`. Expressions follow three-valued logic
(`NULL` propagates; nothing short-circuits); `/` on integers truncates toward zero and division by zero gives `NULL`.
Scalar functions: `UPPER LOWER LENGTH ABS TYPEOF COALESCE`. Comments: `-- ...` and `/* ... */`.

## Persistence

With a path, every successful statement outside a transaction (and every `COMMIT`) rewrites the file atomically
(temporary file in the same directory + `os.replace`). If the write fails the statement is undone and
`ExecutionError` is raised. Format: line `MINISQL 1`, then per table one JSON header line
`{"table", "columns", "rows"}` followed by one JSON array per row.

## Layout and tests

`minisql/lexer.py` (tokens), `parser.py` (syntax trees), `expr.py` (name binding and evaluation),
`engine.py` (`Database`, statements, transactions), `storage.py` (file format).

    python -m unittest discover -s tests
