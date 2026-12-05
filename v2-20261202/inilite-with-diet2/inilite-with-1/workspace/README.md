# inilite

INI-dialect parser and writer (Python 3, standard library only).

```python
import inilite

cfg = inilite.loads('[db]\nport = 5_432\nurl = host:${port}\n')
cfg.getint("db", "port")      # 5432
cfg.get("db.replica", "url")  # inherits from [db] -> "host:5_432"
cfg.set("db", "user", "me")   # edits the document text minimally
print(inilite.dumps(cfg))     # comments/spacing preserved
```

Errors: `ParseError` (a `ValueError` with `line`/`column`), `InterpolationError`.
Getters raise `ValueError` for invalid values; missing keys raise `KeyError`
unless a default is given. Tests: `python -m unittest discover -s tests`.

Layout: `errors.py`, `_quoting.py` (escapes), `_parser.py` (text -> model),
`config.py` (`Config`: lookup, interpolation, getters, `set`).
