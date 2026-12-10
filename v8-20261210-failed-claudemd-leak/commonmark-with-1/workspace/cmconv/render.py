"""HTML renderer for the parsed tree."""
from .utils import escape_html, normalize_uri


def _alt_text(node):
    out = []
    # iterative pre-order walk over the children of ``node``
    cur = node.first_child
    stack = []
    while True:
        if cur is None:
            if not stack:
                break
            cur = stack.pop().next
            continue
        t = cur.type
        if t in ('text', 'code'):
            out.append(cur.literal)
        elif t in ('softbreak', 'linebreak'):
            out.append('\n')
        elif cur.first_child is not None and t != 'html_inline':
            stack.append(cur)
            cur = cur.first_child
            continue
        cur = cur.next
    return ''.join(out)


_LEAF_INLINE = ('text', 'softbreak', 'linebreak', 'code', 'html_inline', 'thematic_break')


def render(doc):
    """Render a document node to an HTML string (iterative; no recursion)."""
    out = []

    def cr():
        if out and not out[-1].endswith('\n'):
            out.append('\n')

    def open_(node):
        """Emit the opening markup; return the closing markup or None to skip children."""
        t = node.type
        if t == 'text':
            out.append(escape_html(node.literal))
        elif t == 'softbreak':
            out.append('\n')
        elif t == 'linebreak':
            out.append('<br />\n')
        elif t == 'code':
            out.append('<code>' + escape_html(node.literal) + '</code>')
        elif t == 'html_inline':
            out.append(node.literal)
        elif t == 'emph':
            out.append('<em>')
            return '</em>'
        elif t == 'strong':
            out.append('<strong>')
            return '</strong>'
        elif t == 'link':
            out.append('<a href="' + escape_html(normalize_uri(node.destination)) + '"')
            if node.title:
                out.append(' title="' + escape_html(node.title) + '"')
            out.append('>')
            return '</a>'
        elif t == 'image':
            out.append('<img src="' + escape_html(normalize_uri(node.destination))
                       + '" alt="' + escape_html(_alt_text(node)) + '"')
            if node.title:
                out.append(' title="' + escape_html(node.title) + '"')
            out.append(' />')
        elif t == 'paragraph':
            p = node.parent
            if p is not None and p.type == 'item' and p.parent.tight:
                return ''
            cr()
            out.append('<p>')
            return '</p>\n'
        elif t == 'heading':
            cr()
            out.append('<h%d>' % node.level)
            return '</h%d>\n' % node.level
        elif t == 'thematic_break':
            cr()
            out.append('<hr />\n')
        elif t == 'block_quote':
            cr()
            out.append('<blockquote>\n')
            return '\x00</blockquote>\n'
        elif t == 'list':
            cr()
            ld = node.list_data
            if ld.type == 'bullet':
                out.append('<ul>\n')
                return '\x00</ul>\n'
            out.append('<ol>\n' if ld.start == 1 else '<ol start="%d">\n' % ld.start)
            return '\x00</ol>\n'
        elif t == 'item':
            cr()
            out.append('<li>')
            return '</li>\n'
        elif t == 'code_block':
            cr()
            info = node.info.strip() if node.fenced else ''
            lang = info.split(None, 1)[0] if info else ''
            if lang:
                out.append('<pre><code class="language-%s">' % escape_html(lang))
            else:
                out.append('<pre><code>')
            out.append(escape_html(node.literal))
            out.append('</code></pre>\n')
        elif t == 'html_block':
            cr()
            out.append(node.literal + '\n')
        return None

    # stack entries: (node, closing markup) -- iterate children via ``cur``
    stack = []
    cur = doc.first_child
    while True:
        if cur is None:
            if not stack:
                break
            node, closing = stack.pop()
            if closing.startswith('\x00'):
                cr()
                closing = closing[1:]
            out.append(closing)
            cur = node.next
            continue
        closing = open_(cur)
        if closing is not None and cur.first_child is not None:
            stack.append((cur, closing))
            cur = cur.first_child
            continue
        if closing:
            if closing.startswith('\x00'):
                cr()
                closing = closing[1:]
            out.append(closing)
        cur = cur.next
    return ''.join(out)
