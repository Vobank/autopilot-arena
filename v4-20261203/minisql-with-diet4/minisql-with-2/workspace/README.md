# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Usage

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                 # in memory; connect("data.db") persists to a file
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0);
    INSERT INTO users (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
rows = db.execute("SELECT name, score FROM users ORDER BY id DESC")  # [('bob', 0.0), ('ann', 0.0)]
print(db.columns)              # ['name', 'score']
```

* `connect(path=None)` returns a `Database`. A missing file is created on the first write; an empty
  file is an empty database; a malformed file raises `ExecutionError("corrupt database file...")`.
* `db.execute(sql)` runs exactly one statement (optional trailing `;`) and returns rows (SELECT) or `[]`.
* `db.executescript(sql)` parses everything first (a syntax error runs nothing), then runs the statements
  in order and returns the last result. A failing statement stops the script; earlier ones stay applied.
* `db.columns` holds the column names of the last successful SELECT; `db.in_transaction` is a bool;
  `db.close()` rolls back an open transaction.
* Non-`str` SQL raises `TypeError`.

## Errors

* `SQLError` (a `ValueError`) for lexical/syntax errors: `.line`, `.column` (1-based),
  `str(e) == "<line>:<column>: <message>"`. Lexical errors anywhere win over syntax errors.
* `ExecutionError` for everything else (unknown tables/columns, type mismatches, constraint
  violations, bad transactions, I/O failures). Every statement is atomic: on error the database is unchanged.

## Supported SQL

`CREATE TABLE [IF NOT EXISTS]` (INTEGER/REAL/TEXT; PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT),
`DROP TABLE [IF EXISTS]`, `INSERT ... VALUES`, `UPDATE`, `DELETE`, `SELECT` with
`DISTINCT`, inner/left joins, `WHERE`, `GROUP BY`, `HAVING`, `ORDER BY`, `LIMIT/OFFSET`,
`BEGIN/COMMIT/ROLLBACK`. Expressions: arithmetic, `||`, comparisons, `AND/OR/NOT` with three-valued
logic (no short-circuit), `IS [NOT] NULL`, `[NOT] IN (list)`, `[NOT] BETWEEN`, `[NOT] LIKE`;
functions `UPPER LOWER LENGTH ABS TYPEOF COALESCE` and aggregates `COUNT SUM AVG MIN MAX`.
There are no subqueries and no `CASE`.

Integer `/` truncates toward zero, `%` takes the sign of the left operand, division by zero gives NULL.
Values are `int`, `float`, `str` or `None`.

## Persistence

With a path, every successful non-SELECT statement outside a transaction rewrites the file; `COMMIT`
writes it; statements inside a transaction do not. Writes go to a temporary file in the same directory
followed by `os.replace`; on `OSError` the temp file is removed, `ExecutionError` is raised and the
statement is undone (a failed `COMMIT` keeps the transaction open).
Format: `MINISQL 1`, then per table a JSON header line (`table`, `columns`, `rows`) followed by one JSON array per row.

## Layout and tests

`minisql/`: `lexer.py`, `parser.py` (AST), `expr.py` (name resolution + evaluation), `schema.py`,
`engine.py` (`Database`), `storage.py` (file format). Run the tests with
`python -m unittest discover -s tests`.

## Limits

* One connection per file: there is no locking, so two connections writing the same file overwrite each other.
* Every statement outside a transaction rewrites the whole file, so single-row inserts into large file-backed
  tables are slow; wrap bulk loads in `BEGIN ... COMMIT`.
* Integer literals longer than 4300 digits and expressions nested more than a few hundred levels are rejected.
