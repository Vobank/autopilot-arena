# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.mini") to persist
db.executescript("""
    CREATE TABLE emp (id INTEGER PRIMARY KEY, name TEXT NOT NULL, sal REAL DEFAULT 0);
    INSERT INTO emp (id, name, sal) VALUES (1, 'ann', 10), (2, 'bob', 20.5);
""")
rows = db.execute("SELECT name, sal * 2 AS double FROM emp ORDER BY sal DESC")
print(rows)        # [('bob', 41.0), ('ann', 20.0)]
print(db.columns)  # ['name', 'double']
```

No install step: put the `minisql` package on `sys.path`. Run the tests with
`python -m unittest discover -s tests`.

## API

* `connect(path=None) -> Database` — `path` (str or path-like) is loaded if the file exists;
  a missing file is only created by the first write.
* `Database.execute(sql) -> list[tuple]` — exactly one statement (optional trailing `;`);
  SELECT rows, `[]` otherwise.
* `Database.executescript(sql)` — parses everything first (a syntax error runs nothing), then runs
  the statements in order; returns the last result. Statements that succeeded before a failure stay applied.
* `Database.columns` — output column names of the last successful SELECT.
* `Database.in_transaction`, `Database.close()` (rolls back an open transaction).
* A non-`str` argument raises `TypeError`.

## Errors

* `SQLError(ValueError)` — lexical/syntax errors; `.line`, `.column` (1-based);
  `str(e) == "<line>:<column>: <message>"`. The whole text is tokenized first, so a lexical error
  is reported before any syntax error. At end of input the position is just after the last character.
* `ExecutionError(Exception)` — everything else: unknown tables/columns/functions, type mismatches,
  constraint violations (`UNIQUE constraint failed: t.c`, `NOT NULL constraint failed: t.c`,
  `type mismatch for column c: expected INTEGER, got TEXT`), transaction misuse, I/O failure and
  corrupt files (`corrupt database file: ...`).

Every statement is atomic: if it raises, the database is as before it.

## SQL supported

* `CREATE TABLE [IF NOT EXISTS]` (INTEGER, REAL, TEXT; `PRIMARY KEY`, `NOT NULL`, `UNIQUE`, `DEFAULT literal`),
  `DROP TABLE [IF EXISTS]`.
* `INSERT INTO t [(cols)] VALUES (...), (...)`, `UPDATE ... SET ... [WHERE]` (right sides see the old row;
  UNIQUE is checked at the end), `DELETE FROM t [WHERE]`.
* `SELECT [DISTINCT] ... [FROM t [alias] [INNER|LEFT [OUTER]] JOIN ... ON ...] [WHERE] [GROUP BY] [HAVING]
  [ORDER BY] [LIMIT n [OFFSET m]]`; `*`, `q.*`, aliases, aggregates `COUNT SUM AVG MIN MAX`.
* Expressions: `OR AND NOT`, comparisons, `IS [NOT] NULL`, `[NOT] IN`, `[NOT] BETWEEN`, `[NOT] LIKE`, `||`,
  `+ - * / %` (integer `/` truncates, division by zero is NULL), three-valued logic (nothing short-circuits).
  Functions: `UPPER LOWER LENGTH ABS TYPEOF COALESCE`.
* `BEGIN | COMMIT | ROLLBACK [TRANSACTION]`. ROLLBACK also undoes CREATE/DROP.

Names are case-insensitive; the spelling used in `CREATE` is the declared name used in messages and `columns`.
Number vs text comparison, arithmetic on text and text conditions are `ExecutionError`s.

## Persistence

Without a transaction each successful non-SELECT statement rewrites the whole file; `COMMIT` writes it;
statements inside a transaction do not. The file is written to a temporary file in the same directory and
moved over the old one with `os.replace`; on `OSError` the temp file is removed, the old file is untouched,
`ExecutionError` is raised and the statement is undone (a failed `COMMIT` leaves the transaction open).

Format (UTF-8): `MINISQL 1`, then per table one JSON line
`{"table": name, "columns": [{"name","type","primary_key","not_null","unique","default"}...], "rows": N}`
followed by N JSON arrays (one per row).

## Limits

Integers are unbounded; float overflow yields inf. Single connection, no indexes (UNIQUE checks use hash sets per statement), whole-file rewrites,
joins are nested loops, INSERT copies the row list per statement; no comma joins, subqueries, or `ALTER TABLE`.

## Layout

`minisql/lexer.py` tokens · `parser.py` AST · `evaluator.py` expression compiler · `executor.py` statements ·
`storage.py` tables and file format · `database.py` public class.
