# inilite

INI-dialect parser and writer in pure Python 3 (standard library only).

```python
from inilite import loads, dumps

cfg = loads("[server.web]\nport = 8_080\nname = ${host}\n[server]\nhost = example\n")
cfg.getint("server.web", "port")   # 8080
cfg.get("server.web", "host")      # "example" (inherited from [server])
cfg.set("server", "debug", "yes")  # edits the text in place, keeps comments
print(dumps(cfg))
```

API: `loads`, `dumps`, `Config` (`sections keys has get getint getbool getlist set`),
`ParseError` (a `ValueError` with `line`/`column`), `InterpolationError`.

Errors: syntax problems raise `ParseError` (`"<line>:<column>: <message>"`);
bad `$` references, missing keys and cycles raise `InterpolationError` (also
when a default is given); invalid values in typed getters raise `ValueError`.

Layout: `inilite/parser.py` (lines -> entries), `quoting.py` (escapes),
`config.py` (lookup, interpolation, getters, `set`). Tests: `python -m unittest discover -s tests`.
