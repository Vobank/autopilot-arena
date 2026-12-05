# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Use

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                  # in memory; connect("data.mini") persists to a file
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0);
    INSERT INTO users (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
rows = db.execute("SELECT name, score FROM users ORDER BY id DESC")
print(rows)        # [('bob', 0.0), ('ann', 0.0)]
print(db.columns)  # ['name', 'score']
```

* `connect(path=None) -> Database` (`path` may be `str` or path-like).
* `Database.execute(sql)`: exactly one statement (optional trailing `;`); returns rows for
  SELECT, otherwise `[]`. `Database.executescript(sql)`: parses everything first, then runs
  all statements, returning the last result. A non-`str` argument raises `TypeError`.
* `Database.columns`: result column names of the last successful SELECT.
* `Database.in_transaction`, `Database.close()` (rolls back an open transaction).

## Errors

* `SQLError(ValueError)`: every lexical or syntax error. `e.line`, `e.column` (1-based) and
  `str(e) == "<line>:<column>: <message>"`.
* `ExecutionError(Exception)`: every other failure (unknown table/column, constraint and type
  violations, bad operand types, transaction misuse, corrupt or unwritable database file).
  Every statement is atomic: if it raises, nothing changed.

## Supported SQL

`CREATE TABLE [IF NOT EXISTS]` (INTEGER / REAL / TEXT; PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT),
`DROP TABLE [IF EXISTS]`, `INSERT`, `UPDATE`, `DELETE`, `SELECT` (DISTINCT, joins `[INNER] JOIN`
and `LEFT [OUTER] JOIN`, WHERE, GROUP BY, HAVING, ORDER BY, LIMIT/OFFSET, aliases, `*`/`q.*`),
`BEGIN` / `COMMIT` / `ROLLBACK`. Expressions use three-valued logic (NULL propagates; nothing
short-circuits), `IN`, `BETWEEN`, `LIKE`, `||`, integer-truncating `/`, and the functions
UPPER, LOWER, LENGTH, ABS, TYPEOF, COALESCE and COUNT/SUM/AVG/MIN/MAX. Division by zero is NULL.
Comparing numbers with text, or arithmetic on text, is an `ExecutionError`.

Limits: reserved words (e.g. `key`, `text`, `offset`) cannot be identifiers and there is no
identifier quoting; `||` binds looser than `+`; LIKE is case-sensitive; INTEGER is unbounded;
NaN results (such as `inf - inf`) become NULL; infinite REAL values live in memory but cannot be saved to a file; joins are plain nested loops.

## Persistence

With a path, every successful non-SELECT statement outside a transaction (and every `COMMIT`)
rewrites the file atomically (temporary file + `os.replace`). If the write fails the statement is
undone and `ExecutionError` is raised. File format: `MINISQL 1`, then per table a JSON header
line followed by one JSON array line per row. The whole file is rewritten per statement and
there is no locking, so use one `Database` per file at a time. A missing file is created on first write.

## Layout and tests

`minisql/lexer.py` (tokens), `parser.py` (AST), `expr.py` (expression compiler, value semantics,
tables), `engine.py` (statements, transactions), `storage.py` (file format).
Tables are immutable values; a statement builds a new table map and swaps it in on success, so
atomicity and rollback are just reference swaps.

Run the tests: `python -m unittest discover -s tests -t .`
