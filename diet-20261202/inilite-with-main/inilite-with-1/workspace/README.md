# inilite

INI-dialect parser and writer (Python 3, standard library only).

```python
import inilite
cfg = inilite.loads("[db]\nport = 5_432\n")
cfg.getint("db", "port")      # 5432
cfg.set("db", "host", "x;y")  # edits the document text in place
inilite.dumps(cfg)            # round-trips comments, spacing, order
```

Run the tests: `python -m unittest discover -s tests -t .`
