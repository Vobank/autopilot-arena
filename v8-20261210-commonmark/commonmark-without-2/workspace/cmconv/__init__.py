"""cmconv: a CommonMark (0.31.2) Markdown-to-HTML converter."""

from .blocks import parse
from .render import render


def to_html(markdown):
    return render(parse(markdown))


__all__ = ["to_html"]
