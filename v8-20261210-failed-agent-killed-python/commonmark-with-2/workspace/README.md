# cmconv

A Markdown to HTML converter in pure Python (standard library only) that follows
the [CommonMark 0.31.2](https://spec.commonmark.org/0.31.2/) specification.

## Install

No dependencies. Python 3.8+. Copy or add the `cmconv` package to your path
(or `pip install .` from a checkout if you add packaging metadata).

## Usage

```python
from cmconv import to_html

print(to_html("# Hello\n\n*CommonMark* with [links](/url)\n"))
# <h1>Hello</h1>
# <p><em>CommonMark</em> with <a href="/url">links</a></p>
```

`to_html(markdown: str) -> str` returns exactly the HTML the spec shows for the
input. Raw HTML in the input is passed through unchanged (as the spec requires);
sanitize the output yourself if the input is untrusted. Line endings `\n`,
`\r\n` and `\r` are accepted; NUL characters become U+FFFD. The function does not
raise on any input.

## Layout

- `cmconv/blocks.py` – block structure (containers, lists, code, HTML blocks, reference definitions)
- `cmconv/inlines.py` – inlines (emphasis delimiter algorithm, links, code spans, autolinks, entities)
- `cmconv/render.py` – HTML output
- `cmconv/nodes.py` – AST node

## Tests

```
python -m unittest discover -s tests     # all 652 spec examples + extras
python tests/fuzz.py                     # crash/performance fuzz
```

`tests/spec.json` holds the examples of the 0.31.2 specification.

## Limits

No extensions (tables, strikethrough, ...), no smart punctuation, no HTML
sanitising. Only the HTML renderer is provided.
