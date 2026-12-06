# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Install / run

No install needed: put the `minisql` directory on `PYTHONPATH` (or run from this directory).

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # in-memory; connect("data.mini") persists to a file
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER DEFAULT 0);
    INSERT INTO users (id, name, age) VALUES (1, 'ann', 30), (2, 'bob', 25);
""")
rows = db.execute("SELECT name, age + 1 AS next FROM users ORDER BY age")
print(rows, db.columns)             # [('bob', 26), ('ann', 31)] ['name', 'next']
```

Run the tests: `python -m unittest discover -s tests`.

## API

* `connect(path=None) -> Database` – `path` may be `str` or path-like. A missing file is created at the first write.
* `Database.execute(sql) -> list[tuple]` – exactly one statement (optional trailing `;`); rows for `SELECT`, else `[]`.
* `Database.executescript(sql)` – parses *all* statements first (a syntax error runs nothing), then runs them in
  order and returns the last result. A failing statement stops the script; earlier ones stay applied.
* `Database.columns` – output column names of the last successful `SELECT` (`[]` initially).
* `Database.in_transaction`, `Database.close()` (rolls back an open transaction).
* Non-`str` SQL raises `TypeError`.

## Errors

* `SQLError(ValueError)` – every lexical or syntax error; has `line`, `column` (1-based);
  `str(e) == "<line>:<column>: <message>"`. Lexical errors anywhere are reported before syntax errors; an error at
  the end of input points just after the last character.
* `ExecutionError(Exception)` – everything else (unknown table/column, constraint violations, type errors, ...).
  Every statement is atomic: on failure the database is unchanged.

## SQL supported

* `CREATE TABLE [IF NOT EXISTS] t (col INTEGER|REAL|TEXT [PRIMARY KEY] [NOT NULL] [UNIQUE] [DEFAULT lit], ...)`,
  `DROP TABLE [IF EXISTS] t`.
* `INSERT INTO t [(cols)] VALUES (...), (...)`, `UPDATE t SET c = e, ... [WHERE e]`, `DELETE FROM t [WHERE e]`
  (UPDATE right sides see the old row; UNIQUE is checked at the end of the statement).
* `SELECT [DISTINCT] items [FROM t [AS a] [INNER|LEFT [OUTER]] JOIN t2 [AS b] ON e ...] [WHERE] [GROUP BY]
  [HAVING] [ORDER BY e [ASC|DESC], ...] [LIMIT n [OFFSET m]]`; items are `*`, `q.*` or `expr [[AS] alias]`.
* Expressions: `OR AND NOT`, `= <> != < <= > >=`, `IS [NOT] NULL`, `[NOT] IN (...)`, `[NOT] BETWEEN`, `[NOT] LIKE`,
  `||`, `+ - * / %`, unary `- +`; three-valued logic with NULL, no short-circuit evaluation. Integer `/` truncates
  toward zero; division by zero gives NULL. Mixing numbers and text in comparisons/arithmetic is an `ExecutionError`.
* Functions: `UPPER LOWER LENGTH ABS TYPEOF COALESCE`; aggregates `COUNT(*) COUNT SUM AVG MIN MAX`.
* `BEGIN | COMMIT | ROLLBACK [TRANSACTION]`. ROLLBACK also undoes `CREATE`/`DROP`. A failing statement inside a
  transaction undoes only itself.
* `SELECT` result column names: the alias, else the declared column name, else the exact source text of the expression.
* Names are case-insensitive; the spelling in `CREATE` is the declared one used in messages and column names.

Error messages named in the specification (`no such table: t`, `UNIQUE constraint failed: t.c`, ...) are exact.

## Persistence

With a path, every successful non-`SELECT` statement outside a transaction rewrites the whole file (and `COMMIT`
does); statements inside a transaction do not write. The file is written to a temporary file in the same directory
and moved with `os.replace`; on `OSError` the temp file is removed, the old file is untouched, `ExecutionError` is
raised and the statement is undone (a failed `COMMIT` leaves the transaction open).

Format (UTF-8, `\n` line ends): `MINISQL 1`, then per table one JSON line
`{"table": ..., "columns": [{"name","type","primary_key","not_null","unique","default"}], "rows": N}` followed by
`N` JSON array rows. A bad header, bad JSON or wrong row count raises `ExecutionError("corrupt database file...")`.

## Limits

No indexes (scans are linear), no subqueries, `GROUP BY` takes expressions but only bare columns count as grouping
columns (no positions), integers are unbounded, NaN results cannot be stored, no `ALTER TABLE`, no multi-process locking; the whole database is
rewritten on every change.

## Layout

`lexer.py` tokens · `parser.py` AST · `expr.py` expression compiler/semantics · `query.py` SELECT ·
`db.py` Database, DDL/DML, transactions · `catalog.py` tables and storage rules · `storage.py` file format.
