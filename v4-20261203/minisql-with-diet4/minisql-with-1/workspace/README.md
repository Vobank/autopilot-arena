# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Usage

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # in memory; connect("my.db") persists to a file
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0);
    INSERT INTO users (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
rows = db.execute("SELECT name, score + 1 AS s FROM users ORDER BY id DESC")
print(rows, db.columns)             # [('bob', 1.0), ('ann', 1.0)] ['name', 's']
```

* `execute(sql)` runs exactly one statement (optional trailing `;`) and returns its rows
  (`SELECT`) or `[]`. `executescript(sql)` parses everything first, then runs the statements
  in order and returns the last result. A non-`str` argument raises `TypeError`.
* `db.columns` holds the column names of the last successful `SELECT`.
* `db.in_transaction`, `db.close()` (rolls back an open transaction).

## Errors

* `SQLError` (a `ValueError`): lexical/syntax errors, with 1-based `line`/`column`;
  `str(e) == "<line>:<column>: <message>"`.
* `ExecutionError`: everything else (unknown tables/columns, type and constraint violations,
  corrupt files, failed writes, ...). Statements are atomic: a failing statement changes nothing.

## Supported SQL

`CREATE TABLE [IF NOT EXISTS]`, `DROP TABLE [IF EXISTS]`, `INSERT`, `UPDATE`, `DELETE`, `SELECT`
(`DISTINCT`, inner/left joins, `WHERE`, `GROUP BY`, `HAVING`, `ORDER BY`, `LIMIT/OFFSET`,
aggregates `COUNT SUM AVG MIN MAX`, functions `UPPER LOWER LENGTH ABS TYPEOF COALESCE`),
`BEGIN/COMMIT/ROLLBACK`. Types: `INTEGER`, `REAL`, `TEXT`; constraints `PRIMARY KEY`, `NOT NULL`,
`UNIQUE`, `DEFAULT`. Expressions use three-valued logic; nothing short-circuits; division by zero
is `NULL`; integer `/` truncates toward zero.

## Persistence

With a path, each successful statement outside a transaction (and each `COMMIT`) rewrites the
file atomically (temp file + `os.replace`). If the write fails the statement is undone and
`ExecutionError` is raised. Format: line `MINISQL 1`, then per table a JSON header line
(`table`, `columns`, `rows`) followed by one JSON array per row.

Reserved words (e.g. `key`, `value`-like names such as `text`, `begin`, `key`) cannot be identifiers; `LIKE` is
case-sensitive; `UPPER`/`LOWER` are ASCII-only; integers are unbounded. Infinite or NaN reals cannot be
persisted (the statement fails with `ExecutionError` and is undone).

Limits: one connection per file (no locking; concurrent writers overwrite each other), every
statement rewrites the whole file, and joins are nested loops, so it suits small data sets.

## Layout and tests

`minisql/`: `lexer.py`, `parser.py` (AST), `expr.py` (expression semantics), `storage.py`
(tables, file format), `database.py` (execution, transactions). Run tests:
`python -m unittest discover -s tests -t .`
