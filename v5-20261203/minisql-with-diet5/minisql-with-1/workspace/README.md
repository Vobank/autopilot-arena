# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Install and run

No installation: put the repository root on `PYTHONPATH` (or work from it) and run the tests with

    python -m unittest discover -s tests

## Usage

```python
import minisql

db = minisql.connect()            # in memory; minisql.connect("data.db") persists to a file
db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0)")
db.executescript("INSERT INTO t (id, name) VALUES (1, 'ann'), (2, 'bob'); UPDATE t SET score = 1.5 WHERE id = 2")
rows = db.execute("SELECT name, score FROM t ORDER BY id")   # [('ann', 0.0), ('bob', 1.5)]
print(db.columns)                                           # ['name', 'score']
db.close()                                                  # rolls back an open transaction
```

* `execute(sql)` runs exactly one statement (an optional trailing `;` is fine) and returns the rows of a
  SELECT, otherwise `[]`. `executescript(sql)` parses every statement first (a syntax error means nothing runs),
  then runs them in order and returns the last result. A non-`str` argument raises `TypeError`.
* `db.columns` is set by each successful SELECT only; `db.in_transaction` reflects `BEGIN`/`COMMIT`/`ROLLBACK`.

## Errors

* `SQLError` (a `ValueError`) for every lexical or syntax error. It has `line` and `column` (1-based) and
  `str(e) == "<line>:<column>: <message>"`. All lexical errors are reported before syntax errors; a syntax error
  points at the first token that cannot continue the statement, or just after the end of the text.
* `ExecutionError` (not a `ValueError`) for everything else, e.g. `no such table: t`,
  `UNIQUE constraint failed: t.id`, `type mismatch for column x: expected INTEGER, got TEXT`,
  `NOT NULL constraint failed: t.name`, `expected 2 values, got 3`, `ambiguous column name: id`,
  `misuse of aggregate function COUNT`, `corrupt database file...`.
* Every statement is atomic: if it raises, the database is as it was before it.

## Supported SQL

`CREATE TABLE [IF NOT EXISTS]` (INTEGER/REAL/TEXT; PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT), `DROP TABLE [IF EXISTS]`,
`INSERT ... VALUES`, `UPDATE`, `DELETE`, `SELECT` (DISTINCT, INNER/LEFT JOIN, WHERE, GROUP BY, HAVING, ORDER BY,
LIMIT/OFFSET, aliases, `*`/`q.*`), `BEGIN`/`COMMIT`/`ROLLBACK`.
Expressions use three-valued logic with `NULL`; operators `= <> != < <= > >= || + - * / % AND OR NOT IS NULL IN BETWEEN LIKE`;
functions `UPPER LOWER LENGTH ABS TYPEOF COALESCE` and aggregates `COUNT SUM AVG MIN MAX`.
Integer `/` truncates toward zero; division or modulo by zero yields NULL; nothing short-circuits.
Names are case-insensitive; the spelling used in `CREATE TABLE` is the declared name used in messages and `db.columns`.

## Persistence

With a path, every successful non-SELECT statement outside a transaction rewrites the file (temporary file in the
same directory, then `os.replace`); `COMMIT` writes it; statements inside a transaction do not. A missing file is
created on the first write. If writing fails with `OSError`, the temporary file is removed, the old file is untouched,
`ExecutionError` is raised and the statement is undone (a failed `COMMIT` leaves the transaction open).
File format: `MINISQL 1`, then per table one JSON header line (`table`, `columns`, `rows`) followed by one JSON array per row.

## Layout

`lexer.py` (tokens), `parser.py` (statement trees), `evaluator.py` (name resolution and expression evaluation),
`select.py` (SELECT pipeline), `schema.py` (tables, type/constraint checks), `storage.py` (file format),
`database.py` (statements, transactions, `Database`).

## Limits

Reserved words cannot be identifiers and there is no identifier quoting. GROUP BY takes bare columns or expressions, but
select-list columns outside aggregates must be bare GROUP BY columns. Several connections to one file do not coordinate
(last writer wins). No subqueries, set operations, comma joins, `CASE`, or `ALTER TABLE`. The whole database is rewritten on every write.
