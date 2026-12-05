# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # in memory; connect("data.mini") persists to a file
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER DEFAULT 18);
    INSERT INTO users (id, name) VALUES (1, 'Ann'), (2, 'Bob');
""")
print(db.execute("SELECT name, age + 1 AS next FROM users ORDER BY name DESC"))
# [('Bob', 19), ('Ann', 19)]
print(db.columns)                   # ['name', 'next']

try:
    db.execute("SELEC 1")
except SQLError as e:               # lexical/syntax errors: str(e) == "1:1: ..."
    print(e.line, e.column)
try:
    db.execute("INSERT INTO users (id, name) VALUES (1, 'Dup')")
except ExecutionError as e:         # everything else
    print(e)                        # UNIQUE constraint failed: users.id
```

## API

| name | meaning |
| --- | --- |
| `connect(path=None)` | returns a `Database`; with `path` (str or path-like) it opens the file if it exists |
| `Database.execute(sql)` | exactly one statement (optional trailing `;`); returns rows (`list[tuple]`) for SELECT, else `[]` |
| `Database.executescript(sql)` | parses **all** statements first (a syntax error runs nothing), then runs them; returns the last result |
| `Database.columns` | column names of the last successful SELECT (`[]` initially) |
| `Database.in_transaction` | `True` between `BEGIN` and `COMMIT`/`ROLLBACK` |
| `Database.close()` | rolls back an open transaction |
| `SQLError(ValueError)` | lexical/syntax error with 1-based `line`, `column`; `str(e) == "<line>:<column>: <message>"` |
| `ExecutionError(Exception)` | every other failure (unknown table, constraint violation, type error, corrupt file ...) |

Passing a non-`str` to `execute`/`executescript` raises `TypeError`.

## Supported SQL

* `CREATE TABLE [IF NOT EXISTS]` (types `INTEGER`, `REAL`, `TEXT`; `PRIMARY KEY`, `NOT NULL`, `UNIQUE`, `DEFAULT`), `DROP TABLE [IF EXISTS]`
* `INSERT INTO t [(cols)] VALUES (...), (...)`, `UPDATE ... SET ... [WHERE]`, `DELETE FROM t [WHERE]`
* `SELECT [DISTINCT] ... FROM t [alias] [INNER|LEFT [OUTER]] JOIN ... ON ... WHERE ... GROUP BY ... HAVING ... ORDER BY ... LIMIT n [OFFSET m]`
* aggregates `COUNT SUM AVG MIN MAX`; scalar functions `UPPER LOWER LENGTH ABS TYPEOF COALESCE`
* operators `OR AND NOT = <> != < <= > >= IS [NOT] NULL [NOT] IN [NOT] BETWEEN [NOT] LIKE || + - * / %` with SQL three-valued logic
* `BEGIN`, `COMMIT`, `ROLLBACK` (schema changes are rolled back too)

Behaviour worth knowing:

* Names are case-insensitive; declared spelling is kept in messages and `db.columns`.
* Integer `/` truncates toward zero, `%` takes the sign of the left operand, division by zero gives NULL.
* No short-circuit evaluation: `0 AND 'a' < 1` is an `ExecutionError`. Number-versus-text comparison is an error.
* WHERE/ON/HAVING keep a row only for a nonzero number.
* Every statement is atomic; inside a transaction a failing statement undoes only itself.
* `SELECT COUNT(*)` over an empty table gives `[(0,)]`.
* `ORDER BY` accepts an output position, an explicit alias, or an expression; NULL sorts first; the sort is stable.

## Persistence

With a path, every successful non-SELECT statement outside a transaction (and `COMMIT`) rewrites the
file: a temporary file in the same directory is written and moved into place with `os.replace`. On an
`OSError` the temporary file is removed, the old file stays untouched, `ExecutionError` is raised and the
statement is undone (a failed `COMMIT` leaves the transaction open).

Format (UTF-8): `MINISQL 1`, then per table one JSON header line
`{"table": ..., "columns": [{"name", "type", "primary_key", "not_null", "unique", "default"}], "rows": N}`
followed by N JSON array lines. A bad header, bad JSON or wrong row count raises
`ExecutionError("corrupt database file...")`.

## Layout and tests

`minisql/lexer.py` (tokens), `parser.py` (statements and expression trees), `expr.py` (name resolution and
evaluation), `query.py` (SELECT), `database.py` (statements, transactions), `storage.py` (file format),
`model.py` (immutable tables: statements swap in new tables, which gives atomicity and cheap transaction snapshots).

```
python -m unittest discover -s tests
```
