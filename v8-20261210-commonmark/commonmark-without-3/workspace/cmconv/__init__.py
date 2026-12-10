"""cmconv: a CommonMark Markdown-to-HTML converter."""
import sys

from ._block import convert as _convert

__all__ = ["to_html"]


def to_html(markdown):
    """Convert CommonMark text to HTML."""
    if sys.getrecursionlimit() < 20000:
        sys.setrecursionlimit(20000)
    return _convert(markdown)
