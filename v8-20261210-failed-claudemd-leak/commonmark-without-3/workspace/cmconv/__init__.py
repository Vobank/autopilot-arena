"""cmconv: a CommonMark (0.31.2) Markdown-to-HTML converter."""
import sys
from urllib.parse import quote

from .blocks import Parser
from .inlines import parse_inlines

__all__ = ["to_html"]

_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}
_URL_SAFE = "-_.!~*'();/?:@&=+$,#"


def _esc(s):
    if "&" in s or "<" in s or ">" in s or '"' in s:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    return s


def _url(u):
    out = []
    i = 0
    n = len(u)
    while i < n:
        c = u[i]
        if c == "%" and i + 2 < n and all(h in "0123456789abcdefABCDEF" for h in u[i + 1:i + 3]):
            out.append(c)
        elif c.isascii() and (c.isalnum() or c in _URL_SAFE):
            out.append(c)
        else:
            out.append(quote(c, safe="", errors="replace") if c != "%" else "%25")
        i += 1
    return "".join(out)


def _plain(node, out):
    c = node.first
    while c is not None:
        t = c.t
        if t in ("text", "code"):
            out.append(_esc(c.lit))
        elif t in ("softbreak", "hardbreak"):
            out.append("\n")
        elif t == "html_inline":
            out.append(c.lit)
        else:
            _plain(c, out)
        c = c.next


def _inline(node, out):
    c = node.first
    while c is not None:
        t = c.t
        if t == "text":
            out.append(_esc(c.lit))
        elif t == "softbreak":
            out.append("\n")
        elif t == "hardbreak":
            out.append("<br />\n")
        elif t == "code":
            out.append("<code>" + _esc(c.lit) + "</code>")
        elif t == "html_inline":
            out.append(c.lit)
        elif t == "emph":
            out.append("<em>")
            _inline(c, out)
            out.append("</em>")
        elif t == "strong":
            out.append("<strong>")
            _inline(c, out)
            out.append("</strong>")
        elif t == "link":
            out.append('<a href="' + _esc(_url(c.dest)) + '"')
            if c.title:
                out.append(' title="' + _esc(c.title) + '"')
            out.append(">")
            _inline(c, out)
            out.append("</a>")
        elif t == "image":
            alt = []
            _plain(c, alt)
            out.append('<img src="' + _esc(_url(c.dest)) + '" alt="' + "".join(alt) + '"')
            if c.title:
                out.append(' title="' + _esc(c.title) + '"')
            out.append(" />")
        c = c.next


class _Renderer:
    def __init__(self, refmap):
        self.refmap = refmap
        self.out = []
        self.last = "\n"

    def lit(self, s):
        if s:
            self.out.append(s)
            self.last = s[-1]

    def cr(self):
        if self.last != "\n":
            self.lit("\n")

    def inline(self, content):
        buf = []
        _inline(parse_inlines(content, self.refmap), buf)
        self.lit("".join(buf))

    def block(self, b, tight=False):
        t = b.t
        if t == "document":
            for ch in b.children:
                self.block(ch)
        elif t == "paragraph":
            if tight:
                self.inline(b.content)
            else:
                self.cr()
                self.lit("<p>")
                self.inline(b.content)
                self.lit("</p>")
                self.cr()
        elif t == "heading":
            self.cr()
            self.lit("<h%d>" % b.level)
            self.inline(b.content)
            self.lit("</h%d>" % b.level)
            self.cr()
        elif t == "block_quote":
            self.cr()
            self.lit("<blockquote>")
            self.cr()
            for ch in b.children:
                self.block(ch)
            self.cr()
            self.lit("</blockquote>")
            self.cr()
        elif t == "list":
            self.cr()
            if b.ld["type"] == "bullet":
                tag = "ul"
                self.lit("<ul>")
            else:
                tag = "ol"
                st = b.ld["start"]
                self.lit("<ol>" if st == 1 else '<ol start="%d">' % st)
            self.cr()
            for ch in b.children:
                self.block(ch, b.tight)
            self.cr()
            self.lit("</%s>" % tag)
            self.cr()
        elif t == "item":
            self.lit("<li>")
            for ch in b.children:
                self.block(ch, tight)
            self.lit("</li>")
            self.cr()
        elif t == "code_block":
            self.cr()
            lang = b.info.split(None, 1)[0] if b.fenced and b.info.split() else ""
            if lang:
                self.lit('<pre><code class="language-%s">' % _esc(lang))
            else:
                self.lit("<pre><code>")
            self.lit(_esc(b.literal))
            self.lit("</code></pre>")
            self.cr()
        elif t == "html_block":
            self.cr()
            self.lit(b.literal)
            self.cr()
        elif t == "thematic_break":
            self.cr()
            self.lit("<hr />")
            self.cr()


def to_html(markdown):
    if sys.getrecursionlimit() < 20000:
        sys.setrecursionlimit(20000)
    p = Parser()
    doc = p.parse(markdown)
    r = _Renderer(p.refmap)
    r.block(doc)
    return "".join(r.out)
