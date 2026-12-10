# cmconv

A CommonMark 0.31.2 Markdown-to-HTML converter in pure Python (standard library only, Python 3.8+).

## Install

No dependencies. Copy the `cmconv/` package into your project, or run from this checkout.

## Usage

```python
from cmconv import to_html

to_html("# Hello\n\n*CommonMark* with [links](https://example.com)\n")
# '<h1>Hello</h1>\n<p><em>CommonMark</em> with <a href="https://example.com">links</a></p>\n'
```

`to_html(markdown: str) -> str` returns exactly the HTML the specification shows for its examples
(`<br />`, `<hr />`, `<img ... />`, `\n` after each block). Raw HTML in the input is passed through
unchanged, as CommonMark requires; sanitise the output yourself if the input is untrusted.

## Behaviour and limits

- Never raises on any `str` input: malformed constructs fall back to literal text, as the spec defines.
  `\r\n` and `\r` line endings are accepted; NUL characters become U+FFFD.
- Entities come from `html.entities.html5`; label matching uses Unicode case folding.
- Link destinations are percent-encoded; titles, alt text and text are HTML-escaped.
- Parsing is linear-time on the pathological inputs we tested (long runs of `[`, `*`, backticks, `<`) and
  neither the parser nor the renderer recurses, so deeply nested input cannot overflow the stack.
- Not included (outside CommonMark): tables, strikethrough, autolink extension, footnotes, smart punctuation.

## Layout

- `cmconv/blocks.py` block structure (containers, leaf blocks, reference definitions)
- `cmconv/inlines.py` inline parsing (emphasis, links, code spans, raw HTML, autolinks)
- `cmconv/render.py` HTML output; `cmconv/util.py` escaping and URL helpers; `cmconv/node.py` the tree

## Tests

```
python -m unittest discover -s tests
```

`tests/spec.json` holds the 652 examples of the CommonMark 0.31.2 specification
(<https://spec.commonmark.org/0.31.2/spec.json>); all pass. `tests/test_extra.py` covers edge cases
and robustness.
