# cmconv

A pure-Python (standard library only) Markdown to HTML converter that follows the
[CommonMark specification 0.31.2](https://spec.commonmark.org/0.31.2/).

## Install

No dependencies. Copy or install the `cmconv` package (Python 3.8+; developed on 3.13):

    # put the cmconv/ folder on PYTHONPATH (or next to your script); nothing to pip install

## Usage

    >>> from cmconv import to_html
    >>> to_html("# Hello\n\nSome *emphasis* and a [link](http://example.com).\n")
    '<h1>Hello</h1>\n<p>Some <em>emphasis</em> and a <a href="http://example.com">link</a>.</p>\n'

`to_html(markdown: str) -> str` returns the HTML shown in the spec's examples
(same whitespace and tag forms, e.g. `<hr />`, `<br />`).

## Behaviour and limits

- All 652 examples of the 0.31.2 spec pass (`tests/spec.json`, run by `tests/test_spec.py`).
- Raw HTML is passed through unchanged, exactly as CommonMark specifies; sanitise the output
  yourself if the input is untrusted (`javascript:` URLs are not filtered either).
- `\n`, `\r\n` and `\r` are all line endings.
- `to_html` raises `TypeError` for non-`str` input and nothing else. The converter is fully
  iterative (no recursion), so nesting depth is limited only by memory, and it is thread-safe
  (no global state is touched). Pathological inputs were measured to be fast (e.g. 64,000 list
  items in ~0.6 s), but a strict worst-case linear bound is not guaranteed.
- NUL and lone surrogate characters become U+FFFD.
- Not included: syntax extensions (tables, strikethrough, ...), source positions, a CLI.

## Layout

- `cmconv/blocks.py` block structure (container/leaf line algorithm), `cmconv/inlines.py` inline
  parsing (delimiter stack, bracket stack), `cmconv/render.py` HTML output, `cmconv/utils.py` helpers.

## Tests

    python -m unittest discover -s tests -v
