"""Inline parsing and rendering."""
import re
import html.entities
import unicodedata
from bisect import bisect_left

ASCII_PUNCT = set('!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~')
_ENT = r'&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});'
ENT_RE = re.compile(_ENT)
UNESC_RE = re.compile(r'\\([!-/:-@\[-`{-~])|(' + _ENT + ')')


def decode_entity(e):
    if e[1] == '#':
        n = int(e[3:-1], 16) if e[2] in 'xX' else int(e[2:-1])
        if n == 0 or n > 0x10FFFF or 0xD800 <= n <= 0xDFFF:
            return '\ufffd'
        return chr(n)
    return html.entities.html5.get(e[1:])


def _unesc_sub(m):
    if m.group(1):
        return m.group(1)
    r = decode_entity(m.group(2))
    return m.group(2) if r is None else r


def unescape_string(s):
    if '\\' not in s and '&' not in s:
        return s
    return UNESC_RE.sub(_unesc_sub, s)


def is_punct(c):
    if c < '\x80':
        return c in ASCII_PUNCT
    return unicodedata.category(c)[0] in 'PS'


def is_ws(c):
    return c in '\t\n\f\r ' or (c >= '\x80' and unicodedata.category(c) == 'Zs')


def esc(s):
    if '&' in s:
        s = s.replace('&', '&amp;')
    if '<' in s:
        s = s.replace('<', '&lt;')
    if '>' in s:
        s = s.replace('>', '&gt;')
    if '"' in s:
        s = s.replace('"', '&quot;')
    return s


_SAFE = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
            ";/?:@&=+$,-_.!~*'()#")
_HEX = set('0123456789abcdefABCDEF')


def normalize_uri(s):
    out = []
    n = len(s)
    i = 0
    while i < n:
        c = s[i]
        if c in _SAFE:
            out.append(c)
        elif c == '%' and i + 2 < n + 0 and s[i + 1] in _HEX and s[i + 2] in _HEX:
            out.append(c)
        else:
            out.append(''.join('%%%02X' % b for b in c.encode('utf-8', 'replace')))
        i += 1
    return ''.join(out)


def normalize_label(s):
    return ' '.join(s.strip(' \t\n\r').split()).casefold() if s.strip() else ''


