# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Install / run

No installation: copy the `minisql` package (or run from this directory).
Tests: `python -m unittest discover -s tests`

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.mini") / connect(pathlib.Path(...))
db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0)")
db.execute("INSERT INTO t (id, name) VALUES (1, 'ann'), (2, 'bob')")
rows = db.execute("SELECT name, score + 1 AS s FROM t ORDER BY id DESC")
print(rows, db.columns)             # [('bob', 1.0), ('ann', 1.0)] ['name', 's']
db.executescript("BEGIN; DELETE FROM t; ROLLBACK;")
db.close()                          # rolls back an open transaction
```

## API

* `connect(path=None) -> Database`; `Database.execute(sql)` runs exactly one statement
  (optional trailing `;`) and returns the rows (`list[tuple]`, `[]` for non-SELECT);
  `executescript(sql)` parses everything first (a syntax error runs nothing), then runs the
  statements in order and returns the last result. Non-`str` input raises `TypeError`.
* `db.columns`: output column names of the last successful SELECT. `db.in_transaction`: bool.
* `SQLError(ValueError)`: lexical/syntax errors, with `line`, `column` (1-based);
  `str(e) == "<line>:<column>: <message>"`.
  `ExecutionError(Exception)`: everything else (unknown table/column, type mismatch,
  constraint failure, bad transaction state, corrupt or unwritable file, ...).

## Supported SQL

`CREATE TABLE [IF NOT EXISTS]` (INTEGER/REAL/TEXT; PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT),
`DROP TABLE [IF EXISTS]`, `INSERT`, `UPDATE`, `DELETE`, `SELECT` (DISTINCT, INNER/LEFT JOIN,
WHERE, GROUP BY, HAVING, ORDER BY, LIMIT/OFFSET, aliases, `*`/`q.*`), `BEGIN/COMMIT/ROLLBACK`.

Expressions: `OR AND NOT`, comparisons, `IS [NOT] NULL`, `[NOT] IN/BETWEEN/LIKE`, `||`,
`+ - * / %`, with SQL three-valued logic (nothing short-circuits). Integer `/` truncates toward
zero; division by zero gives NULL. Functions: `UPPER LOWER LENGTH ABS TYPEOF COALESCE`;
aggregates `COUNT SUM AVG MIN MAX`. Names and keywords are case-insensitive; comments are
`-- ...` and `/* ... */`.

Semantics worth knowing: every statement is atomic; a failing statement inside a transaction
undoes only itself; UPDATE checks UNIQUE once at the end (`SET id = id + 1` works); number vs
text comparison and arithmetic on text are `ExecutionError`s; INTEGER columns reject `3.0`,
REAL columns store floats; NULL sorts first.

## Persistence

With a path, the whole database is rewritten (temp file in the same directory, then
`os.replace`) after each successful non-SELECT statement outside a transaction, and on
`COMMIT`. If writing fails, the statement is undone and `ExecutionError` is raised (a failed
`COMMIT` leaves the transaction open). File format: line `MINISQL 1`, then per table one JSON
header line (`table`, `columns`, `rows`) followed by one JSON array per row. A missing file is
created on the first write; an empty file is an empty database; a malformed file raises
`ExecutionError("corrupt database file...")`.

## Limits

No indexes (every query is a scan, nested-loop joins), no subqueries, ALTER, views, or
multi-threading; the whole database is held in memory and rewritten on every change.

## Layout

`minisql/lexer.py` tokens, `parser.py` AST, `expr.py` name binding + evaluation,
`engine.py` statements/transactions, `storage.py` file format, `model.py` schema rules.
