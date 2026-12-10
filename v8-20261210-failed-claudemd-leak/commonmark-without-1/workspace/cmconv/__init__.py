"""cmconv: a CommonMark (0.31.2) Markdown-to-HTML converter."""

from .blocks import BlockParser, parse_inlines
from .render import render


def to_html(markdown):
    parser = BlockParser()
    doc = parser.parse(markdown)
    parse_inlines(doc, parser.refmap)
    return render(doc)


__all__ = ["to_html"]
