# minisql

A tiny in-memory SQL engine with optional single-file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.mini") / connect(pathlib.Path(...))
db.executescript("""
    CREATE TABLE emp (id INTEGER PRIMARY KEY, name TEXT NOT NULL, sal REAL DEFAULT 0);
    INSERT INTO emp (id, name, sal) VALUES (1, 'ann', 10), (2, 'bob', 20);
""")
print(db.execute("SELECT name, sal * 2 AS double FROM emp ORDER BY sal DESC"))
# [('bob', 40.0), ('ann', 20.0)]
print(db.columns)                   # ['name', 'double']
```

No install step is needed: put the `minisql` package on `sys.path`. Run the tests with
`python -m unittest discover -s tests`.

## API

- `connect(path=None) -> Database`; `Database.execute(sql)` runs exactly one statement (optionally
  followed by `;`) and returns a list of tuples (SELECT) or `[]`; `executescript(sql)` parses all
  statements first (a syntax error runs nothing), runs them in order and returns the last result.
- `db.columns`: column names of the last successful SELECT. `db.in_transaction`: bool.
  `db.close()` rolls back an open transaction (also available as a context manager).
- `SQLError(ValueError)`: lexical/syntax errors, with 1-based `line`, `column`;
  `str(e) == "<line>:<column>: <message>"`. `ExecutionError`: every other failure (unknown table or
  column, constraint violations, type errors, transaction misuse, corrupt file, I/O failure).
  A non-`str` argument raises `TypeError`.

## SQL supported

- `CREATE TABLE [IF NOT EXISTS]` (types `INTEGER`, `REAL`, `TEXT`; `PRIMARY KEY`, `NOT NULL`, `UNIQUE`,
  `DEFAULT literal`), `DROP TABLE [IF EXISTS]`, `INSERT ... VALUES`, `UPDATE`, `DELETE`.
- `SELECT [DISTINCT]` with `*`, `q.*`, aliases, `[INNER|LEFT [OUTER]] JOIN ... ON`, `WHERE`, `GROUP BY`,
  `HAVING`, `ORDER BY` (expression, alias or output position), `LIMIT [OFFSET]`.
- Expressions: `OR AND NOT`, comparisons, `IS [NOT] NULL`, `[NOT] IN`, `[NOT] BETWEEN`, `[NOT] LIKE`,
  `||`, `+ - * / %`; functions `UPPER LOWER LENGTH ABS TYPEOF COALESCE`; aggregates
  `COUNT SUM AVG MIN MAX`. Three-valued logic; nothing short-circuits.
- `BEGIN`, `COMMIT`, `ROLLBACK` (schema changes roll back too).

Semantics worth knowing: integer `/` truncates toward zero, division/modulo by zero yields NULL, TEXT
and numbers never compare, `INTEGER` columns reject `3.0`, `REAL` columns store floats, `UNIQUE`
ignores NULLs and treats `1` and `1.0` as equal. Every statement is atomic. `--` and `/* */`
comments are allowed. Limits: no subqueries, no `CASE`, no comma joins, no `ALTER`, no indexes.

## Persistence

With a path, every successful write statement (or `COMMIT`) rewrites the whole file through a
temporary file and `os.replace`. If writing fails the statement is undone and `ExecutionError`
is raised (a failed `COMMIT` keeps the transaction open). A missing file is created on first write.

Format (UTF-8): `MINISQL 1`, then per table a JSON header line
`{"table": ..., "columns": [{"name","type","primary_key","not_null","unique","default"}], "rows": N}`
followed by N JSON-array rows. A malformed file raises `ExecutionError("corrupt database file...")`.

Notes: one writer per file (no locking; each write replaces the whole file); integers are
arbitrary precision (no 64-bit overflow); deeply nested expressions are rejected with an error.
