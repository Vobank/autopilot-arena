# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.mini") for a file-backed database
db.executescript("""
    CREATE TABLE emp (id INTEGER PRIMARY KEY, name TEXT NOT NULL, dept TEXT, sal REAL DEFAULT 0);
    INSERT INTO emp (id, name, dept, sal) VALUES (1, 'ann', 'eng', 10), (2, 'bob', 'eng', 20.5);
""")
rows = db.execute("SELECT dept, COUNT(*) AS n, AVG(sal) FROM emp GROUP BY dept")
print(rows)        # [('eng', 2, 15.25)]
print(db.columns)  # ['dept', 'n', 'AVG(sal)']
```

Run the tests with `python -m unittest discover -s tests -t .`.

## API

| Name | Meaning |
|---|---|
| `connect(path=None)` | Returns a `Database`. `path` (str or path-like) is loaded if the file exists (an empty file is an empty database); a missing file is created on the first write. |
| `db.execute(sql)` | Exactly one statement, optionally followed by `;`. Returns a list of tuples (SELECT) or `[]`. |
| `db.executescript(sql)` | Parses *all* statements first (a syntax error runs nothing), then runs them in order; returns the last result. A failing statement stops the script, earlier ones stay applied. |
| `db.columns` | Output column names of the last successful SELECT (initially `[]`). |
| `db.in_transaction` | `True` between `BEGIN` and `COMMIT`/`ROLLBACK`. |
| `db.close()` | Rolls back an open transaction. `Database` is also a context manager. |

Passing a non-`str` to `execute`/`executescript` raises `TypeError`.

## Errors

* `SQLError` (a `ValueError`): every lexical or syntax error. Has `line` and `column` (1-based);
  `str(e)` is `"<line>:<column>: <message>"`. A lexical error anywhere in the text is reported before any
  syntax error; at end of input the position is just after the last character.
* `ExecutionError` (plain `Exception`): everything else — unknown tables/columns/functions, type
  mismatches, constraint violations, bad transactions, corrupt files, failed writes. Messages such as
  `no such table: t`, `UNIQUE constraint failed: t.c`, `type mismatch for column c: expected INTEGER, got TEXT`
  are stable.

Every statement is atomic: if it raises, the database is exactly as before.

## Supported SQL

* **DDL**: `CREATE TABLE [IF NOT EXISTS] t (col INTEGER|REAL|TEXT [PRIMARY KEY] [NOT NULL] [UNIQUE] [DEFAULT lit], ...)`,
  `DROP TABLE [IF EXISTS] t`. Names are case-insensitive; the spelling used in `CREATE` is the declared name.
* **DML**: `INSERT INTO t [(cols)] VALUES (...), (...)`, `UPDATE t SET c = e, ... [WHERE e]`, `DELETE FROM t [WHERE e]`.
  UPDATE evaluates all right sides against the old row and checks UNIQUE once at the end.
* **SELECT**: `[DISTINCT] items [FROM t [AS] a [INNER|LEFT [OUTER]] JOIN u ON e ...] [WHERE] [GROUP BY] [HAVING]
  [ORDER BY e [ASC|DESC], ...] [LIMIT n [OFFSET m]]`. Items: `*`, `q.*`, `expr [[AS] alias]`.
  ORDER BY accepts an output position, an explicit alias, or an expression. NULL sorts first.
* **Expressions**: `OR AND NOT`, comparisons, `IS [NOT] NULL`, `[NOT] IN (...)`, `[NOT] BETWEEN`, `[NOT] LIKE`
  (`%`, `_`), `||`, `+ - * / %`, unary `+ -`. SQL three-valued logic; nothing short-circuits. Integer `/` truncates
  toward zero; division or modulo by zero yields NULL. Comparing a number with text, or doing arithmetic on text,
  is an `ExecutionError`.
* **Functions**: `UPPER LOWER LENGTH ABS TYPEOF COALESCE`; aggregates `COUNT(*) COUNT SUM AVG MIN MAX`
  (select list, HAVING, ORDER BY only).
* **Transactions**: `BEGIN`, `COMMIT`, `ROLLBACK` (optionally `TRANSACTION`); rollback also undoes `CREATE`/`DROP`.
  A failing statement inside a transaction undoes only itself.

Not supported: subqueries, `CROSS`/`RIGHT`/`FULL` joins, `ALTER`, indexes, `DISTINCT` inside aggregates,
comma joins, multi-column keys. Joins are plain nested loops (WHERE applies after all joins), so large joins are O(n*m).

## Persistence file

UTF-8 text. Line 1 is `MINISQL 1`; then, per table in creation order, a JSON header line
`{"table": ..., "columns": [{"name", "type", "primary_key", "not_null", "unique", "default"}, ...], "rows": N}`
followed by N JSON-array lines. Outside a transaction every successful non-SELECT statement rewrites the file
(temporary file in the same directory + `os.replace`); `COMMIT` writes it. If the write fails the statement is undone
(a failed `COMMIT` leaves the transaction open) and an `ExecutionError` is raised. A malformed file raises
`ExecutionError("corrupt database file: ...")` from `connect`.

## Layout

`lexer.py` tokens · `parser.py` AST · `expr.py` expression compiler/functions/aggregates · `catalog.py` tables and
storage rules · `engine.py` `Database` and statement execution · `storage.py` file format.
