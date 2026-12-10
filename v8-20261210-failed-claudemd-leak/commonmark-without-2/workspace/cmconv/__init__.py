"""cmconv: a CommonMark 0.31.2 Markdown-to-HTML converter (standard library only)."""
import sys

from .blocks import BlockParser
from .render import render_html

__all__ = ["to_html"]


def to_html(markdown):
    """Convert CommonMark text to HTML."""
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 50000))  # deeply nested containers recurse in the renderer
    try:
        return render_html(BlockParser().parse(markdown))
    finally:
        sys.setrecursionlimit(old)
