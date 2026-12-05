# inilite

INI-dialect parser and writer (Python 3, stdlib only).

    from inilite import loads, dumps
    cfg = loads("[a]
k = 1
")
    cfg.getint("a", "k")

Run tests: `python -m unittest discover -s tests`
