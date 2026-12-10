# cmconv

A Markdown-to-HTML converter in pure Python (standard library only), implementing
[CommonMark 0.31.2](https://spec.commonmark.org/0.31.2/). Requires Python 3.8+.

## Install

No dependencies. Copy the `cmconv/` directory into your project or put the repository root on `PYTHONPATH`.

## Usage

```python
from cmconv import to_html

to_html("# Hello\n\n*world*")
# '<h1>Hello</h1>\n<p><em>world</em></p>\n'
```

`to_html(markdown: str) -> str` returns exactly the HTML CommonMark 0.31.2 specifies
(as in the spec's examples). Line endings (`\n`, `\r\n`, `\r`) are normalised and NUL
characters become U+FFFD, per the spec.

## Behaviour and limits

* Output is the spec's reference HTML: no smart punctuation, no extensions
  (tables, strikethrough, ...), and raw HTML and `javascript:` URLs are passed through
  unfiltered, as the spec requires of a conforming renderer. Sanitise the output
  yourself if the input is untrusted.
* `to_html` never raises on any `str` input; deeply nested input is handled without
  hitting the recursion limit (tree traversal and rendering are iterative).
* Passing a non-`str` raises `AttributeError`/`TypeError` from the standard library.

## Layout

* `cmconv/blocks.py` – block structure (containers, leaves, reference definitions)
* `cmconv/inlines.py` – inline parsing (delimiter-stack emphasis, links, code spans...)
* `cmconv/render.py` – HTML output; `cmconv/refs.py`, `cmconv/utils.py` – helpers

## Tests

```
python -m unittest discover -s tests
```

`tests/spec.json` holds all 652 examples of the CommonMark 0.31.2 specification
(`tests/test_spec.py` runs each one); `tests/test_extra.py` covers robustness cases.
`python tests/show.py [example numbers]` prints diffs for failing spec examples.
