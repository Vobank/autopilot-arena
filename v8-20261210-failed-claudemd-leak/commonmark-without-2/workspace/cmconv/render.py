"""HTML rendering of the AST."""
from .common import escape_html


def _plain(node, out):
    c = node.first_child
    while c is not None:
        t = c.type
        if t in ("text", "code", "html_inline"):
            out.append(escape_html(c.literal))
        elif t in ("softbreak", "linebreak"):
            out.append("\n")
        else:
            _plain(c, out)
        c = c.next


class Renderer:
    def __init__(self):
        self.out = []
        self.last = "\n"

    def lit(self, s):
        if s:
            self.out.append(s)
            self.last = s[-1]

    def cr(self):
        if self.last != "\n":
            self.out.append("\n")
            self.last = "\n"

    def render(self, node):
        t = node.type
        lit = self.lit
        if t == "document":
            self.children(node)
        elif t == "text":
            lit(escape_html(node.literal))
        elif t == "softbreak":
            lit("\n")
        elif t == "linebreak":
            lit("<br />\n")
        elif t == "code":
            lit("<code>" + escape_html(node.literal) + "</code>")
        elif t == "html_inline":
            lit(node.literal)
        elif t == "emph":
            lit("<em>")
            self.children(node)
            lit("</em>")
        elif t == "strong":
            lit("<strong>")
            self.children(node)
            lit("</strong>")
        elif t == "link":
            s = '<a href="' + escape_html(node.destination) + '"'
            if node.title:
                s += ' title="' + escape_html(node.title) + '"'
            lit(s + ">")
            self.children(node)
            lit("</a>")
        elif t == "image":
            alt = []
            _plain(node, alt)
            s = '<img src="' + escape_html(node.destination) + '" alt="' + "".join(alt) + '"'
            if node.title:
                s += ' title="' + escape_html(node.title) + '"'
            lit(s + " />")
        elif t == "paragraph":
            gp = node.parent.parent if node.parent is not None else None
            if gp is not None and gp.type == "list" and gp.tight:
                self.children(node)
            else:
                self.cr()
                lit("<p>")
                self.children(node)
                lit("</p>")
                self.cr()
        elif t == "heading":
            self.cr()
            lit("<h%d>" % node.level)
            self.children(node)
            lit("</h%d>" % node.level)
            self.cr()
        elif t == "code_block":
            self.cr()
            cls = ""
            if node.info:
                first = node.info.replace("\t", " ").split(" ")[0]
                if first:
                    cls = ' class="language-' + escape_html(first) + '"'
            lit("<pre><code" + cls + ">" + escape_html(node.literal) + "</code></pre>")
            self.cr()
        elif t == "html_block":
            self.cr()
            lit(node.literal)
            self.cr()
        elif t == "thematic_break":
            self.cr()
            lit("<hr />")
            self.cr()
        elif t == "block_quote":
            self.cr()
            lit("<blockquote>")
            self.cr()
            self.children(node)
            self.cr()
            lit("</blockquote>")
            self.cr()
        elif t == "list":
            ld = node.list_data
            self.cr()
            if ld.type == "bullet":
                lit("<ul>")
            elif ld.start != 1:
                lit('<ol start="%d">' % ld.start)
            else:
                lit("<ol>")
            self.cr()
            self.children(node)
            self.cr()
            lit("</ul>" if ld.type == "bullet" else "</ol>")
            self.cr()
        elif t == "item":
            lit("<li>")
            self.children(node)
            lit("</li>")
            self.cr()

    def children(self, node):
        c = node.first_child
        while c is not None:
            self.render(c)
            c = c.next


def render_html(doc):
    r = Renderer()
    r.render(doc)
    return "".join(r.out)
