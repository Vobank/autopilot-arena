"""HTML renderer."""
from .utils import escape_html, normalize_uri


def _walk(root):
    stack = [root]
    while stack:
        n = stack.pop()
        yield n
        kids = []
        c = n.first_child
        while c:
            kids.append(c)
            c = c.next
        stack.extend(reversed(kids))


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
            self.lit("\n")

    def plain(self, node):
        parts = []
        for n in _walk(node):
            if n is node:
                continue
            t = n.type
            if t in ("text", "code"):
                parts.append(n.literal)
            elif t in ("softbreak", "linebreak"):
                parts.append("\n")
        return "".join(parts)

    def render(self, root):
        """Iterative traversal (no recursion limit on deeply nested input)."""
        stack = [(root, True)]
        while stack:
            node, entering = stack.pop()
            if entering:
                getattr(self, "r_" + node.type)(node, True)
                if node.type == "image":
                    getattr(self, "r_image")(node, False)
                    continue
                stack.append((node, False))
                kids = []
                c = node.first_child
                while c:
                    kids.append(c)
                    c = c.next
                for k in reversed(kids):
                    stack.append((k, True))
            else:
                getattr(self, "r_" + node.type)(node, False)

    def r_document(self, n, e):
        pass

    def r_paragraph(self, n, e):
        gp = n.parent.parent if n.parent else None
        if gp is not None and gp.type == "list" and gp.tight:
            return
        if e:
            self.cr()
            self.lit("<p>")
        else:
            self.lit("</p>")
            self.cr()

    def r_heading(self, n, e):
        if e:
            self.cr()
            self.lit("<h%d>" % n.level)
        else:
            self.lit("</h%d>" % n.level)
            self.cr()

    def r_thematic_break(self, n, e):
        if e:
            self.cr()
            self.lit("<hr />")
            self.cr()

    def r_block_quote(self, n, e):
        self.cr()
        self.lit("<blockquote>" if e else "</blockquote>")
        self.cr()

    def r_list(self, n, e):
        tag = "ul" if n.list_data["type"] == "bullet" else "ol"
        self.cr()
        if not e:
            self.lit("</%s>" % tag)
        elif tag == "ol" and n.list_data["start"] != 1:
            self.lit('<ol start="%d">' % n.list_data["start"])
        else:
            self.lit("<%s>" % tag)
        self.cr()

    def r_item(self, n, e):
        if e:
            self.lit("<li>")
        else:
            self.lit("</li>")
            self.cr()

    def r_code_block(self, n, e):
        if not e:
            return
        self.cr()
        words = n.info.split() if n.is_fenced else []
        if words:
            self.lit('<pre><code class="language-%s">' % escape_html(words[0]))
        else:
            self.lit("<pre><code>")
        self.lit(escape_html(n.literal))
        self.lit("</code></pre>")
        self.cr()

    def r_html_block(self, n, e):
        if e:
            self.cr()
            self.lit(n.literal)
            self.cr()

    # inlines
    def r_text(self, n, e):
        if e:
            self.lit(escape_html(n.literal))

    def r_softbreak(self, n, e):
        if e:
            self.lit("\n")

    def r_linebreak(self, n, e):
        if e:
            self.lit("<br />\n")

    def r_code(self, n, e):
        if e:
            self.lit("<code>" + escape_html(n.literal) + "</code>")

    def r_html_inline(self, n, e):
        if e:
            self.lit(n.literal)

    def r_emph(self, n, e):
        self.lit("<em>" if e else "</em>")

    def r_strong(self, n, e):
        self.lit("<strong>" if e else "</strong>")

    def r_link(self, n, e):
        if not e:
            self.lit("</a>")
            return
        s = '<a href="' + escape_html(normalize_uri(n.destination)) + '"'
        if n.title:
            s += ' title="' + escape_html(n.title) + '"'
        self.lit(s + ">")

    def r_image(self, n, e):
        if e:
            return
        s = '<img src="' + escape_html(normalize_uri(n.destination)) + '" alt="' + escape_html(self.plain(n)) + '"'
        if n.title:
            s += ' title="' + escape_html(n.title) + '"'
        self.lit(s + " />")
