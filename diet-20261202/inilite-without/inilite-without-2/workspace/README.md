# inilite

INI-dialect parser and writer (standard library only).

```python
import inilite
cfg = inilite.loads("[a]
x = 1
")
cfg.getint("a", "x")
inilite.dumps(cfg)
```

Run tests: `python -m unittest discover -s tests`
