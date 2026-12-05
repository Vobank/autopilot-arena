# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.mini") for a persistent database
db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0)")
db.execute("INSERT INTO t (id, name) VALUES (1, 'ann'), (2, 'bob')")
rows = db.execute("SELECT name, score FROM t ORDER BY id DESC")   # [('bob', 0.0), ('ann', 0.0)]
print(db.columns)                   # ['name', 'score']
db.executescript("BEGIN; UPDATE t SET score = 1.5; COMMIT;")
```

## API

- `connect(path=None) -> Database` — `path` may be a `str` or path-like. An existing file is loaded
  (an empty file is an empty database); a missing file is created on the first write.
- `Database.execute(sql) -> list[tuple]` — exactly one statement (optional trailing `;`); rows for
  `SELECT`, `[]` otherwise.
- `Database.executescript(sql)` — parses all statements first (a syntax error runs nothing), then runs
  them in order; returns the last result. Statements that already succeeded stay applied.
- `Database.columns` — result column names of the last successful `SELECT` (`[]` initially).
- `Database.in_transaction`, `Database.close()` (rolls back an open transaction).
- Non-`str` SQL raises `TypeError`.

## Errors

- `SQLError(ValueError)` — every lexical or syntax error; has `line` and `column` (1-based);
  `str(e) == "<line>:<column>: <message>"`.
- `ExecutionError(Exception)` — everything else (unknown table/column, constraint violations,
  type errors, transaction misuse, corrupt or unwritable database file, ...). Statements are atomic:
  a failing statement leaves the database unchanged.

## Supported SQL

`CREATE TABLE [IF NOT EXISTS]` (INTEGER, REAL, TEXT; PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT),
`DROP TABLE [IF EXISTS]`, `INSERT`, `UPDATE`, `DELETE`, `SELECT` (DISTINCT, INNER/LEFT JOIN,
WHERE, GROUP BY, HAVING, ORDER BY, LIMIT/OFFSET, aliases, `*`/`q.*`), `BEGIN`/`COMMIT`/`ROLLBACK`.

Expressions: `OR AND NOT`, comparisons, `IS [NOT] NULL`, `[NOT] IN (...)`, `[NOT] BETWEEN`,
`[NOT] LIKE`, `||`, `+ - * / %` (integer division truncates toward zero; division by zero is NULL),
three-valued logic with NULL, functions `UPPER LOWER LENGTH ABS TYPEOF COALESCE` and aggregates
`COUNT SUM AVG MIN MAX`. Nothing short-circuits; comparing a number with text is an `ExecutionError`.

## Persistence

Without a transaction each successful non-`SELECT` statement rewrites the file atomically
(temporary file + `os.replace`); inside a transaction only `COMMIT` writes. A failed write raises
`ExecutionError` and undoes the statement (a failed `COMMIT` keeps the transaction open).
Format: line `MINISQL 1`, then per table a JSON header line
(`{"table", "columns": [{name,type,primary_key,not_null,unique,default}], "rows": N}`) followed by
N JSON-array row lines. A malformed file raises `ExecutionError("corrupt database file...")`.

## Layout and tests

`minisql/lexer.py` (tokens), `parser.py` (AST), `expr.py` (binding + evaluation), `storage.py`
(tables, file format), `database.py` (statements, transactions). Run tests:
`python -m unittest discover -s tests -t .`
