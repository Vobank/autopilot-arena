"""cmconv: a CommonMark (0.31.2) Markdown-to-HTML converter, stdlib only."""

from .blocks import Parser
from .render import render_html

__all__ = ["to_html"]


def to_html(markdown):
    """Convert CommonMark `markdown` to HTML, as specified by CommonMark 0.31.2."""
    if not isinstance(markdown, str):
        raise TypeError("to_html expects a str")
    return render_html(Parser().parse(markdown))
