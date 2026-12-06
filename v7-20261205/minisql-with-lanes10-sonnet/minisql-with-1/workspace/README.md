# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
import minisql

db = minisql.connect()                    # or minisql.connect("data.db")
db.executescript("""
    CREATE TABLE emp (id INTEGER PRIMARY KEY, name TEXT NOT NULL, sal REAL DEFAULT 0);
    INSERT INTO emp (id, name, sal) VALUES (1, 'ann', 100), (2, 'bob', 200);
""")
rows = db.execute("SELECT name, sal * 2 AS double FROM emp WHERE sal > 100 ORDER BY id")
print(rows, db.columns)                   # [('bob', 400.0)] ['name', 'double']
```

Install: nothing to install; put the `minisql` package on `sys.path`. Run the tests with
`python -m unittest discover -s tests`.

## API

* `connect(path=None) -> Database` – `path` (str or path-like) is loaded if the file exists
  (an empty file is an empty database; a missing file is created on the first write).
* `Database.execute(sql) -> list[tuple]` – exactly one statement (optional trailing `;`);
  rows for SELECT, `[]` otherwise. `executescript(sql)` parses *all* statements first, then runs
  them in order and returns the last result. A non-`str` argument raises `TypeError`.
* `Database.columns` – column names of the last successful SELECT; `Database.in_transaction`;
  `Database.close()` rolls back an open transaction.
* `SQLError` (a `ValueError`; `.line`, `.column`, `str(e) == "line:column: message"`) for every
  lexical or syntax error; `ExecutionError` for everything else (unknown table/column, type and
  constraint violations, wrong operand types, corrupt files, write failures, ...).

## SQL supported

* Lexical: `--` and `/* */` comments, case-insensitive keywords/identifiers, `'it''s'` strings,
  integers (arbitrary precision) and reals (`1.`, `.5`, `1e3`). `!=` equals `<>`.
* DDL: `CREATE TABLE [IF NOT EXISTS] t (col INTEGER|REAL|TEXT [PRIMARY KEY] [NOT NULL] [UNIQUE]
  [DEFAULT literal], ...)`, `DROP TABLE [IF EXISTS] t`. Names are case-insensitive; the spelling
  used in CREATE is the declared name used in results and messages.
* DML: `INSERT INTO t [(cols)] VALUES (...), (...)`, `UPDATE t SET c = e, ... [WHERE e]`
  (right sides see the old row; UNIQUE is checked at the end), `DELETE FROM t [WHERE e]`.
  Every statement is atomic.
* SELECT: `[DISTINCT] items [FROM t [alias] [INNER|LEFT [OUTER] JOIN t2 [alias] ON e]...]
  [WHERE] [GROUP BY] [HAVING] [ORDER BY e [ASC|DESC]] [LIMIT n [OFFSET m]]`; `*`, `q.*`,
  aliases; ORDER BY accepts output positions, aliases and expressions. NULL sorts first.
* Expressions: `OR AND NOT`, comparisons, `IS [NOT] NULL`, `[NOT] IN`, `[NOT] BETWEEN`,
  `[NOT] LIKE` (`%`, `_`, case-sensitive), `||`, `+ - * / %` (integer `/` truncates toward zero,
  division by zero is NULL), three-valued logic without short-circuiting.
  Functions: `UPPER LOWER LENGTH ABS TYPEOF COALESCE`; aggregates `COUNT SUM AVG MIN MAX`.
* Transactions: `BEGIN`, `COMMIT`, `ROLLBACK` (schema changes included). A failing statement
  undoes only itself.

## Persistence

Without a transaction each successful non-SELECT statement rewrites the whole file
(temp file in the same directory + `os.replace`); `COMMIT` writes it too. If writing fails the
statement is undone and `ExecutionError` raised (a failed `COMMIT` leaves the transaction open).
Format: line `MINISQL 1`, then per table a JSON header line
`{"table", "columns": [{name,type,primary_key,not_null,unique,default}], "rows": N}` followed by
N JSON-array rows. Malformed files raise `ExecutionError("corrupt database file...")`.

## Limits

Whole-file rewrite on every statement and full scans for joins/uniqueness make it unsuitable for
large data. No subqueries, no comma joins, no `ALTER`, no concurrency control.
