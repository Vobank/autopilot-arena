"""HTML renderer for the node tree (iterative: safe for very deep nesting)."""

from .util import escape_html

_LEAVES = frozenset(("text", "softbreak", "linebreak", "code", "html_inline",
                     "code_block", "html_block", "thematic_break"))


def _walk(root):
    """Yield (node, entering) events for `root` and its descendants."""
    node = root
    entering = True
    while node is not None:
        yield node, entering
        if entering and node.type not in _LEAVES and node.first_child is not None:
            node = node.first_child
        elif node is root:
            if entering and node.type not in _LEAVES and node.first_child is None:
                yield node, False
            break
        else:
            if entering and node.type not in _LEAVES:
                # childless container: emit exit
                yield node, False
            if node.next is not None:
                node = node.next
                entering = True
            else:
                node = node.parent
                entering = False


def _alt_text(image):
    out = []
    for node, entering in _walk(image):
        if node is image or not entering:
            continue
        t = node.type
        if t in ("text", "code"):
            out.append(escape_html(node.literal))
        elif t in ("softbreak", "linebreak"):
            out.append("\n")
    return "".join(out)


def render_html(doc):
    """Render a document node to an HTML string."""
    parts = []
    last = [""]

    def lit(s):
        if s:
            parts.append(s)
            last[0] = s[-1]

    def cr():
        if last[0] != "\n" and last[0] != "":
            lit("\n")

    image_node = None
    for node, entering in _walk(doc):
        t = node.type
        if image_node is not None:
            if node is image_node and not entering:
                image_node = None
            continue
        if t == "text":
            lit(escape_html(node.literal))
        elif t == "softbreak":
            lit("\n")
        elif t == "linebreak":
            lit("<br />\n")
        elif t == "code":
            lit("<code>" + escape_html(node.literal) + "</code>")
        elif t == "html_inline":
            lit(node.literal)
        elif t == "emph" or t == "strong":
            tag = "em" if t == "emph" else "strong"
            lit(("<" if entering else "</") + tag + ">")
        elif t == "link":
            if entering:
                s = '<a href="' + escape_html(node.destination) + '"'
                if node.title:
                    s += ' title="' + escape_html(node.title) + '"'
                lit(s + ">")
            else:
                lit("</a>")
        elif t == "image":
            if entering:
                s = ('<img src="' + escape_html(node.destination) + '" alt="'
                     + _alt_text(node) + '"')
                if node.title:
                    s += ' title="' + escape_html(node.title) + '"'
                lit(s + " />")
                image_node = node
        elif t == "paragraph":
            gp = node.parent.parent if node.parent is not None else None
            if gp is not None and gp.type == "list" and gp.list_data["tight"]:
                continue
            if entering:
                cr()
                lit("<p>")
            else:
                lit("</p>")
                cr()
        elif t == "heading":
            tag = "h%d" % node.level
            if entering:
                cr()
                lit("<" + tag + ">")
            else:
                lit("</" + tag + ">")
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
            ld = node.list_data
            if entering:
                cr()
                if ld["type"] == "bullet":
                    lit("<ul>")
                elif ld["start"] != 1:
                    lit('<ol start="%d">' % ld["start"])
                else:
                    lit("<ol>")
                cr()
            else:
                cr()
                lit("</ul>" if ld["type"] == "bullet" else "</ol>")
                cr()
        elif t == "item":
            if entering:
                lit("<li>")
            else:
                lit("</li>")
                cr()
        elif t == "code_block":
            cr()
            s = "<pre><code"
            words = node.info.split(None, 1) if node.info else []
            if words:
                s += ' class="language-' + escape_html(words[0]) + '"'
            lit(s + ">" + escape_html(node.literal or "") + "</code></pre>")
            cr()
        elif t == "html_block":
            cr()
            lit(node.literal)
            cr()
        elif t == "thematic_break":
            cr()
            lit("<hr />")
            cr()
    return "".join(parts)
