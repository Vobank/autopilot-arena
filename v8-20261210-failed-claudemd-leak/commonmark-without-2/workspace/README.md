# cmconv

Pure-Python (standard library only) CommonMark 0.31.2 Markdown-to-HTML converter.

```python
from cmconv import to_html
to_html("# Hello *world*")  # '<h1>Hello <em>world</em></h1>\n'
```

Tests: `python tests/test_spec.py` runs all 652 spec examples (`tests/spec.json`).
