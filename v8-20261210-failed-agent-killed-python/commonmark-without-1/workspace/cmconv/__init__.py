"""cmconv: a CommonMark Markdown-to-HTML converter."""
import sys

from .blocks import convert

if sys.getrecursionlimit() < 20000:
    sys.setrecursionlimit(20000)


def to_html(markdown):
    """Convert CommonMark text to HTML."""
    return convert(markdown)