# ---------------------------------------------------------------- patterns
RE_LABEL = re.compile(r'\[(?:[^\\\[\]]|\\.){0,1000}\]', re.S)
RE_DEST_BRACE = re.compile(r'<(?:[^<>\n\\\x00]|\\.)*>', re.S)
RE_TITLE = re.compile(r'"(?:\\.|[^"\\\x00])*"|\'(?:\\.|[^\'\\\x00])*\'|\((?:\\.|[^()\\\x00])*\)', re.S)
RE_SPNL = re.compile(r'[ \t]*(?:\n[ \t]*)?')
RE_EOL = re.compile(r' *(?:\n|$)')
RE_TICKS = re.compile(r'`+')
RE_EMAIL = re.compile(r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")
RE_AUTOLINK = re.compile(r'<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>')
_WS = r'[ \t\r\n\f\v]'
_ATTR = _WS + r'+[a-zA-Z_:][a-zA-Z0-9:._-]*(?:' + _WS + r'*=' + _WS + r'*(?:[^"\'=<>`\x00-\x20]+|\'[^\']*\'|"[^"]*"))?'
OPEN_TAG = r'<[A-Za-z][A-Za-z0-9-]*(?:' + _ATTR + r')*' + _WS + r'*/?>'
CLOSE_TAG = r'</[A-Za-z][A-Za-z0-9-]*' + _WS + r'*>'
RE_HTML_TAG = re.compile(
    '(?:' + OPEN_TAG + '|' + CLOSE_TAG + r'|<!-->|<!--->|<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)')
RE_MAIN = re.compile(r'[^\n`\[\]\\!<&*_]+')
RE_SPACES = re.compile(r' *')


class N:
    __slots__ = ('t', 'lit', 'parent', 'first', 'last', 'prev', 'next', 'dest', 'title')

    def __init__(self, t, lit=''):
        self.t = t
        self.lit = lit
        self.parent = self.first = self.last = self.prev = self.next = None
        self.dest = self.title = None

    def append(self, c):
        c.unlink()
        c.parent = self
        if self.last:
            self.last.next = c
            c.prev = self.last
        else:
            self.first = c
        self.last = c

    def unlink(self):
        if self.prev:
            self.prev.next = self.next
        elif self.parent:
            self.parent.first = self.next
        if self.next:
            self.next.prev = self.prev
        elif self.parent:
            self.parent.last = self.prev
        self.parent = self.prev = self.next = None

    def insert_after(self, s):
        s.unlink()
        s.next = self.next
        if self.next:
            self.next.prev = s
        elif self.parent:
            self.parent.last = s
        s.prev = self
        self.next = s
        s.parent = self.parent


class D:
    __slots__ = ('cc', 'n', 'orig', 'node', 'prev', 'next', 'can_open', 'can_close')


class Br:
    __slots__ = ('node', 'prev', 'pdelim', 'index', 'image', 'active', 'after')


_ticks_cache = {}


class InlineParser:
    def __init__(self, refmap):
        self.refmap = refmap

    # ---- reference definitions (used by block parser)
    def parse_reference(self, s, refmap):
        self.s = s
        self.pos = 0
        m = RE_LABEL.match(s)
        if not m:
            return 0
        label = m.group(0)
        if len(label) > 1001:
            return 0
        self.pos = m.end()
        if self.peek() != ':':
            return 0
        self.pos += 1
        self.spnl()
        dest = self.parse_dest()
        if dest is None:
            return 0
        if dest == '' and not (s[self.pos - 1] == '>'):
            return 0
        before = self.pos
        self.spnl()
        title = None
        if self.pos != before:
            title = self.parse_title()
            if title is None:
                self.pos = before
        at_end = True
        if not RE_EOL.match(s, self.pos):
            if title is None:
                at_end = False
            else:
                title = None
                self.pos = before
                at_end = RE_EOL.match(s, self.pos) is not None
        if not at_end:
            return 0
        m = RE_EOL.match(s, self.pos)
        self.pos = m.end()
        norm = normalize_label(label[1:-1])
        if not norm:
            return 0
        if norm not in refmap:
            refmap[norm] = (dest, title)
        return self.pos

    def peek(self):
        return self.s[self.pos] if self.pos < len(self.s) else ''

    def spnl(self):
        self.pos = RE_SPNL.match(self.s, self.pos).end()
        return True

    def parse_dest(self):
        s = self.s
        m = RE_DEST_BRACE.match(s, self.pos)
        if m:
            self.pos = m.end()
            return unescape_string(m.group(0)[1:-1])
        if self.peek() == '<':
            return None
        start = self.pos
        depth = 0
        n = len(s)
        p = start
        while p < n:
            c = s[p]
            if c == '\\' and p + 1 < n and s[p + 1] in ASCII_PUNCT:
                p += 2
            elif c == '(':
                depth += 1
                p += 1
            elif c == ')':
                if depth < 1:
                    break
                depth -= 1
                p += 1
            elif c in ' \t\n\r\f\v' or ord(c) < 0x20 or c == '\x7f':
                break
            else:
                p += 1
        if p == start and not (p < n and s[p] == ')'):
            return None
        if depth != 0:
            return None
        self.pos = p
        return unescape_string(s[start:p])

    def parse_title(self):
        m = RE_TITLE.match(self.s, self.pos)
        if not m:
            return None
        self.pos = m.end()
        return unescape_string(m.group(0)[1:-1])

    # ---- inline parsing
    def parse(self, text, root):
        self.s = text
        self.pos = 0
        self.root = root
        self.delims = None
        self.brackets = None
        self.ticks = None
        s = text
        n = len(s)
        while self.pos < n:
            c = s[self.pos]
            if c == '\n':
                self.newline()
            elif c == '\\':
                self.backslash()
            elif c == '`':
                self.backticks()
            elif c == '*' or c == '_':
                self.delim(c)
            elif c == '[':
                self.root.append(N('text', '['))
                self.add_bracket(self.root.last, self.pos + 1, False)
                self.pos += 1
            elif c == '!':
                if s.startswith('![', self.pos):
                    self.root.append(N('text', '!['))
                    self.add_bracket(self.root.last, self.pos + 2, True)
                    self.pos += 2
                else:
                    self.root.append(N('text', '!'))
                    self.pos += 1
            elif c == ']':
                self.close_bracket()
            elif c == '<':
                self.angle()
            elif c == '&':
                self.entity()
            else:
                m = RE_MAIN.match(s, self.pos)
                self.root.append(N('text', m.group(0)))
                self.pos = m.end()
        self.process_emphasis(None)

    def newline(self):
        s = self.s
        self.pos += 1
        last = self.root.last
        hard = False
        if last is not None and last.t == 'text' and last.lit.endswith(' '):
            hard = last.lit.endswith('  ')
            last.lit = last.lit.rstrip(' ')
        self.root.append(N('linebreak' if hard else 'softbreak'))
        self.pos = RE_SPACES.match(s, self.pos).end()

    def backslash(self):
        s = self.s
        self.pos += 1
        c = s[self.pos] if self.pos < len(s) else ''
        if c == '\n':
            self.root.append(N('linebreak'))
            self.pos += 1
            self.pos = RE_SPACES.match(s, self.pos).end()
        elif c and c in ASCII_PUNCT:
            self.root.append(N('text', c))
            self.pos += 1
        else:
            self.root.append(N('text', '\\'))

    def backticks(self):
        s = self.s
        m = RE_TICKS.match(s, self.pos)
        run = m.group(0)
        L = len(run)
        after = m.end()
        if self.ticks is None:
            d = {}
            for mm in RE_TICKS.finditer(s):
                d.setdefault(len(mm.group(0)), []).append((mm.start(), mm.end()))
            self.ticks = d
        lst = self.ticks.get(L, [])
        i = bisect_left(lst, (after, 0))
        if i < len(lst):
            st, en = lst[i]
            content = s[after:st].replace('\n', ' ')
            if len(content) >= 2 and content[0] == ' ' and content[-1] == ' ' and content.strip(' '):
                content = content[1:-1]
            self.root.append(N('code', content))
            self.pos = en
        else:
            self.root.append(N('text', run))
            self.pos = after

    def delim(self, c):
        s = self.s
        start = self.pos
        p = start
        n = len(s)
        while p < n and s[p] == c:
            p += 1
        cnt = p - start
        before = s[start - 1] if start > 0 else '\n'
        after = s[p] if p < n else '\n'
        a_ws = is_ws(after)
        a_p = is_punct(after)
        b_ws = is_ws(before)
        b_p = is_punct(before)
        left = (not a_ws) and (not a_p or b_ws or b_p)
        right = (not b_ws) and (not b_p or a_ws or a_p)
        if c == '_':
            can_open = left and (not right or b_p)
            can_close = right and (not left or a_p)
        else:
            can_open, can_close = left, right
        self.pos = p
        node = N('text', s[start:p])
        self.root.append(node)
        if can_open or can_close:
            d = D()
            d.cc = c
            d.n = d.orig = cnt
            d.node = node
            d.prev = self.delims
            d.next = None
            d.can_open = can_open
            d.can_close = can_close
            if self.delims:
                self.delims.next = d
            self.delims = d

    def add_bracket(self, node, index, image):
        if self.brackets:
            self.brackets.after = True
        b = Br()
        b.node = node
        b.prev = self.brackets
        b.pdelim = self.delims
        b.index = index
        b.image = image
        b.active = True
        b.after = False
        self.brackets = b

    def angle(self):
        s = self.s
        m = RE_EMAIL.match(s, self.pos)
        if m:
            node = N('link')
            node.dest = 'mailto:' + m.group(1)
            node.title = ''
            node.append(N('text', m.group(1)))
            self.root.append(node)
            self.pos = m.end()
            return
        m = RE_AUTOLINK.match(s, self.pos)
        if m:
            node = N('link')
            node.dest = m.group(1)
            node.title = ''
            node.append(N('text', m.group(1)))
            self.root.append(node)
            self.pos = m.end()
            return
        m = RE_HTML_TAG.match(s, self.pos)
        if m:
            self.root.append(N('html', m.group(0)))
            self.pos = m.end()
            return
        self.root.append(N('text', '<'))
        self.pos += 1

    def entity(self):
        m = ENT_RE.match(self.s, self.pos)
        if m:
            r = decode_entity(m.group(0))
            if r is not None:
                self.root.append(N('text', r))
                self.pos = m.end()
                return
        self.root.append(N('text', '&'))
        self.pos += 1

    def close_bracket(self):
        s = self.s
        startpos = self.pos
        self.pos += 1
        opener = self.brackets
        if opener is None:
            self.root.append(N('text', ']'))
            return
        if not opener.active:
            self.root.append(N('text', ']'))
            self.brackets = opener.prev
            return
        is_image = opener.image
        savepos = self.pos
        matched = False
        dest = title = None
        if self.peek() == '(':
            self.pos += 1
            self.spnl()
            dest = self.parse_dest()
            if dest is not None:
                self.spnl()
                title = None
                if self.pos > 0 and s[self.pos - 1] in ' \t\n\r\f\v':
                    t = self.parse_title()
                    title = t
                self.spnl()
                if self.peek() == ')':
                    self.pos += 1
                    matched = True
            if not matched:
                self.pos = savepos
        if not matched:
            beforelabel = self.pos
            m = RE_LABEL.match(s, self.pos)
            n = 0
            if m and len(m.group(0)) <= 1001:
                n = len(m.group(0))
                self.pos = m.end()
            reflabel = None
            if n > 2:
                reflabel = s[beforelabel + 1:beforelabel + n - 1]
            elif not opener.after:
                reflabel = s[opener.index:startpos]
            if n == 0:
                self.pos = savepos
            if reflabel:
                ref = self.refmap.get(normalize_label(reflabel))
                if ref:
                    dest, title = ref
                    matched = True
        if matched:
            node = N('image' if is_image else 'link')
            node.dest = dest
            node.title = title or ''
            tmp = opener.node.next
            while tmp:
                nxt = tmp.next
                tmp.unlink()
                node.append(tmp)
                tmp = nxt
            self.root.append(node)
            self.process_emphasis(opener.pdelim)
            self.brackets = opener.prev
            opener.node.unlink()
            if not is_image:
                o = self.brackets
                while o:
                    if not o.image:
                        o.active = False
                    o = o.prev
        else:
            self.brackets = opener.prev
            self.pos = savepos
            self.root.append(N('text', ']'))

    # ---- emphasis
    def remove_delim(self, d):
        if d.prev:
            d.prev.next = d.next
        if d.next is None:
            self.delims = d.prev
        else:
            d.next.prev = d.prev

    def process_emphasis(self, bottom):
        ob = {}
        closer = self.delims
        while closer is not None and closer.prev is not bottom:
            closer = closer.prev
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.cc, closer.can_open, closer.orig % 3)
            lim = ob.get(key, bottom)
            opener = closer.prev
            found = False
            while opener is not None and opener is not bottom and opener is not lim:
                odd = ((closer.can_open or opener.can_close) and closer.orig % 3 != 0
                       and (opener.orig + closer.orig) % 3 == 0)
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.prev
            old = closer
            if found:
                use = 2 if closer.n >= 2 and opener.n >= 2 else 1
                oi = opener.node
                ci = closer.node
                opener.n -= use
                closer.n -= use
                oi.lit = oi.lit[:-use]
                ci.lit = ci.lit[:-use]
                emph = N('emph' if use == 1 else 'strong')
                tmp = oi.next
                while tmp is not None and tmp is not ci:
                    nxt = tmp.next
                    emph.append(tmp)
                    tmp = nxt
                oi.insert_after(emph)
                if opener.next is not closer:
                    opener.next = closer
                    closer.prev = opener
                if opener.n == 0:
                    oi.unlink()
                    self.remove_delim(opener)
                if closer.n == 0:
                    ci.unlink()
                    nxt = closer.next
                    self.remove_delim(closer)
                    closer = nxt
            else:
                closer = closer.next
                ob[key] = old.prev
                if not old.can_open:
                    self.remove_delim(old)
        while self.delims is not None and self.delims is not bottom:
            self.remove_delim(self.delims)


