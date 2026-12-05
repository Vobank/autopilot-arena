# inilite

INI-dialect parser and writer (Python 3, standard library only).

```python
from inilite import loads, dumps

cfg = loads("[db]\nport = 5_432\nhost = ${:name}\n")
cfg.getint("db", "port")        # 5432
cfg.set("db", "user", "me; x")  # edits the document text in place
dumps(cfg)                      # round-trips comments, spacing, order
```

Layout: `errors.py` (exceptions), `_scan.py` (quoted strings), `parser.py`
(document model with line spans), `config.py` (lookup, interpolation, getters,
`set`). Run the tests with `python -m unittest discover -s tests`.

## Notes on interpretation

- A header with no `]` reports column 1; a bad name inside `[...]` reports column 2.
- When a key line is both a duplicate and has a bad value, the value error wins.
- `keys("")` raises `KeyError` if the file has no keys before the first header.
- A logical line made only of backslash joins and whitespace is a blank line.
- `set()` drops a dangling backslash at the very end of the input before
  inserting a line, so the new line is not joined onto it.
