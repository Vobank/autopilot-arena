"""cmconv: a CommonMark 0.31.2 Markdown-to-HTML converter (standard library only)."""

from .blocks import Parser
from .render import Renderer

__all__ = ["to_html"]


def to_html(markdown):
    """Convert CommonMark Markdown text to HTML, as specified by CommonMark 0.31.2."""
    if not isinstance(markdown, str):
        raise TypeError("to_html() expects a str")
    doc = Parser().parse(markdown)
    return Renderer().render(doc)
