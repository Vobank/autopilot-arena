# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Install and test

No installation: put the repository on `PYTHONPATH` (or run from its root).

```
python -m unittest discover -s tests
```

## Example

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                       # connect("data.mini") persists to a file
db.executescript("""
    CREATE TABLE emp (id INTEGER PRIMARY KEY, name TEXT NOT NULL, sal REAL DEFAULT 0);
    INSERT INTO emp (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
db.execute("SELECT name, sal * 2 AS double FROM emp ORDER BY id DESC")
# [('bob', 0.0), ('ann', 0.0)]
db.columns   # ['name', 'double']

try:
    db.execute("SELECT FROM")
except SQLError as e:
    print(e.line, e.column, e)       # 1 8 1:8: unexpected 'FROM', expected expression
try:
    db.execute("INSERT INTO emp VALUES (1, 'x', 1)")
except ExecutionError as e:
    print(e)                         # UNIQUE constraint failed: emp.id
```

## API

- `connect(path=None) -> Database` – `path` is a `str` or path-like; a missing file is created on the first write.
- `Database.execute(sql) -> list[tuple]` – exactly one statement (optional trailing `;`); rows for `SELECT`, else `[]`.
- `Database.executescript(sql) -> list[tuple]` – all statements are parsed first (a syntax error runs nothing),
  then run in order; returns the last result. A failing statement stops the script; earlier ones stay applied.
- `Database.columns` – column names of the last successful `SELECT` (alias, declared column name, or the exact source text).
- `Database.in_transaction`, `Database.close()` (rolls back an open transaction).
- Non-`str` SQL raises `TypeError`.

## Errors

- `SQLError(ValueError)` – every lexical or syntax error; `line`/`column` are 1-based and
  `str(e) == "<line>:<column>: <message>"`. Lexical errors are reported before syntax errors.
- `ExecutionError(Exception)` – everything else (unknown table/column, constraint and type errors,
  type errors in expressions, transaction misuse, I/O failures, corrupt files). Every statement is atomic.

## Supported SQL

- `CREATE TABLE [IF NOT EXISTS]` (INTEGER, REAL, TEXT; `PRIMARY KEY`, `NOT NULL`, `UNIQUE`, `DEFAULT literal`), `DROP TABLE [IF EXISTS]`.
- `INSERT INTO t [(cols)] VALUES (...), (...)`, `UPDATE ... SET ... [WHERE]` (right sides see the old row;
  UNIQUE is checked at the end of the statement), `DELETE FROM t [WHERE]`.
- `SELECT [DISTINCT] ... [FROM t [alias] [INNER|LEFT [OUTER]] JOIN ... ON ...] [WHERE] [GROUP BY] [HAVING]
  [ORDER BY ... [ASC|DESC]] [LIMIT n [OFFSET m]]`; `*`, `q.*`; aggregates `COUNT SUM AVG MIN MAX`;
  scalar functions `UPPER LOWER LENGTH ABS TYPEOF COALESCE`.
- Expressions: `OR AND NOT`, comparisons, `IS [NOT] NULL`, `[NOT] IN`, `[NOT] BETWEEN`, `[NOT] LIKE`, `||`, `+ - * / %`.
  Three-valued logic, no short-circuiting, integer division truncates toward zero, division by zero is NULL,
  comparing a number with text is an error.
- `BEGIN`, `COMMIT`, `ROLLBACK` (schema changes are rolled back too; a failing statement undoes only itself).

## Limits

No indexes (every statement scans), no subqueries, no `ALTER TABLE`, no concurrent access; the whole database is
rewritten after each statement outside a transaction.

## File format

UTF-8 text: `MINISQL 1`, then per table (creation order) one JSON line
`{"table", "columns": [{name, type, primary_key, not_null, unique, default}], "rows": N}` followed by N JSON array
lines. Writes go to a temporary file in the same directory, then `os.replace`. If a write fails the statement is
undone, the old file is untouched and `ExecutionError` is raised (a failed `COMMIT` keeps the transaction open).
A bad header, bad JSON or a wrong row count raises `ExecutionError("corrupt database file...")` from `connect`.

## Layout

`minisql/lexer.py` tokens, `parser.py` AST, `expr.py` expression compiler and value semantics,
`engine.py` statements/transactions, `storage.py` table model and file format.
