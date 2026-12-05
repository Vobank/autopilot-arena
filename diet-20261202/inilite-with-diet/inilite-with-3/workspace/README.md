# inilite

INI-dialect parser and writer (Python 3, stdlib only).

    import inilite
    cfg = inilite.loads(text)
    cfg.get("section", "key"); cfg.set("section", "key", "v"); inilite.dumps(cfg)

Run tests: `python -m unittest discover -s tests -t .`

## Notes on interpretation

- A comment after a closing quote or a section header's `]` must be preceded by whitespace (`"a" ;x` is fine, `"a";x` is an error).
- Blank/comment status is decided on the first physical line of a logical line.
- `${key}` resolves in the section where the containing entry was found (after inheritance).
- Interpolation is iterative, so reference chains of any depth resolve.
- `set()` re-parses the document after each edit (simple and always consistent; O(n) per call).
