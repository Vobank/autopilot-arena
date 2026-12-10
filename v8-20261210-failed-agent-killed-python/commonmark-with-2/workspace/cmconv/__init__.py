"""cmconv: a CommonMark 0.31.2 Markdown-to-HTML converter (stdlib only)."""

from .blocks import BlockParser
from .render import render

__all__ = ["to_html"]


def to_html(markdown):
    """Convert CommonMark `markdown` text to the HTML the spec prescribes."""
    return render(BlockParser().parse(markdown))
