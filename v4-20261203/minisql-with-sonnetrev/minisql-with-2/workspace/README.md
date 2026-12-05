# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Usage

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # in memory; connect("data.mini") persists to a file
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0);
    INSERT INTO users (id, name) VALUES (1, 'ann'), (2, 'bob');
    UPDATE users SET score = score + 1.5 WHERE name LIKE 'a%';
""")
rows = db.execute("SELECT name, score FROM users ORDER BY id")   # [('ann', 1.5), ('bob', 0.0)]
print(db.columns)                                                # ['name', 'score']

try:
    db.execute("SELEC 1")
except SQLError as e:
    print(e.line, e.column, e)      # 1:1: unexpected 'SELEC'
```

Run the tests with `python -m unittest discover -s tests`.

## API

- `connect(path=None) -> Database`; `path` may be a `str` or path-like.
- `Database.execute(sql)` runs exactly one statement (optionally followed by `;`) and returns a
  `list[tuple]` (rows of a SELECT, otherwise `[]`).
- `Database.executescript(sql)` parses all statements first (a syntax error runs nothing), then runs
  them in order and returns the last statement's result.
- `Database.columns`: result column names of the last successful SELECT (alias, declared column
  name, or the exact source text of the expression).
- `Database.in_transaction`, `Database.close()` (rolls back an open transaction).
- Passing a non-`str` to `execute`/`executescript` raises `TypeError`.

## Errors

- `SQLError(ValueError)` for every lexical or syntax error; has 1-based `line` and `column`, and
  `str(e) == "<line>:<column>: <message>"`. The whole text is tokenized first, so a lexical error
  anywhere is reported before any syntax error.
- `ExecutionError(Exception)` for everything else (unknown tables/columns, type mismatches,
  constraint violations, bad operand types, transaction misuse, corrupt or unwritable files).
  Every statement is atomic: when it raises, the database is unchanged.

## Supported SQL

- DDL: `CREATE TABLE [IF NOT EXISTS]` (INTEGER, REAL, TEXT; PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT),
  `DROP TABLE [IF EXISTS]`.
- DML: `INSERT ... VALUES`, `UPDATE ... SET ... [WHERE]` (right sides see the old row; UNIQUE is
  checked at the end), `DELETE FROM ... [WHERE]`.
- `SELECT [DISTINCT]` with `*`/`q.*`, aliases, `[INNER|LEFT [OUTER]] JOIN ... ON`, `WHERE`,
  `GROUP BY`, `HAVING`, `ORDER BY` (position, alias or expression), `LIMIT [OFFSET]`.
- Expressions: three-valued logic (no short-circuit), `= <> != < <= > >=`, `IS [NOT] NULL`,
  `[NOT] IN`, `[NOT] BETWEEN`, `[NOT] LIKE`, `+ - * / %` (integer `/` truncates toward zero,
  division by zero gives NULL), `||`; functions `UPPER LOWER LENGTH ABS TYPEOF COALESCE`;
  aggregates `COUNT SUM AVG MIN MAX`.
- Transactions: `BEGIN`, `COMMIT`, `ROLLBACK` (schema changes are rolled back too). A failing
  statement inside a transaction undoes only itself.

## Persistence

With `connect(path)` the whole database is rewritten after every successful non-SELECT statement
outside a transaction (and on `COMMIT`) via a temporary file and `os.replace`. If writing fails,
the old file is kept, `ExecutionError` is raised and the statement is undone (a failed `COMMIT`
leaves the transaction open). The file is UTF-8: a `MINISQL 1` header, then per table a JSON line
`{"table", "columns", "rows"}` followed by one JSON array per row. A missing file is created at the
first write; a malformed file raises `ExecutionError("corrupt database file...")`.

## Layout

`minisql/lexer.py` (tokens) → `parser.py` (statements and expression trees) → `evaluator.py`
(name binding and expression semantics) → `database.py` (execution, transactions) with
`storage.py` (table model, constraints, file format).
