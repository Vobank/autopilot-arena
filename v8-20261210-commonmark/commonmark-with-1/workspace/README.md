# cmconv

A pure-Python (standard library only) Markdown-to-HTML converter implementing
[CommonMark 0.31.2](https://spec.commonmark.org/0.31.2/). It passes all 652
examples of the specification.

## Install

No dependencies. Python 3.8+ (developed on 3.13). Copy
the `cmconv/` package onto your path.

## Use

```python
from cmconv import to_html

to_html("# Hello\n\n*CommonMark* with `code`.\n")
# '<h1>Hello</h1>\n<p><em>CommonMark</em> with <code>code</code>.</p>\n'
```

`to_html(markdown: str) -> str` returns exactly the HTML the spec shows for
the input (reference-renderer conventions: `<br />`, `<hr />`, tight lists
without `<p>`, `class="language-x"` on fenced code with an info string).

## Behaviour and limits

- Line endings `\n`, `\r\n` and `\r` are all accepted; NUL becomes U+FFFD.
- Raw HTML is passed through unchanged (as the spec requires); there is no
  sanitising. Do not render untrusted input without filtering the result.
- No extensions (tables, strikethrough, smart punctuation, ...): spec only.
- Passing a non-`str` raises `TypeError`. Malformed Markdown never raises:
  per the spec, unmatched constructs become literal text.
- Deep nesting is handled iteratively (no recursion limit). Link destinations
  nest at most 32 parentheses deep (as in cmark), keeping parsing linear-ish.

## Tests

```
python -m unittest discover -s tests -t .   # spec examples + extra tests
python tests/fuzz.py                        # crash/timing fuzz
```

`tests/spec.json` is the official example list of the 0.31.2 spec (data only).

## Layout

`blocks.py` block structure parser · `inlines.py` inline parser (delimiter
stack algorithm) · `render.py` HTML output · `util.py` escaping/entities/URL
normalisation · `node.py` AST.
