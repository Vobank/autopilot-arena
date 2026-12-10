"""cmconv: a CommonMark (0.31.2) Markdown-to-HTML converter, standard library only."""

from .blocks import BlockParser
from .render import render_html

__all__ = ["to_html"]


def to_html(markdown):
    """Convert CommonMark text to HTML as specified by CommonMark 0.31.2."""
    return render_html(BlockParser().parse(markdown))
