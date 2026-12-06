# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Install / run

No install: copy the `minisql/` package or run from this directory. Tests: `python -m unittest discover -s tests`.

```python
import minisql

db = minisql.connect()            # or minisql.connect("data.mini") to persist
db.executescript("""
    CREATE TABLE emp (id INTEGER PRIMARY KEY, name TEXT NOT NULL, sal REAL DEFAULT 0);
    INSERT INTO emp (id, name, sal) VALUES (1, 'ann', 10), (2, 'bob', 20);
""")
rows = db.execute("SELECT name, sal * 2 AS double FROM emp ORDER BY sal DESC")
print(rows)        # [('bob', 40.0), ('ann', 20.0)]
print(db.columns)  # ['name', 'double']
```

## API

- `connect(path=None) -> Database` — `path` may be a `str` or path-like.
- `Database.execute(sql)` — exactly one statement (optional trailing `;`); returns a list of tuples (SELECT) or `[]`.
- `Database.executescript(sql)` — parses every statement first (syntax error: nothing runs), then runs them in order;
  returns the last result. A failing statement stops the script, earlier ones stay applied.
- `Database.columns` — column names of the last successful SELECT (`[]` initially).
- `Database.in_transaction`, `Database.close()` (rolls back an open transaction).
- Non-`str` SQL raises `TypeError`.

## Errors

- `SQLError(ValueError)` — lexical/syntax errors; has `line`, `column` (1-based); `str(e) == "line:column: message"`.
- `ExecutionError(Exception)` — everything else (unknown tables/columns/functions, type mismatches, constraint
  violations, bad transactions, I/O and corrupt-file errors). Every statement is atomic: on error nothing changed.

## SQL supported

`CREATE TABLE [IF NOT EXISTS]` (INTEGER, REAL, TEXT; PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT), `DROP TABLE [IF EXISTS]`,
`INSERT`, `UPDATE`, `DELETE`, `SELECT` (DISTINCT, INNER/LEFT JOIN, WHERE, GROUP BY, HAVING, ORDER BY, LIMIT/OFFSET,
`*` and `q.*`, aliases), `BEGIN` / `COMMIT` / `ROLLBACK`.

Expressions: `OR AND NOT`, comparisons, `IS [NOT] NULL`, `[NOT] IN (...)`, `[NOT] BETWEEN`, `[NOT] LIKE`, `||`,
`+ - * / %`, unary signs, `UPPER LOWER LENGTH ABS TYPEOF COALESCE`, aggregates `COUNT SUM AVG MIN MAX`.
Three-valued logic with NULL; booleans are `1`/`0`/NULL; nothing short-circuits; integer `/` truncates toward zero;
division by zero yields NULL; no implicit text/number conversion (mixing them is an `ExecutionError`).

Limits: no subqueries, no `CASE`, no indexes (UNIQUE checks scan the table), no comma joins, no locking (two connections on one file overwrite each other), no integer range limit, ROLLBACK does not rewrite the file.

## Persistence

With a path, every successful non-SELECT statement outside a transaction (and `COMMIT`) rewrites the whole file:
serialized to a temporary file in the same directory, then `os.replace`d. A failed write raises `ExecutionError`,
leaves the old file untouched and undoes the statement (a failed `COMMIT` keeps the transaction open).

Format (UTF-8): `MINISQL 1`, then per table a JSON header line `{"table", "columns", "rows"}` (columns carry
`name, type, primary_key, not_null, unique, default`) followed by one JSON array per row. A malformed file raises
`ExecutionError("corrupt database file...")`.

## Layout

`minisql/lexer.py` tokens · `parser.py` AST · `expr.py` name resolution and evaluation · `engine.py` statements ·
`storage.py` file format · `tests/` unit tests.
