# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
import minisql

db = minisql.connect()            # or minisql.connect("data.mdb") for a persistent database
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER DEFAULT 0);
    INSERT INTO users (id, name) VALUES (1, 'ann'), (2, 'bob');
""")
rows = db.execute("SELECT name, age FROM users ORDER BY name DESC")   # [('bob', 0), ('ann', 0)]
print(db.columns)                 # ['name', 'age']
```

Run the tests: `python -m unittest discover -s tests`.

## API

- `connect(path=None) -> Database`: `path` is a `str` or path-like; a missing file is created on first write.
- `Database.execute(sql)`: exactly one statement (optional trailing `;`); returns a list of tuples
  (SELECT) or `[]`. `executescript(sql)`: parses everything first, then runs statements in order and
  returns the last result. Non-`str` input raises `TypeError`.
- `Database.columns`: output column names of the last successful SELECT; `in_transaction`; `close()`
  (rolls back an open transaction).
- `SQLError(ValueError)`: lexical/syntax errors; `.line`, `.column` (1-based);
  `str(e) == "<line>:<column>: <message>"`. `ExecutionError`: every other failure.

## Supported SQL

`CREATE TABLE [IF NOT EXISTS]` (INTEGER/REAL/TEXT, PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT),
`DROP TABLE [IF EXISTS]`, `INSERT`, `UPDATE`, `DELETE`, `SELECT` (DISTINCT, INNER/LEFT JOIN, WHERE,
GROUP BY, HAVING, ORDER BY, LIMIT/OFFSET, `COUNT/SUM/AVG/MIN/MAX`, `UPPER LOWER LENGTH ABS TYPEOF COALESCE`),
`BEGIN/COMMIT/ROLLBACK`. Three-valued logic, no short-circuiting; `LIKE` with `%` and `_`; integer
division truncates toward zero; division by zero gives NULL. Every statement is atomic; ROLLBACK also
undoes CREATE/DROP.

## Persistence

Outside a transaction every successful non-SELECT statement rewrites the file (temporary file +
`os.replace`); `COMMIT` writes it too. A failed write raises `ExecutionError` and the statement is
undone. Format: `MINISQL 1`, then per table one JSON header line and one JSON array per row. A
malformed file raises `ExecutionError("corrupt database file...")`.

## Limits

No indexes (joins are nested loops), no subqueries, no ALTER, no comma joins, single connection.

Requires Python 3.9+. `key` and `text` are reserved words and cannot be column names. Importing
the package raises the interpreter recursion limit (long expression chains are compiled recursively).
