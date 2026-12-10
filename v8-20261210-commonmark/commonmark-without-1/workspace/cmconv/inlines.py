"""Inline parsing and helpers for CommonMark."""
import re
import unicodedata
from html.entities import html5

ESCAPABLE = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
WS = " \t\n\f\r"

_ENTITY_RE = re.compile(r'&(?:#[xX]([0-9a-fA-F]{1,6})|#([0-9]{1,7})|([A-Za-z][A-Za-z0-9]{0,31}));')
_UNESC_RE = re.compile(r'\\([!"#$%&\'()*+,\-./:;<=>?@\[\\\]^_`{|}~])|' + _ENTITY_RE.pattern)


def _entity_repl(m):
    if m.group(1) is not None or m.group(2) is not None:
        cp = int(m.group(1), 16) if m.group(1) is not None else int(m.group(2))
        if cp == 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
            cp = 0xFFFD
        return chr(cp)
    name = m.group(3)
    v = html5.get(name + ';')
    return v if v is not None else m.group(0)


def unescape_string(s):
    if '\\' not in s and '&' not in s:
        return s

    def repl(m):
        if m.group(1) is not None:
            return m.group(1)
        return _entity_repl(_ENTITY_RE.match(m.group(0)))
    return _UNESC_RE.sub(repl, s)


