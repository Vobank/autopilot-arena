# minisql

Tiny in-memory SQL engine with optional file persistence. Python 3, standard library only.

```python
from minisql import connect, SQLError, ExecutionError

db = connect("data.mini")          # or connect() for a purely in-memory database
db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)")
db.execute("INSERT INTO t VALUES (1, 'a'), (2, 'b')")
print(db.execute("SELECT name FROM t ORDER BY id DESC"), db.columns)
```

Lexical/syntax errors raise `SQLError` (with `line`, `column`); every other failure raises
`ExecutionError`. Statements are atomic; `BEGIN`/`COMMIT`/`ROLLBACK` are supported.

Layout: `lexer.py` (tokens), `parser.py` (AST), `expr.py` (expression compiler),
`engine.py` (`Database`), `storage.py` (table model and file format).
Run the tests with `python -m unittest discover -s tests`.

## Limits and behaviour notes

- Reserved words (never usable as table/column names, there are no quoted identifiers): SELECT, FROM,
  WHERE, AND, OR, NOT, NULL, IS, IN, LIKE, BETWEEN, AS, ORDER, BY, GROUP, HAVING, LIMIT, OFFSET, DISTINCT,
  ASC, DESC, JOIN, INNER, LEFT, OUTER, ON, INSERT, INTO, VALUES, UPDATE, SET, DELETE, CREATE, TABLE, DROP,
  IF, EXISTS, PRIMARY, KEY, UNIQUE, DEFAULT, BEGIN, COMMIT, ROLLBACK, TRANSACTION, INTEGER, REAL, TEXT.
- Single writer: a database file is rewritten whole after each statement and there is no locking between
  connections to the same file.
- Every INSERT/UPDATE/DELETE costs time proportional to the table size.
- `GROUP BY` accepts expressions, but select list / HAVING / ORDER BY may only use bare GROUP BY columns
  outside aggregates.
