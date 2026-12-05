# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect()                      # or connect("data.minisql") for persistence
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER);
    INSERT INTO users VALUES (1, 'ann', 31), (2, 'bob', NULL);
""")
rows = db.execute("SELECT name, age FROM users ORDER BY id")   # [('ann', 31), ('bob', None)]
print(db.columns)                                              # ['name', 'age']
```

## API
- `connect(path=None) -> Database`; `Database.execute(sql)` (one statement), `executescript(sql)` (many; all parsed first),
  `columns` (names of the last successful SELECT), `in_transaction`, `close()` (rolls back an open transaction).
- `SQLError` (a `ValueError`) for lexical/syntax errors: `.line`, `.column`, `str(e) == "line:col: message"`.
- `ExecutionError` for every other failure (unknown table, constraint violation, type errors, corrupt file, write failure).

## Supported SQL
`CREATE/DROP TABLE`, `INSERT`, `UPDATE`, `DELETE`, `SELECT` (joins, `WHERE`, `GROUP BY`, `HAVING`, `ORDER BY`,
`DISTINCT`, `LIMIT/OFFSET`, aggregates, scalar functions), `BEGIN/COMMIT/ROLLBACK`. Three-valued logic, no
short-circuiting. Statements are atomic. With a file path every successful write statement (or `COMMIT`) rewrites the file
atomically (temp file + `os.replace`).

## Layout
`lexer.py` → `parser.py` (AST in `nodes.py`) → `engine.py` (execution, transactions) using `expr.py` (expression
compiler), `table.py` and `storage.py` (file format). Run the tests with `python -m unittest discover -s tests`.

## Limits and behaviour notes
- Reserved words (`TEXT`, `KEY`, `REAL`, `DEFAULT`, ...) cannot be used as table or column names.
- GROUP BY accepts only bare column references; select list, HAVING and ORDER BY may use those columns or aggregates.
- Persistence rewrites the whole file on every committed write and does no locking: one `Database` per file at a time
  (concurrent connections overwrite each other, last writer wins). Use a transaction to batch many writes into one file write.
- Joins are nested loops (quadratic); `LIKE` runs in linear space and does not backtrack exponentially.
- Corrupt files (bad header, bad JSON, wrong row count, violated constraints) raise `ExecutionError("corrupt database file: ...")`.