def escape_html(s):
    return (s.replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789;/?:@&=+$,-_.!~*'()#")
_HEX = set("0123456789abcdefABCDEF")


def encode_url(u):
    out = []
    n = len(u)
    i = 0
    while i < n:
        c = u[i]
        if c in _SAFE:
            out.append(c)
        elif c == '%' and i + 2 < n + 0 and u[i + 1] in _HEX and u[i + 2] in _HEX:
            out.append(c)
        else:
            for b in c.encode('utf-8', 'replace'):
                out.append('%%%02X' % b)
        i += 1
    return ''.join(out)


def normalize_label(s):
    return re.sub(r'[ \t\n\f\r]+', ' ', s.strip(WS)).casefold()


TAGNAME = r'[A-Za-z][A-Za-z0-9-]*'
ATTR = (r'(?:[ \t\n\f\r]+[A-Za-z_:][A-Za-z0-9_.:-]*(?:[ \t\n\f\r]*=[ \t\n\f\r]*'
        r'(?:[^ \t\n\f\r"\'=<>`]+|\'[^\']*\'|"[^"]*"))?)')
OPENTAG = '<' + TAGNAME + ATTR + r'*[ \t\n\f\r]*/?>'
CLOSETAG = '</' + TAGNAME + r'[ \t\n\f\r]*>'
HTML_INLINE_RE = re.compile(
    '(?:' + OPENTAG + '|' + CLOSETAG + r'|<!--(?:>|->|[\s\S]*?-->)|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)')
AUTOLINK_RE = re.compile(r'<([A-Za-z][A-Za-z0-9+.\-]{1,31}:[^\x00-\x20<>]*)>')
EMAIL_RE = re.compile(
    r"<([A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*)>")
LABEL_RE = re.compile(r'\[(?:[^\\\[\]]|\\.){0,1000}\]', re.S)
PLAIN_RE = re.compile(r'[^\n\\`*_\[\]!<&]+')
TICKS_RE = re.compile(r'`+')


def is_punct(c):
    if c in ESCAPABLE:
        return True
    cat = unicodedata.category(c)
    return cat[0] in 'PS'


def is_ws(c):
    return c in '\t\n\f\r' or unicodedata.category(c) == 'Zs'


def parse_dest(s, pos):
    """Return (dest_raw_unescaped, newpos) or None. Empty allowed."""
    n = len(s)
    if pos < n and s[pos] == '<':
        i = pos + 1
        while i < n:
            c = s[i]
            if c == '\\' and i + 1 < n and s[i + 1] in ESCAPABLE:
                i += 2
                continue
            if c == '\n' or c == '<':
                return None
            if c == '>':
                return unescape_string(s[pos + 1:i]), i + 1
            i += 1
        return None
    i = pos
    depth = 0
    while i < n:
        c = s[i]
        if c == '\\' and i + 1 < n and s[i + 1] in ESCAPABLE:
            i += 2
            continue
        if c == '(':
            depth += 1
        elif c == ')':
            if depth < 1:
                break
            depth -= 1
        elif c <= ' ' or c == '\x7f':
            break
        i += 1
    if depth != 0:
        return None
    return unescape_string(s[pos:i]), i


def parse_title(s, pos):
    n = len(s)
    if pos >= n:
        return None
    o = s[pos]
    if o == '"':
        cl = '"'
    elif o == "'":
        cl = "'"
    elif o == '(':
        cl = ')'
    else:
        return None
    i = pos + 1
    while i < n:
        c = s[i]
        if c == '\\' and i + 1 < n and s[i + 1] in ESCAPABLE:
            i += 2
            continue
        if c == cl:
            return unescape_string(s[pos + 1:i]), i + 1
        if o == '(' and c == '(':
            return None
        i += 1
    return None


def spnl(s, pos):
    n = len(s)
    while pos < n and s[pos] in ' \t':
        pos += 1
    if pos < n and s[pos] == '\n':
        pos += 1
        while pos < n and s[pos] in ' \t':
            pos += 1
    return pos


def parse_reference(s):
    """Parse a link reference definition at start of s.
    Returns (consumed, label, dest, title) or None."""
    m = LABEL_RE.match(s)
    if not m or m.end() > 1001:
        return None
    label = s[1:m.end() - 1]
    if not label.strip(WS):
        return None
    pos = m.end()
    if pos >= len(s) or s[pos] != ':':
        return None
    pos = spnl(s, pos + 1)
    r = parse_dest(s, pos)
    if r is None:
        return None
    dest, pos = r
    if not dest and s[pos - 1:pos] != '>':
        return None
    n = len(s)
    before = pos
    p2 = spnl(s, pos)
    title = None
    if p2 != before:
        t = parse_title(s, p2)
        if t:
            title, p3 = t
            # must be followed by only spaces to end of line
            q = p3
            while q < n and s[q] in ' \t':
                q += 1
            if q >= n or s[q] == '\n':
                return (min(n, q + 1), label, dest, title)
            title = None
    q = before
    while q < n and s[q] in ' \t':
        q += 1
    if q >= n or s[q] == '\n':
        return (min(n, q + 1), label, dest, None)
    return None


class Inl:
    __slots__ = ('t', 's', 'kids', 'dest', 'title')

    def __init__(self, t, s='', kids=None, dest=None, title=None):
        self.t = t
        self.s = s
        self.kids = kids
        self.dest = dest
        self.title = title


class Delim:
    __slots__ = ('char', 'count', 'orig', 'can_open', 'can_close')

    def __init__(self, char, count, can_open, can_close):
        self.char = char
        self.count = count
        self.orig = count
        self.can_open = can_open
        self.can_close = can_close


class Bracket:
    __slots__ = ('index', 'image', 'pos', 'active', 'bracket_after')

    def __init__(self, index, image, pos):
        self.index = index
        self.image = image
        self.pos = pos
        self.active = True
        self.bracket_after = False


def process_emphasis(L):
    bottoms = {}
    i = 0
    while i < len(L):
        d = L[i]
        if not isinstance(d, Delim) or not d.can_close or d.count == 0:
            i += 1
            continue
        key = (d.char, d.can_open, d.orig % 3)
        bottom = bottoms.get(key, -1)
        j = i - 1
        found = -1
        while j > bottom:
            o = L[j]
            if isinstance(o, Delim) and o.char == d.char and o.can_open and o.count > 0:
                odd = ((d.can_open or o.can_close) and (o.orig + d.orig) % 3 == 0
                       and not (o.orig % 3 == 0 and d.orig % 3 == 0))
                if not odd:
                    found = j
                    break
            j -= 1
        if found < 0:
            bottoms[key] = i - 1
            i += 1
            continue
        o = L[found]
        use = 2 if (o.count >= 2 and d.count >= 2) else 1
        o.count -= use
        d.count -= use
        node = Inl('strong' if use == 2 else 'emph', kids=L[found + 1:i])
        L[found + 1:i] = [node]
        i = found + 2
        if o.count == 0:
            del L[found]
            i -= 1
        if d.count == 0:
            del L[i]
    return L


class InlineParser:
    def __init__(self, refmap):
        self.refmap = refmap

    def parse(self, s):
        s = s.strip(WS)
        n = len(s)
        items = []
        brackets = []
        buf = []
        pos = 0

        def flush():
            if buf:
                items.append(Inl('text', ''.join(buf)))
                del buf[:]

        while pos < n:
            c = s[pos]
            if c == '\n':
                t = ''.join(buf)
                stripped = t.rstrip(' ')
                hard = len(t) - len(stripped) >= 2
                del buf[:]
                if stripped:
                    buf.append(stripped)
                flush()
                items.append(Inl('linebreak' if hard else 'softbreak'))
                pos += 1
                while pos < n and s[pos] == ' ':
                    pos += 1
            elif c == '\\':
                if pos + 1 < n and s[pos + 1] == '\n':
                    flush()
                    items.append(Inl('linebreak'))
                    pos += 2
                    while pos < n and s[pos] == ' ':
                        pos += 1
                elif pos + 1 < n and s[pos + 1] in ESCAPABLE:
                    buf.append(s[pos + 1])
                    pos += 2
                else:
                    buf.append('\\')
                    pos += 1
            elif c == '`':
                m = TICKS_RE.match(s, pos)
                run = m.group(0)
                k = m.end()
                end = -1
                while True:
                    m2 = TICKS_RE.search(s, k)
                    if not m2:
                        break
                    if len(m2.group(0)) == len(run):
                        end = m2.start()
                        break
                    k = m2.end()
                if end < 0:
                    buf.append(run)
                    pos = m.end()
                else:
                    content = s[m.end():end].replace('\n', ' ')
                    if (len(content) >= 2 and content[0] == ' ' and content[-1] == ' '
                            and content.strip(' ') != ''):
                        content = content[1:-1]
                    flush()
                    items.append(Inl('code', content))
                    pos = end + len(run)
            elif c == '*' or c == '_':
                start = pos
                while pos < n and s[pos] == c:
                    pos += 1
                before = s[start - 1] if start > 0 else '\n'
                after = s[pos] if pos < n else '\n'
                aws, bws = is_ws(after), is_ws(before)
                ap, bp = is_punct(after), is_punct(before)
                left = not aws and (not ap or bws or bp)
                right = not bws and (not bp or aws or ap)
                if c == '*':
                    co, cc = left, right
                else:
                    co = left and (not right or bp)
                    cc = right and (not left or ap)
                flush()
                items.append(Delim(c, pos - start, co, cc))
            elif c == '[':
                flush()
                if brackets:
                    brackets[-1].bracket_after = True
                items.append(Inl('text', '['))
                brackets.append(Bracket(len(items) - 1, False, pos + 1))
                pos += 1
            elif c == '!' and pos + 1 < n and s[pos + 1] == '[':
                flush()
                if brackets:
                    brackets[-1].bracket_after = True
                items.append(Inl('text', '!['))
                brackets.append(Bracket(len(items) - 1, True, pos + 2))
                pos += 2
            elif c == ']':
                startpos = pos
                pos += 1
                if not brackets:
                    buf.append(']')
                    continue
                op = brackets[-1]
                if not op.active:
                    brackets.pop()
                    buf.append(']')
                    continue
                flush()
                dest = title = None
                matched = False
                # inline link
                if pos < n and s[pos] == '(':
                    p = spnl(s, pos + 1)
                    r = parse_dest(s, p)
                    if r is not None:
                        d, p = r
                        before = p
                        p = spnl(s, p)
                        t = None
                        if p != before:
                            t = parse_title(s, p)
                            if t:
                                p = t[1]
                        p = spnl(s, p)
                        if p < n and s[p] == ')':
                            matched = True
                            dest = d
                            title = t[0] if t else None
                            pos = p + 1
                if not matched:
                    save = pos
                    reflabel = None
                    m = LABEL_RE.match(s, pos) if pos < n and s[pos] == '[' else None
                    ln = (m.end() - m.start()) if (m and m.end() - m.start() <= 1001) else 0
                    if ln > 2:
                        reflabel = s[pos:pos + ln][1:-1]
                    elif not op.bracket_after:
                        reflabel = s[op.pos:startpos]
                    if ln == 0:
                        pos = save
                    else:
                        pos = save + ln
                    ref = self.refmap.get(normalize_label(reflabel)) if reflabel and reflabel.strip(WS) else None
                    if ref is not None:
                        matched = True
                        dest, title = ref
                    else:
                        pos = save
                if matched:
                    sub = items[op.index + 1:]
                    del items[op.index:]
                    sub = process_emphasis(sub)
                    items.append(Inl('image' if op.image else 'link', kids=sub, dest=dest, title=title))
                    brackets.pop()
                    if not op.image:
                        for b in brackets:
                            if not b.image:
                                b.active = False
                else:
                    brackets.pop()
                    buf.append(']')
            elif c == '<':
                m = AUTOLINK_RE.match(s, pos)
                if m:
                    flush()
                    items.append(Inl('link', kids=[Inl('text', m.group(1))], dest=m.group(1), title=None))
                    pos = m.end()
                    continue
                m = EMAIL_RE.match(s, pos)
                if m:
                    flush()
                    items.append(Inl('link', kids=[Inl('text', m.group(1))],
                                     dest='mailto:' + m.group(1), title=None))
                    pos = m.end()
                    continue
                m = HTML_INLINE_RE.match(s, pos)
                if m:
                    flush()
                    items.append(Inl('html', m.group(0)))
                    pos = m.end()
                    continue
                buf.append('<')
                pos += 1
            elif c == '&':
                m = _ENTITY_RE.match(s, pos)
                if m:
                    buf.append(_entity_repl(m))
                    pos = m.end()
                else:
                    buf.append('&')
                    pos += 1
            elif c == '!':
                buf.append('!')
                pos += 1
            else:
                m = PLAIN_RE.match(s, pos)
                buf.append(m.group(0))
                pos = m.end()
        flush()
        return process_emphasis(items)


def plain_text(nodes):
    out = []
    for x in nodes:
        if isinstance(x, Delim):
            out.append(x.char * x.count)
        elif x.t in ('text', 'code'):
            out.append(x.s)
        elif x.t in ('softbreak', 'linebreak'):
            out.append('\n')
        elif x.t == 'html':
            pass
        else:
            out.append(plain_text(x.kids))
    return ''.join(out)


def render_inlines(nodes):
    out = []
    for x in nodes:
        if isinstance(x, Delim):
            out.append(x.char * x.count)
            continue
        t = x.t
        if t == 'text':
            out.append(escape_html(x.s))
        elif t == 'softbreak':
            out.append('\n')
        elif t == 'linebreak':
            out.append('<br />\n')
        elif t == 'code':
            out.append('<code>' + escape_html(x.s) + '</code>')
        elif t == 'html':
            out.append(x.s)
        elif t == 'emph':
            out.append('<em>' + render_inlines(x.kids) + '</em>')
        elif t == 'strong':
            out.append('<strong>' + render_inlines(x.kids) + '</strong>')
        elif t == 'link':
            a = '<a href="' + escape_html(encode_url(x.dest)) + '"'
            if x.title is not None:
                a += ' title="' + escape_html(x.title) + '"'
            out.append(a + '>' + render_inlines(x.kids) + '</a>')
        elif t == 'image':
            a = '<img src="' + escape_html(encode_url(x.dest)) + '" alt="' + escape_html(plain_text(x.kids)) + '"'
            if x.title is not None:
                a += ' title="' + escape_html(x.title) + '"'
            out.append(a + ' />')
    return ''.join(out)