# ---------------------------------------------------------------- render
def render_inline(node, out, alt=False):
    c = node.first
    while c is not None:
        t = c.t
        if t == 'text':
            out.append(esc(c.lit))
        elif t == 'softbreak':
            out.append('\n')
        elif t == 'linebreak':
            out.append('\n' if alt else '<br />\n')
        elif t == 'code':
            out.append(esc(c.lit) if alt else '<code>' + esc(c.lit) + '</code>')
        elif t == 'html':
            if not alt:
                out.append(c.lit)
        elif t == 'emph':
            if not alt:
                out.append('<em>')
            render_inline(c, out, alt)
            if not alt:
                out.append('</em>')
        elif t == 'strong':
            if not alt:
                out.append('<strong>')
            render_inline(c, out, alt)
            if not alt:
                out.append('</strong>')
        elif t == 'link':
            if alt:
                render_inline(c, out, True)
            else:
                out.append('<a href="' + esc(normalize_uri(c.dest)) + '"')
                if c.title:
                    out.append(' title="' + esc(c.title) + '"')
                out.append('>')
                render_inline(c, out)
                out.append('</a>')
        elif t == 'image':
            if alt:
                render_inline(c, out, True)
            else:
                out.append('<img src="' + esc(normalize_uri(c.dest)) + '" alt="')
                render_inline(c, out, True)
                out.append('"')
                if c.title:
                    out.append(' title="' + esc(c.title) + '"')
                out.append(' />')
        c = c.next
