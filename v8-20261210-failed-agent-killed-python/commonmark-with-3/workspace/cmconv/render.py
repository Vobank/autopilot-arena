"""HTML renderer for the document tree."""

from .inlines import escape_html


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
            self.lit("\n")


def _plain_text(node, out):
    c = node.first_child
    while c is not None:
        t = c.type
        if t in ("text", "code"):
            out.append(c.literal)
        elif t in ("softbreak", "linebreak"):
            out.append("\n")
        elif t in ("emph", "strong", "link", "image"):
            _plain_text(c, out)
        c = c.next


def _inlines(node, o):
    c = node.first_child
    while c is not None:
        t = c.type
        if t == "text":
            o.lit(escape_html(c.literal))
        elif t == "softbreak":
            o.lit("\n")
        elif t == "linebreak":
            o.lit("<br />\n")
        elif t == "code":
            o.lit("<code>" + escape_html(c.literal) + "</code>")
        elif t == "html_inline":
            o.lit(c.literal)
        elif t == "emph":
            o.lit("<em>")
            _inlines(c, o)
            o.lit("</em>")
        elif t == "strong":
            o.lit("<strong>")
            _inlines(c, o)
            o.lit("</strong>")
        elif t == "link":
            o.lit('<a href="' + escape_html(c.destination) + '"')
            if c.title:
                o.lit(' title="' + escape_html(c.title) + '"')
            o.lit(">")
            _inlines(c, o)
            o.lit("</a>")
        elif t == "image":
            parts = []
            _plain_text(c, parts)
            o.lit('<img src="' + escape_html(c.destination) + '" alt="'
                  + escape_html("".join(parts)) + '"')
            if c.title:
                o.lit(' title="' + escape_html(c.title) + '"')
            o.lit(" />")
        c = c.next


def _blocks(node, o):
    c = node.first_child
    while c is not None:
        t = c.type
        if t == "paragraph":
            gp = c.parent.parent if c.parent is not None else None
            if gp is not None and gp.type == "list" and gp.tight:
                _inlines(c, o)
            else:
                o.cr()
                o.lit("<p>")
                _inlines(c, o)
                o.lit("</p>")
                o.cr()
        elif t == "heading":
            o.cr()
            o.lit("<h%d>" % c.level)
            _inlines(c, o)
            o.lit("</h%d>" % c.level)
            o.cr()
        elif t == "block_quote":
            o.cr()
            o.lit("<blockquote>")
            o.cr()
            _blocks(c, o)
            o.cr()
            o.lit("</blockquote>")
            o.cr()
        elif t == "list":
            tag = "ul" if c.list_data.type == "bullet" else "ol"
            o.cr()
            if tag == "ol" and c.list_data.start != 1:
                o.lit('<ol start="%d">' % c.list_data.start)
            else:
                o.lit("<%s>" % tag)
            o.cr()
            _blocks(c, o)
            o.cr()
            o.lit("</%s>" % tag)
            o.cr()
        elif t == "item":
            o.lit("<li>")
            _blocks(c, o)
            o.lit("</li>")
            o.cr()
        elif t == "code_block":
            o.cr()
            lang = c.info.split(None, 1)[0] if c.info.strip() else ""
            if lang:
                o.lit('<pre><code class="language-' + escape_html(lang) + '">')
            else:
                o.lit("<pre><code>")
            o.lit(escape_html(c.literal))
            o.lit("</code></pre>")
            o.cr()
        elif t == "html_block":
            o.cr()
            o.lit(c.literal)
            o.cr()
        elif t == "thematic_break":
            o.cr()
            o.lit("<hr />")
            o.cr()
        c = c.next


def render_html(doc):
    """Render a parsed document tree to an HTML string."""
    o = _Out()
    _blocks(doc, o)
    return "".join(o.parts)
