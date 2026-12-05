# inilite

INI-dialect parser and writer (Python 3, standard library only).

```python
from inilite import loads, dumps
cfg = loads("[a]\nx = 1\n")
cfg.getint("a", "x")      # 1
cfg.set("a", "y", "${x}") # edits the document text in place
dumps(cfg)                # round-trips comments, spacing, order
```

Run the tests: `python -m unittest discover -s tests`

## Notes on ambiguous spec points

- A comment may follow a section header's `]` directly (`[a];x`).
- `Config.set` appending a key right after a line that ends in an end-of-input
  backslash removes that backslash so the new line is not joined into it.
- In `getlist`, whitespace after a quoted item (e.g. `"" x`) is interior to the
  item, not edge whitespace, and is kept.
