"""cmconv: a CommonMark 0.31.2 Markdown-to-HTML converter (standard library only)."""
from .blocks import BlockParser
from .render import render

__all__ = ['to_html']


def to_html(markdown):
    """Convert CommonMark 0.31.2 text to HTML.

    ``markdown`` must be a ``str`` (anything else raises ``TypeError``). Returns
    the HTML string exactly as the spec's examples show. Raw HTML in the input
    is passed through unsanitised. Lone surrogates are replaced by U+FFFD and
    NUL by U+FFFD. Never recurses, so nesting depth is only limited by memory.
    """
    if not isinstance(markdown, str):
        raise TypeError('markdown must be str, not %s' % type(markdown).__name__)
    return render(BlockParser().parse(markdown))
