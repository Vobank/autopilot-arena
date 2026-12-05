# inilite

INI-dialect parser and writer (Python 3, standard library only).

```python
from inilite import loads, dumps

cfg = loads('[server.web]\nport = 8_080\n')
cfg.getint("server.web", "port")   # 8080
cfg.set("server.web", "host", "a;b")
dumps(cfg)                          # comments/layout preserved, edits in place
```

API: `loads`, `dumps`, `Config` (`sections`, `keys`, `has`, `get`, `getint`,
`getbool`, `getlist`, `set`), `ParseError` (`line`, `column`, a `ValueError`),
`InterpolationError`. Interpolation (`${key}`, `${sec:key}`, `$$`) is lazy.
Syntax errors report `line:column` (1-based). Run tests: `python -m unittest discover -s tests`.
