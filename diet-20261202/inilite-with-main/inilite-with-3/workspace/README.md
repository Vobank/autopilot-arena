# inilite

INI-dialect parser and writer (Python 3, standard library only).

```python
import inilite
cfg = inilite.loads('[db]\nport = 5_432\n')
cfg.getint("db", "port")      # 5432
cfg.set("db", "host", "x y;")  # edits the document text
inilite.dumps(cfg)            # round-trips comments, spacing, order
```

Layout: `inilite/_parser.py` (lines -> sections/entries), `_quote.py` (quoted
strings), `config.py` (lookup, interpolation, getters, `set`).

Tests: `python -m unittest discover -s tests -t .`
