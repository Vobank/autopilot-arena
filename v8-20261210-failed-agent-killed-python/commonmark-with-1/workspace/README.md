# cmconv

A pure-Python (standard library only) Markdown-to-HTML converter implementing
[CommonMark 0.31.2](https://spec.commonmark.org/0.31.2/). No dependencies,.

## Install / use

Copy or install the `cmconv` package (`pip install .` is not required; add the repo to `PYTHONPATH`).

```python
from cmconv import to_html

print(to_html("# Hello\n\n*CommonMark* with `code`.\n"))
# <h1>Hello</h1>
# <p><em>CommonMark</em> with <code>code</code>.</p>
```

`to_html(markdown: str) -> str` returns exactly the HTML the specification gives for the
input (blocks and inlines, reference links, raw HTML passed through unchanged, entities,
tabs, lazy continuation, tight/loose lists, ...). Output is not sanitised: raw HTML in the
input is emitted as the spec requires, and `javascript:` URLs are not filtered, so
sanitise the result yourself if the input is untrusted.

## Behaviour notes

* `\r\n`, `\r` and `\n` line endings are all accepted; NUL becomes U+FFFD.
* Named entities come from `html.entities.html5`; invalid numeric references become U+FFFD.
* Link labels match with Unicode case folding; the first definition of a label wins.
* Parenthesis nesting in bare link destinations is limited to 32 levels (the spec allows
  implementation limits) to avoid quadratic scans.
* The converter never raises on any string input; nesting depth is not limited by recursion.

## Tests

```
python -m unittest discover -s tests     # all 652 spec examples + edge cases
python tests/run_spec.py -v              # spec examples with diffs
```

`tests/spec.json` is the official example list of the 0.31.2 specification (test data only).

## Layout

`blocks.py` block structure parser, `inlines.py` inline parser (delimiter-stack
emphasis, brackets), `render.py` HTML output, `node.py` tree, `utils.py` helpers.
