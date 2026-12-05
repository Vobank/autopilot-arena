# minisql

A tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
import minisql

db = minisql.connect()            # or minisql.connect("data.mini") for a file-backed database
db.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER);
    INSERT INTO users VALUES (1, 'Ann', 30), (2, 'Bob', NULL);
""")
rows = db.execute("SELECT name, age FROM users ORDER BY id")   # [('Ann', 30), ('Bob', None)]
print(db.columns)                                               # ['name', 'age']
```

## API

- `connect(path=None) -> Database`; `Database.execute(sql)` (one statement), `executescript(sql)`,
  `columns`, `in_transaction`, `close()` (rolls back an open transaction).
- `SQLError` (a `ValueError` with `line`/`column`) for lexical and syntax errors;
  `ExecutionError` for everything else. Non-`str` input raises `TypeError`.

Supported: `CREATE/DROP TABLE`, `INSERT`, `UPDATE`, `DELETE`, `SELECT` (joins, `WHERE`, `GROUP BY`,
`HAVING`, `DISTINCT`, `ORDER BY`, `LIMIT/OFFSET`, aggregates, scalar functions), `BEGIN/COMMIT/ROLLBACK`,
three-valued logic. Statements are atomic; with a file path every successful statement outside a
transaction (and `COMMIT`) rewrites the file atomically via a temp file and `os.replace`.

## Layout

`lexer.py` tokens · `parser.py` tuple ASTs · `expr.py` name resolution and evaluation ·
`executor.py` statements (copy-on-write over immutable tables, so snapshots are free) ·
`storage.py` file format · `database.py` the public class.

## Tests

`python -m unittest discover -s tests -t .`
