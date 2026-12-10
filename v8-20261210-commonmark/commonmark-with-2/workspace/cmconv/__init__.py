"""cmconv: a CommonMark 0.31.2 Markdown-to-HTML converter (standard library only)."""

from .blocks import BlockParser
from .inlines import InlineParser
from .nodes import walk
from .render import render

__all__ = ["to_html"]


def to_html(markdown):
    """Convert CommonMark ``markdown`` to the HTML specified by CommonMark 0.31.2."""
    parser = BlockParser()
    doc = parser.parse(markdown)
    inline = InlineParser(parser.refmap)
    for node, entering in walk(doc):
        if entering and node.type in ("paragraph", "heading"):
            inline.parse(node)
    return render(doc)
