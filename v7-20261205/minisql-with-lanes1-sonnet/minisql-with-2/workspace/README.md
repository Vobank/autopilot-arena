# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.
No install step: put the `minisql` package on `sys.path`.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.mini") for a file-backed database
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0);
    INSERT INTO users (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
rows = db.execute("SELECT name, score + 1 FROM users ORDER BY id DESC")
print(rows, db.columns)             # [('bob', 1.0), ('ann', 1.0)] ['name', 'score + 1']
```

## API

- `connect(path=None) -> Database`; `path` is a str or path-like. A missing file is only created by the
  first write; an empty file is an empty database.
- `Database.execute(sql)`: exactly one statement (optional trailing `;`); returns rows (SELECT) or `[]`.
- `Database.executescript(sql)`: parses all statements first (a syntax error runs nothing), then runs them in
  order and returns the last result. A failing statement stops the script; earlier ones stay applied.
- `Database.columns`: column names of the last successful SELECT (`[]` initially).
- `Database.in_transaction`, `Database.close()` (rolls back an open transaction).
- Passing a non-`str` raises `TypeError`.

## Errors

- `SQLError(ValueError)`: every lexical/syntax error; has `line`, `column` (1-based);
  `str(e) == "<line>:<column>: <message>"`. Lexical errors anywhere are reported before syntax errors.
- `ExecutionError(Exception)`: everything else (unknown table/column, constraint and type failures,
  type errors in expressions, transaction misuse, corrupt/unwritable database files).
  Messages such as `no such table: t`, `UNIQUE constraint failed: t.id`,
  `type mismatch for column c: expected INTEGER, got TEXT`, `expected N values, got M` are exact.
- Every statement is atomic: if it raises, the database is unchanged.

## SQL supported

- Types `INTEGER` (arbitrary precision), `REAL`, `TEXT`; NULL. Constraints `PRIMARY KEY`, `NOT NULL`,
  `UNIQUE`, `DEFAULT <literal>`. Names and keywords are case-insensitive; declared spelling is kept.
- `CREATE TABLE [IF NOT EXISTS]`, `DROP TABLE [IF EXISTS]`, `INSERT`, `UPDATE`, `DELETE`.
- `SELECT [DISTINCT] ... FROM t [alias] [INNER|LEFT [OUTER]] JOIN ... ON ... WHERE ... GROUP BY ... HAVING ...
  ORDER BY ... LIMIT n [OFFSET m]`; `COUNT SUM AVG MIN MAX`; `UPPER LOWER LENGTH ABS TYPEOF COALESCE`.
- Operators `= <> != < <= > >= || + - * / % AND OR NOT IS [NOT] NULL [NOT] IN [NOT] BETWEEN [NOT] LIKE`
  with three-valued logic and no short-circuiting. Integer `/` truncates toward zero; division by zero is NULL.
- `BEGIN`, `COMMIT`, `ROLLBACK` (schema changes roll back too).

## Persistence

Without a transaction each successful write statement rewrites the file (temp file + `os.replace`);
`COMMIT` writes it; statements inside a transaction do not. A write failure raises `ExecutionError`, removes
the temp file, leaves the old file intact and undoes the statement (a failed `COMMIT` keeps the transaction open).
Format: `MINISQL 1`, then per table one JSON header line (`table`, `columns`, `rows`) followed by one JSON array
per row. A bad header, bad JSON or wrong row count raises `ExecutionError("corrupt database file...")`.

## Limits

Reserved words (never usable as identifiers, no quoting): SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS
ORDER BY GROUP HAVING LIMIT OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT.
GROUP BY validation only recognises bare columns (`GROUP BY a+1` does not make `a+1` selectable). Very deeply
nested expressions (about 500 levels) fail with `ExecutionError`. Importing the package lifts Python's int/str digit
limit (`sys.set_int_max_str_digits(0)`) so integer literals are arbitrary precision. NaN/Infinity cannot be
persisted (the statement fails and is undone).

No indexes (UNIQUE checks and joins are linear scans), no subqueries, no comma joins, whole-file rewrites,
single connection per file, no concurrency control.

## Development

`python -m unittest discover -s tests`

Layout: `lexer.py` → `parser.py` (trees) → `expr.py` (name resolution, evaluation) → `database.py`
(statements, transactions) with `storage.py` (tables, file format).
