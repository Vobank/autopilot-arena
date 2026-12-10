"""HTML rendering of the parsed tree (iterative, so deep nesting cannot overflow the stack)."""

from .util import encode_url, escape_html


def _plain(node):
    """Plain-text content of an image description."""
    out = []
    stack = [node.first_child]
    # iterative pre-order walk limited to the subtree
    cur = node.first_child
    stack = []
    while cur is not None:
        t = cur.type
        if t in ("text", "code"):
            out.append(cur.literal)
        elif t in ("softbreak", "linebreak"):
            out.append("\n")
        if cur.first_child is not None and t not in ("text", "code", "html_inline"):
            stack.append(cur)
            cur = cur.first_child
            continue
        while cur is not None and cur.next is None:
            cur = stack.pop() if stack else None
        if cur is not None:
            cur = cur.next
    return "".join(out)


class Renderer:
    """Renders a document tree to an HTML string."""

    def __init__(self):
        self.buf = []

    def lit(self, s):
        if s:
            self.buf.append(s)

    def cr(self):
        if self.buf and not self.buf[-1].endswith("\n"):
            self.buf.append("\n")

    def render(self, doc):
        stack = []
        cur = doc.first_child
        while True:
            if cur is None:
                if not stack:
                    break
                parent = stack.pop()
                self.leave(parent)
                cur = parent.next
                continue
            if self.enter(cur):
                stack.append(cur)
                cur = cur.first_child
            else:
                cur = cur.next
        return "".join(self.buf)

    def enter(self, n):
        """Emit the opening of n; return True if its children must be rendered (and left())."""
        t = n.type
        lit = self.lit
        if t == "text":
            lit(escape_html(n.literal))
        elif t == "softbreak":
            lit("\n")
        elif t == "linebreak":
            lit("<br />\n")
        elif t == "code":
            lit("<code>" + escape_html(n.literal) + "</code>")
        elif t == "html_inline":
            lit(n.literal)
        elif t == "html_block":
            self.cr()
            lit(n.literal)
            self.cr()
        elif t == "emph":
            lit("<em>")
            return True
        elif t == "strong":
            lit("<strong>")
            return True
        elif t == "link":
            s = '<a href="' + escape_html(encode_url(n.destination)) + '"'
            if n.title:
                s += ' title="' + escape_html(n.title) + '"'
            lit(s + ">")
            return True
        elif t == "image":
            s = '<img src="' + escape_html(encode_url(n.destination)) + '" alt="' + escape_html(_plain(n)) + '"'
            if n.title:
                s += ' title="' + escape_html(n.title) + '"'
            lit(s + " />")
        elif t == "paragraph":
            if not self._tight_item(n):
                self.cr()
                lit("<p>")
            return True
        elif t == "heading":
            self.cr()
            lit("<h%d>" % n.level)
            return True
        elif t == "block_quote":
            self.cr()
            lit("<blockquote>")
            self.cr()
            return True
        elif t == "list":
            ld = n.list_data
            self.cr()
            if ld.type == "ordered":
                lit("<ol>" if ld.start == 1 else '<ol start="%d">' % ld.start)
            else:
                lit("<ul>")
            self.cr()
            return True
        elif t == "item":
            lit("<li>")
            return True
        elif t == "code_block":
            self.cr()
            word = n.info.split(None, 1)[0] if n.info.strip() else ""
            if word:
                lit('<pre><code class="language-' + escape_html(word) + '">')
            else:
                lit("<pre><code>")
            lit(escape_html(n.literal))
            lit("</code></pre>")
            self.cr()
        elif t == "thematic_break":
            self.cr()
            lit("<hr />")
            self.cr()
        else:
            return True
        return False

    @staticmethod
    def _tight_item(p):
        gp = p.parent.parent if p.parent is not None else None
        return gp is not None and gp.type == "list" and gp.tight

    def leave(self, n):
        t = n.type
        lit = self.lit
        if t == "emph":
            lit("</em>")
        elif t == "strong":
            lit("</strong>")
        elif t == "link":
            lit("</a>")
        elif t == "paragraph":
            if not self._tight_item(n):
                lit("</p>")
                self.cr()
        elif t == "heading":
            lit("</h%d>" % n.level)
            self.cr()
        elif t == "block_quote":
            self.cr()
            lit("</blockquote>")
            self.cr()
        elif t == "list":
            self.cr()
            lit("</ol>" if n.list_data.type == "ordered" else "</ul>")
            self.cr()
        elif t == "item":
            lit("</li>")
            self.cr()
