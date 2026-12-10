"""cmconv: a CommonMark 0.31.2 Markdown-to-HTML converter (pure standard library)."""
from .blocks import BlockParser
from .inlines import parse_inlines
from .render import Renderer

__all__ = ["to_html"]


def to_html(markdown):
    """Convert CommonMark Markdown text to HTML, as specified by CommonMark 0.31.2."""
    parser = BlockParser()
    doc = parser.parse(markdown)
    parse_inlines(doc, parser.refmap)
    r = Renderer()
    r.render(doc)
    return "".join(r.out)
