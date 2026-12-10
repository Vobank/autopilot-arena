"""HTML renderer for the document tree."""

from .nodes import walk
from .util import escape_html


class _Out:
    def __init__(self):
        self.parts = []
        self.last = "\n"

    def lit(self, s):
        if s:
            self.parts.append(s)
            self.last = s[-1]

    def cr(self):
        if self.last != "\n":
            self.parts.append("\n")
            self.last = "\n"


def render(doc):
    """Render a parsed document node to an HTML string."""
    out = _Out()
    lit, cr = out.lit, out.cr
    no_tags = 0
    for node, entering in walk(doc):
        t = node.type
        if t == "text":
            lit(escape_html(node.literal))
        elif t == "softbreak":
            lit("\n")
        elif t == "linebreak":
            if no_tags == 0:
                lit("<br />")
            lit("\n")
        elif t == "code":
            if no_tags == 0:
                lit("<code>")
            lit(escape_html(node.literal))
            if no_tags == 0:
                lit("</code>")
        elif t == "html_inline":
            if no_tags == 0:
                lit(node.literal)
        elif t in ("emph", "strong"):
            if no_tags == 0:
                tag = "em" if t == "emph" else "strong"
                lit("<%s>" % tag if entering else "</%s>" % tag)
        elif t == "link":
            if no_tags == 0:
                if entering:
                    s = '<a href="' + escape_html(node.destination) + '"'
                    if node.title:
                        s += ' title="' + escape_html(node.title) + '"'
                    lit(s + ">")
                else:
                    lit("</a>")
        elif t == "image":
            if entering:
                if no_tags == 0:
                    lit('<img src="' + escape_html(node.destination) + '" alt="')
                no_tags += 1
            else:
                no_tags -= 1
                if no_tags == 0:
                    if node.title:
                        lit('" title="' + escape_html(node.title))
                    lit('" />')
        elif t == "paragraph":
            p = node.parent
            grand = p.parent if p is not None else None
            tight = grand is not None and grand.type == "list" and grand.tight
            if not tight:
                if entering:
                    cr()
                    lit("<p>")
                else:
                    lit("</p>")
                    cr()
            elif not entering:
                pass
        elif t == "heading":
            tag = "h%d" % node.level
            if entering:
                cr()
                lit("<%s>" % tag)
            else:
                lit("</%s>" % tag)
                cr()
        elif t == "thematic_break":
            cr()
            lit("<hr />")
            cr()
        elif t == "block_quote":
            if entering:
                cr()
                lit("<blockquote>")
                cr()
            else:
                cr()
                lit("</blockquote>")
                cr()
        elif t == "list":
            tag = "ul" if node.list_type == "bullet" else "ol"
            if entering:
                cr()
                if tag == "ol" and node.start != 1:
                    lit('<ol start="%d">' % node.start)
                else:
                    lit("<%s>" % tag)
                cr()
            else:
                cr()
                lit("</%s>" % tag)
                cr()
        elif t == "item":
            if entering:
                lit("<li>")
            else:
                lit("</li>")
                cr()
        elif t == "code_block":
            cr()
            info = node.info.split(None, 1)[0] if node.info.strip() else ""
            if info:
                lit('<pre><code class="language-' + escape_html(info) + '">')
            else:
                lit("<pre><code>")
            lit(escape_html(node.literal))
            lit("</code></pre>")
            cr()
        elif t == "html_block":
            cr()
            lit(node.literal)
            cr()
    return "".join(out.parts)
