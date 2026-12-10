"""HTML renderer for the document tree (iterative, so deep nesting cannot overflow the stack)."""
from .util import escape_html, normalize_uri


class _Out:
    def __init__(self):
        self.parts = []
        self.last = '\n'

    def lit(self, s):
        if s:
            self.parts.append(s)
            self.last = s[-1]

    def cr(self):
        if self.last != '\n':
            self.lit('\n')


_LEAVES = frozenset(('text', 'softbreak', 'linebreak', 'code', 'html_inline', 'thematic_break',
                     'code_block', 'html_block'))


def _walk(root):
    """Yield (node, entering) events in document order."""
    node, entering = root, True
    while node is not None:
        yield node, entering
        if entering and node.first is not None:
            node = node.first
        elif entering:
            entering = False  # childless: emit the exit event right away
        elif node is root:
            break
        elif node.next is not None:
            node, entering = node.next, True
        else:
            node, entering = node.parent, False


def _plain(node):
    out = []
    for c, entering in _walk(node):
        if c is node or not entering:
            continue
        t = c.type
        if t in ('text', 'code', 'html_inline'):
            out.append(c.literal)
        elif t in ('softbreak', 'linebreak'):
            out.append('\n')
    return ''.join(out)


def _tight(node):
    """True if ``node`` is a paragraph directly inside an item of a tight list."""
    p = node.parent
    return p is not None and p.type == 'item' and p.parent.list_data.tight


def render_html(doc):
    """Render a parsed document tree to an HTML string."""
    out = _Out()
    lit, cr = out.lit, out.cr
    skip = None  # image node whose children were already rendered as alt text
    for node, entering in _walk(doc):
        if skip is not None:
            if node is skip and not entering:
                skip = None
            else:
                continue
        t = node.type
        if not entering and t in _LEAVES:
            continue
        if t == 'text':
            lit(escape_html(node.literal))
        elif t == 'softbreak':
            lit('\n')
        elif t == 'linebreak':
            lit('<br />\n')
        elif t == 'code':
            lit('<code>' + escape_html(node.literal) + '</code>')
        elif t == 'html_inline':
            lit(node.literal)
        elif t in ('emph', 'strong'):
            tag = 'em' if t == 'emph' else 'strong'
            lit(('<' if entering else '</') + tag + '>')
        elif t == 'link':
            if entering:
                s = '<a href="' + escape_html(normalize_uri(node.destination)) + '"'
                if node.title:
                    s += ' title="' + escape_html(node.title) + '"'
                lit(s + '>')
            else:
                lit('</a>')
        elif t == 'image':
            if entering:
                s = '<img src="' + escape_html(normalize_uri(node.destination)) + '" alt="' + \
                    escape_html(_plain(node)) + '"'
                if node.title:
                    s += ' title="' + escape_html(node.title) + '"'
                lit(s + ' />')
                skip = node
        elif t == 'paragraph':
            if not _tight(node):
                if entering:
                    cr()
                    lit('<p>')
                else:
                    lit('</p>')
                    cr()
        elif t == 'heading':
            tag = 'h%d' % node.level
            if entering:
                cr()
                lit('<' + tag + '>')
            else:
                lit('</' + tag + '>')
                cr()
        elif t == 'thematic_break':
            cr()
            lit('<hr />')
            cr()
        elif t == 'block_quote':
            if entering:
                cr()
                lit('<blockquote>')
                cr()
            else:
                cr()
                lit('</blockquote>')
                cr()
        elif t == 'list':
            ld = node.list_data
            tag = 'ul' if ld.type == 'bullet' else 'ol'
            if entering:
                cr()
                if tag == 'ol' and ld.start != 1:
                    lit('<ol start="%d">' % ld.start)
                else:
                    lit('<' + tag + '>')
                cr()
            else:
                cr()
                lit('</' + tag + '>')
                cr()
        elif t == 'item':
            if entering:
                lit('<li>')
            else:
                lit('</li>')
                cr()
        elif t == 'code_block':
            cr()
            words = node.info.split()
            if node.is_fenced and words:
                lit('<pre><code class="language-' + escape_html(words[0]) + '">')
            else:
                lit('<pre><code>')
            lit(escape_html(node.literal))
            lit('</code></pre>')
            cr()
        elif t == 'html_block':
            cr()
            lit(node.literal)
            cr()
    return ''.join(out.parts)
