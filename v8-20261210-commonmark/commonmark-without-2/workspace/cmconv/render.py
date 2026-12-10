from .node import Node


def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))


_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
            ";/?:@&=+$,-_.!~*'()#")
_HEX = set("0123456789abcdefABCDEF")


def normalize_uri(s):
    out = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c in _SAFE:
            out.append(c)
        elif c == "%" and i + 2 < n + 0 and s[i + 1] in _HEX and s[i + 2] in _HEX:
            out.append(c)
        else:
            out.append("".join("%%%02X" % b for b in c.encode("utf-8", "replace")))
        i += 1
    return "".join(out)


def plain(node):
    out = []
    for c in node.children():
        t = c.type
        if t in ("text", "code", "html_inline"):
            out.append(c.literal if t != "html_inline" else "")
        elif t in ("softbreak", "linebreak"):
            out.append("\n")
        else:
            out.append(plain(c))
    return "".join(out)


def inlines(node):
    out = []
    for c in node.children():
        t = c.type
        if t == "text":
            out.append(esc(c.literal))
        elif t == "softbreak":
            out.append("\n")
        elif t == "linebreak":
            out.append("<br />\n")
        elif t == "code":
            out.append("<code>" + esc(c.literal) + "</code>")
        elif t == "html_inline":
            out.append(c.literal)
        elif t == "emph":
            out.append("<em>" + inlines(c) + "</em>")
        elif t == "strong":
            out.append("<strong>" + inlines(c) + "</strong>")
        elif t == "link":
            s = '<a href="' + esc(normalize_uri(c.dest)) + '"'
            if c.title:
                s += ' title="' + esc(c.title) + '"'
            out.append(s + ">" + inlines(c) + "</a>")
        elif t == "image":
            s = '<img src="' + esc(normalize_uri(c.dest)) + '" alt="' + esc(plain(c)) + '"'
            if c.title:
                s += ' title="' + esc(c.title) + '"'
            out.append(s + " />")
    return "".join(out)


def block(n, tight=False):
    t = n.type
    if t == "paragraph":
        return "<p>" + inlines(n) + "</p>\n"
    if t == "heading":
        return "<h%d>%s</h%d>\n" % (n.level, inlines(n), n.level)
    if t == "thematic_break":
        return "<hr />\n"
    if t == "block_quote":
        return "<blockquote>\n" + "".join(block(c) for c in n.children()) + "</blockquote>\n"
    if t == "code_block":
        cls = ""
        if n.info:
            word = n.info.split()[0] if n.info.split() else ""
            if word:
                cls = ' class="language-%s"' % esc(word)
        return "<pre><code%s>%s</code></pre>\n" % (cls, esc(n.literal))
    if t == "html_block":
        return n.literal + "\n"
    if t == "list":
        d = n.list_data
        if d["type"] == "bullet":
            o, c = "<ul>\n", "</ul>\n"
        else:
            o = "<ol>\n" if d["start"] == 1 else '<ol start="%d">\n' % d["start"]
            c = "</ol>\n"
        return o + "".join(item(i, n.tight) for i in n.children()) + c
    return ""


def item(n, tight):
    out = ["<li>"]
    first = True
    for c in n.children():
        if c.type == "paragraph" and tight:
            out.append(inlines(c))
            if c.next:
                out.append("\n")
        else:
            if first:
                out.append("\n")
            out.append(block(c))
        first = False
    out.append("</li>\n")
    return "".join(out)


def render(doc):
    return "".join(block(c) for c in doc.children())
