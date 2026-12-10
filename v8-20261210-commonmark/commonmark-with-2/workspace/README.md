# cmconv

A Markdown-to-HTML converter in pure Python (standard library only) that follows
the [CommonMark specification, version 0.31.2](https://spec.commonmark.org/0.31.2/).
All 652 examples of the specification pass (`tests/spec.json`).

## Install

No dependencies; Python 3.8+. Copy the `cmconv` directory into your project, or
run from a checkout of this repository.

## Use

```python
from cmconv import to_html

to_html("# Hello\n\n*CommonMark* works.\n")
# '<h1>Hello</h1>\n<p><em>CommonMark</em> works.</p>\n'
```

Command line (UTF-8 in, UTF-8 out):

```
python -m cmconv README.md > README.html
echo '> quoted' | python -m cmconv
```

## Behaviour and limits

- `to_html(markdown: str) -> str` returns exactly the HTML shown in the spec's
  examples (including trailing newlines); it raises no exceptions for any `str`
  input (a non-`str` argument raises `AttributeError`/`TypeError`).
- Line endings `\r\n`, `\r` and `\n` are all accepted; U+0000 becomes U+FFFD.
- Raw HTML in the input is passed through unchanged, as the spec requires.
  **The output is not sanitised**: do not render untrusted input without
  filtering the HTML (and `javascript:` URLs) yourself.
- Only the CommonMark core is implemented: no tables, strikethrough, task lists
  or autolink extensions (GFM).
- Parsing is linear for typical documents. Pathological inputs, such as
  thousands of nested list levels, are quadratic; nesting depth is not limited
  and never causes a recursion error.

## Tests

```
python -m unittest discover -s tests     # spec examples + extra tests
python tests/run_spec.py                 # list failing spec examples, if any
python tests/fuzz.py 20000               # random-input crash check
```

## Layout

`blocks.py` block parser (container/leaf algorithm), `inlines.py` inline parser
(delimiter stack, links, references), `render.py` HTML output, `nodes.py` tree,
`util.py` escaping, entities and URL normalisation.
