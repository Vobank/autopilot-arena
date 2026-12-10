"""cmconv: a CommonMark (0.31.2) Markdown-to-HTML converter in pure Python."""
from .blocks import BlockParser
from .render import render_html

__all__ = ['to_html']


def to_html(markdown):
    """Convert CommonMark ``markdown`` to the HTML the specification prescribes."""
    return render_html(BlockParser().parse(markdown))
