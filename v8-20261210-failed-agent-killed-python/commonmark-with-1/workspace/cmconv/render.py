"""HTML renderer."""

from .node import walk
from .utils import escape_html


class _Renderer:
    def __init__(self):
        self.out = []
        self.last = "\n"
        self.disable = 0

    def lit(self, s):
        if s:
            self.out.append(s)
            self.last = s[-1]

    def cr(self):
        if self.last != "\n":
            self.lit("\n")

    def tag(self, s):
        if self.disable == 0:
            self.lit(s)

    def render(self, root):
        for node, entering in walk(root):
            getattr(self, "n_" + node.type)(node, entering)
        return "".join(self.out)

    def n_document(self, node, entering):
        pass

    def n_text(self, node, entering):
        self.lit(escape_html(node.literal))

    def n_softbreak(self, node, entering):
        self.lit("\n")

    def n_linebreak(self, node, entering):
        self.tag("<br />")
        self.cr()

    def n_code(self, node, entering):
        self.tag("<code>")
        self.lit(escape_html(node.literal))
        self.tag("</code>")

    def n_html_inline(self, node, entering):
        if self.disable == 0:
            self.lit(node.literal)

    def n_emph(self, node, entering):
        self.tag("<em>" if entering else "</em>")

    def n_strong(self, node, entering):
        self.tag("<strong>" if entering else "</strong>")

    def n_link(self, node, entering):
        if entering:
            s = '<a href="' + escape_html(node.destination) + '"'
            if node.title:
                s += ' title="' + escape_html(node.title) + '"'
            self.tag(s + ">")
        else:
            self.tag("</a>")

    def n_image(self, node, entering):
        if entering:
            if self.disable == 0:
                self.lit('<img src="' + escape_html(node.destination) + '" alt="')
            self.disable += 1
        else:
            self.disable -= 1
            if self.disable == 0:
                s = '"'
                if node.title:
                    s += ' title="' + escape_html(node.title) + '"'
                self.lit(s + " />")

    def n_paragraph(self, node, entering):
        gp = node.parent.parent if node.parent is not None else None
        if gp is not None and gp.type == "list" and gp.tight:
            return
        if entering:
            self.cr()
            self.tag("<p>")
        else:
            self.tag("</p>")
            self.cr()

    def n_heading(self, node, entering):
        tag = "h%d" % node.level
        if entering:
            self.cr()
            self.tag("<" + tag + ">")
        else:
            self.tag("</" + tag + ">")
            self.cr()

    def n_block_quote(self, node, entering):
        if entering:
            self.cr()
            self.tag("<blockquote>")
            self.cr()
        else:
            self.cr()
            self.tag("</blockquote>")
            self.cr()

    def n_list(self, node, entering):
        name = "ul" if node.list_data["type"] == "bullet" else "ol"
        if entering:
            start = node.list_data["start"]
            self.cr()
            if name == "ol" and start is not None and start != 1:
                self.tag('<ol start="%d">' % start)
            else:
                self.tag("<" + name + ">")
            self.cr()
        else:
            self.cr()
            self.tag("</" + name + ">")
            self.cr()

    def n_item(self, node, entering):
        if entering:
            self.tag("<li>")
        else:
            self.tag("</li>")
            self.cr()

    def n_code_block(self, node, entering):
        words = node.info.split(None, 1) if node.info else []
        self.cr()
        if words:
            self.tag('<pre><code class="language-' + escape_html(words[0]) + '">')
        else:
            self.tag("<pre><code>")
        self.lit(escape_html(node.literal))
        self.tag("</code></pre>")
        self.cr()

    def n_html_block(self, node, entering):
        self.cr()
        self.lit(node.literal)
        self.cr()

    def n_thematic_break(self, node, entering):
        self.cr()
        self.tag("<hr />")
        self.cr()


def render_html(doc):
    return _Renderer().render(doc)
