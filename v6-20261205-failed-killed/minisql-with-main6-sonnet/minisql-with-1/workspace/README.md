# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

## Usage

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.minisql") to persist
db.executescript("""
    CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0);
    INSERT INTO t (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
rows = db.execute("SELECT name, score FROM t ORDER BY id DESC")  # [('bob', 0.0), ('ann', 0.0)]
print(db.columns)                   # ['name', 'score']
```

Run the tests with `python -m unittest discover -s tests`.

## API

- `connect(path=None) -> Database`: `path` (str or path-like) enables persistence.
- `Database.execute(sql)`: exactly one statement (optional trailing `;`); returns rows
  (`list[tuple]`) for SELECT, else `[]`.
- `Database.executescript(sql)`: parses all statements first (a syntax error runs nothing),
  runs them in order, returns the last result. A failing statement stops the script; earlier
  ones stay applied.
- `Database.columns`: column names of the last successful SELECT (`[]` initially).
- `Database.in_transaction`; `Database.close()` rolls back an open transaction.
- Passing a non-`str` raises `TypeError`.

## Errors

- `SQLError(ValueError)`: every lexical/syntax error; `.line`, `.column` (1-based);
  `str(e) == "<line>:<column>: <message>"`. The whole text is tokenized first, so lexical
  errors are reported before syntax errors; end-of-input errors point just after the last
  character.
- `ExecutionError(Exception)`: everything else (unknown table/column/function, type
  mismatch, constraint violations, bad operand types, transaction misuse, I/O and corrupt
  file problems). Messages such as `no such table: t`, `UNIQUE constraint failed: t.id`,
  `type mismatch for column c: expected INTEGER, got TEXT` are exact.

## Supported SQL

- `CREATE TABLE [IF NOT EXISTS]` (INTEGER/REAL/TEXT; PRIMARY KEY, NOT NULL, UNIQUE,
  DEFAULT literal), `DROP TABLE [IF EXISTS]`.
- `INSERT INTO t [(cols)] VALUES (...), ...`, `UPDATE ... SET ... [WHERE]`, `DELETE FROM ... [WHERE]`.
  Every statement is atomic; UPDATE checks UNIQUE once, against the final table.
- `SELECT [DISTINCT] items [FROM t [alias] [INNER|LEFT [OUTER]] JOIN ... ON ...] [WHERE]
  [GROUP BY] [HAVING] [ORDER BY] [LIMIT n [OFFSET m]]`; `*` and `q.*`; aggregates COUNT, SUM,
  AVG, MIN, MAX; scalar functions UPPER, LOWER, LENGTH, ABS, TYPEOF, COALESCE.
- Expressions: `OR AND NOT`, comparisons, `IS [NOT] NULL`, `[NOT] IN (list)`,
  `[NOT] BETWEEN`, `[NOT] LIKE`, `||`, `+ - * / %`. Three-valued logic; nothing
  short-circuits. Integer `/` truncates toward zero; division by zero yields NULL.
- `BEGIN | COMMIT | ROLLBACK [TRANSACTION]`; ROLLBACK also undoes CREATE/DROP.

## Limits

No subqueries, indexes, table constraints, ALTER, UNION, or CROSS/comma joins. Values are
`int`, `float`, `str`, `None`. Names are case-insensitive; declared spelling is kept.

## Persistence file format

UTF-8 text: line 1 `MINISQL 1`; then per table (creation order) a JSON header line
`{"table": ..., "columns": [{"name", "type", "primary_key", "not_null", "unique", "default"}],
"rows": N}` followed by N JSON-array rows. Outside a transaction every successful non-SELECT
statement rewrites the file (temp file in the same directory + `os.replace`); `COMMIT`
writes it; statements inside a transaction do not. If writing fails the statement is undone
and `ExecutionError` is raised (a failed `COMMIT` leaves the transaction open). A bad
header, JSON or row count raises `ExecutionError("corrupt database file: ...")` on `connect`.

## Layout

`minisql/lexer.py` tokenizer, `parser.py` AST, `expr.py` expression compiler/evaluator,
`engine.py` statements and transactions, `storage.py` file I/O, `model.py` schema.
