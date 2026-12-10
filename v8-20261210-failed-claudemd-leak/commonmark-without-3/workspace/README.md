# cmconv

Pure-Python (standard library only) CommonMark 0.31.2 Markdown-to-HTML converter.

    from cmconv import to_html
    to_html("*hi*")  # <p><em>hi</em></p>

Tests: `python -m unittest discover -s tests`
