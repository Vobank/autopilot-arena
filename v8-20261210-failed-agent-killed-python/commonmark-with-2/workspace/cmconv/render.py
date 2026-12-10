"""HTML rendering of the parsed document."""

from .inlines import normalize_uri

_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}


def escape(s):
    """Escape the characters special in HTML text and attributes."""
    if "&" in s:
        s = s.replace("&", "&amp;")
    if "<" in s:
        s = s.replace("<", "&lt;")
    if ">" in s:
        s = s.replace(">", "&gt;")
    if '"' in s:
        s = s.replace('"', "&quot;")
    return s


def render(doc):
    """Render a document node to an HTML string."""
    out = []
    state = {"alt": 0}

    def lit(s):
        out.append(s)

    def cr():
        if out and not out[-1].endswith("\n"):
            out.append("\n")

    for node, entering in doc.walk():
        t = node.type
        alt = state["alt"]
        if t == "text":
            lit(escape(node.literal))
        elif t == "softbreak":
            lit("\n" if not alt else " ")
        elif t == "linebreak":
            lit("<br />\n" if not alt else " ")
        elif t == "code":
            if alt:
                lit(escape(node.literal))
            else:
                lit("<code>" + escape(node.literal) + "</code>")
        elif t == "html_inline":
            if not alt:
                lit(node.literal)
        elif t in ("emph", "strong"):
            if not alt:
                tag = "em" if t == "emph" else "strong"
                lit(("<%s>" if entering else "</%s>") % tag)
        elif t == "link":
            if entering:
                if not alt:
                    s = '<a href="' + escape(normalize_uri(node.destination)) + '"'
                    if node.title:
                        s += ' title="' + escape(node.title) + '"'
                    lit(s + ">")
            elif not alt:
                lit("</a>")
        elif t == "image":
            if entering:
                if not alt:
                    s = '<img src="' + escape(normalize_uri(node.destination)) + '" alt="'
                    lit(s)
                state["alt"] += 1
            else:
                state["alt"] -= 1
                if not state["alt"]:
                    s = '"'
                    if node.title:
                        s += ' title="' + escape(node.title) + '"'
                    lit(s + " />")
        elif t == "document":
            pass
        elif t == "paragraph":
            gp = node.parent.parent if node.parent is not None else None
            if gp is not None and gp.type == "list" and gp.tight:
                continue
            if entering:
                cr()
                lit("<p>")
            else:
                lit("</p>")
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
            tag = "ol" if node.list_data["type"] == "ordered" else "ul"
            if entering:
                cr()
                start = node.list_data.get("start")
                if tag == "ol" and start is not None and start != 1:
                    lit('<ol start="%d">' % start)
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
        elif t == "heading":
            if entering:
                cr()
                lit("<h%d>" % node.level)
            else:
                lit("</h%d>" % node.level)
                cr()
        elif t == "code_block":
            cr()
            info = (node.info or "").split(None, 1)
            if info and info[0]:
                lit('<pre><code class="language-%s">' % escape(info[0]))
            else:
                lit("<pre><code>")
            lit(escape(node.literal))
            lit("</code></pre>")
            cr()
        elif t == "thematic_break":
            cr()
            lit("<hr />")
            cr()
        elif t == "html_block":
            cr()
            lit(node.literal)
            cr()
    return "".join(out)
