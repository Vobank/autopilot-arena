"""HTML rendering for cmconv."""

from .inlines import escape_html


def _plain(node):
    out = []
    c = node.first_child
    while c is not None:
        t = c.type
        if t in ("text", "code"):
            out.append(c.literal)
        elif t in ("softbreak", "linebreak"):
            out.append("\n")
        elif t in ("emph", "strong", "link", "image"):
            out.append(_plain(c))
        c = c.next
    return "".join(out)


def render_inlines(node):
    out = []
    c = node.first_child
    while c is not None:
        t = c.type
        if t == "text":
            out.append(escape_html(c.literal))
        elif t == "softbreak":
            out.append("\n")
        elif t == "linebreak":
            out.append("<br />\n")
        elif t == "code":
            out.append("<code>" + escape_html(c.literal) + "</code>")
        elif t == "html_inline":
            out.append(c.literal)
        elif t == "emph":
            out.append("<em>" + render_inlines(c) + "</em>")
        elif t == "strong":
            out.append("<strong>" + render_inlines(c) + "</strong>")
        elif t == "link":
            s = '<a href="' + escape_html(c.destination) + '"'
            if c.title:
                s += ' title="' + escape_html(c.title) + '"'
            out.append(s + ">" + render_inlines(c) + "</a>")
        elif t == "image":
            s = '<img src="' + escape_html(c.destination) + '" alt="' + escape_html(_plain(c)) + '"'
            if c.title:
                s += ' title="' + escape_html(c.title) + '"'
            out.append(s + " />")
        c = c.next
    return "".join(out)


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


def _block(node, o, tight=False):
    t = node.type
    if t == "paragraph":
        if tight:
            o.lit(render_inlines(node))
        else:
            o.cr()
            o.lit("<p>" + render_inlines(node) + "</p>\n")
    elif t == "heading":
        o.cr()
        o.lit("<h%d>%s</h%d>\n" % (node.level, render_inlines(node), node.level))
    elif t == "code_block":
        o.cr()
        cls = ""
        if node.info:
            word = node.info.split(None, 1)[0]
            cls = ' class="language-' + escape_html(word) + '"'
        o.lit("<pre><code" + cls + ">" + escape_html(node.literal) + "</code></pre>\n")
    elif t == "html_block":
        o.cr()
        o.lit(node.literal)
        o.cr()
    elif t == "thematic_break":
        o.cr()
        o.lit("<hr />\n")
    elif t == "block_quote":
        o.cr()
        o.lit("<blockquote>\n")
        _children(node, o)
        o.cr()
        o.lit("</blockquote>\n")
    elif t == "list":
        ld = node.list_data
        o.cr()
        if ld["type"] == "bullet":
            tag = "ul"
            o.lit("<ul>\n")
        else:
            tag = "ol"
            if ld["start"] != 1:
                o.lit('<ol start="%d">\n' % ld["start"])
            else:
                o.lit("<ol>\n")
        _children(node, o, ld["tight"])
        o.cr()
        o.lit("</%s>\n" % tag)
    elif t == "item":
        o.cr()
        o.lit("<li>")
        _children(node, o, tight)
        o.lit("</li>\n")


def _children(node, o, tight=False):
    c = node.first_child
    while c is not None:
        _block(c, o, tight)
        c = c.next


def render(doc):
    o = _Out()
    _children(doc, o)
    return "".join(o.parts)
