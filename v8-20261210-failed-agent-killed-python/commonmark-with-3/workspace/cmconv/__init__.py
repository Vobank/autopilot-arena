"""cmconv: a CommonMark 0.31.2 Markdown-to-HTML converter (standard library only)."""

import sys

from .blocks import BlockParser
from .inlines import parse_inlines
from .render import render_html

__all__ = ["to_html"]


def to_html(markdown):
    """Convert CommonMark ``markdown`` to the HTML the specification prescribes."""
    old = sys.getrecursionlimit()
    # Deeply nested containers make the tree walkers recurse deeply.
    sys.setrecursionlimit(max(old, 100000))
    try:
        parser = BlockParser()
        doc = parser.parse(markdown)
        parse_inlines(doc, parser.refmap)
        return render_html(doc)
    finally:
        sys.setrecursionlimit(old)
