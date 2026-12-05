# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.mini") for persistence
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 0);
    INSERT INTO users (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
rows = db.execute("SELECT name, score FROM users ORDER BY id DESC")  # [('bob', 0.0), ('ann', 0.0)]
print(db.columns)                   # ['name', 'score']
try:
    db.execute("SELEC 1")
except SQLError as e:
    print(e.line, e.column, e)      # 1 1 1:1: unexpected 'SELEC', expected statement
```

## API

- `connect(path=None) -> Database`; `path` may be a str or path-like. A missing file is created on the first write.
- `Database.execute(sql)` runs exactly one statement (optional trailing `;`) and returns the rows of a
  SELECT as a list of tuples, or `[]`. `executescript(sql)` parses every statement first (a syntax error runs
  nothing), runs them in order and returns the last result.
- `Database.columns` – output column names of the last successful SELECT; `Database.in_transaction`;
  `Database.close()` rolls back an open transaction.
- Errors: `SQLError(ValueError)` for lexical/syntax errors (`line`, `column`, `str(e) == "L:C: message"`);
  `ExecutionError` for everything else (unknown table/column, constraint or type violations, bad operand
  types, transaction misuse, I/O or corrupt-file problems). Non-`str` SQL raises `TypeError`.

## SQL supported

`CREATE TABLE [IF NOT EXISTS]` (INTEGER/REAL/TEXT; PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT), `DROP TABLE [IF EXISTS]`,
`INSERT`, `UPDATE`, `DELETE`, `SELECT` (DISTINCT, INNER/LEFT joins, WHERE, GROUP BY, HAVING, ORDER BY,
LIMIT/OFFSET, aggregates COUNT/SUM/AVG/MIN/MAX), scalar functions UPPER, LOWER, LENGTH, ABS, TYPEOF, COALESCE,
`BEGIN`/`COMMIT`/`ROLLBACK`.

Semantics worth knowing: three-valued logic with no short-circuiting; `/` and `%` on integers truncate toward
zero and division by zero yields NULL; integer columns reject REAL values; every statement is atomic; a failing
statement inside a transaction undoes only itself.

## Persistence

Without a transaction every successful write statement rewrites the file (temp file + `os.replace`); `COMMIT`
writes it too. If writing fails the statement is undone and `ExecutionError` raised. Format: `MINISQL 1`, then per
table a JSON header line `{"table", "columns", "rows"}` followed by one JSON array per row. Malformed files raise
`ExecutionError("corrupt database file...")`.

## Layout and tests

`minisql/`: `lexer`, `parser` (AST), `expr` (name resolution, compilation to closures), `values` (SQL value
semantics), `select`, `database` (statements, transactions), `catalog`, `storage`.
Run the tests with `python -m unittest discover -s tests -t .`.
