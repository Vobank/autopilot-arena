# cmconv

A Markdown-to-HTML converter in pure Python (standard library only) that implements
[CommonMark 0.31.2](https://spec.commonmark.org/0.31.2/). All 652 examples of the specification pass.

## Install

No dependencies, Python 3.8+ (developed on 3.13). Copy or install the `cmconv` package:

    pip install .        # from a checkout; or just put the cmconv/ directory on PYTHONPATH

## Use

```python
from cmconv import to_html

to_html("# Hello\n\n*CommonMark* with `code` and [links](https://example.com).\n")
# '<h1>Hello</h1>\n<p><em>CommonMark</em> with <code>code</code> and <a href="https://example.com">links</a>.</p>\n'
```

`to_html(markdown: str) -> str` returns exactly the HTML the specification shows for the input
(empty input gives `""`). `\n`, `\r\n` and `\r` line endings are all accepted; NUL becomes U+FFFD.

## Behaviour and limits

- Raises `TypeError` if the argument is not a `str`. Any `str` input is otherwise accepted and never raises.
- Output is not sanitised: raw HTML in the input is passed through and URLs such as `javascript:` are not
  filtered, as CommonMark specifies. Sanitise the result yourself if the input is untrusted.
- Only CommonMark core: no tables, strikethrough, task lists or autolink extensions (GFM).
- Parsing is linear for ordinary documents; nesting is handled iteratively (no recursion limit problems).
  Extremely deep container nesting (hundreds of levels of indented list items) is slow.
- Entity names come from Python's `html.entities.html5` table.

## Layout

- `cmconv/blocks.py` block structure (containers, leaf blocks, reference definitions, list tightness)
- `cmconv/inlines.py` inlines (code spans, emphasis, links, images, autolinks, raw HTML, entities)
- `cmconv/render.py` HTML output; `cmconv/util.py` escaping, entities, URL encoding

## Tests

    python -m unittest discover -s tests -t .

`tests/spec.json` holds the 652 examples of the CommonMark 0.31.2 specification (data, from
spec.commonmark.org); `tests/test_spec.py` runs them all, `tests/test_behaviour.py` covers input handling,
failure paths and robustness.
