"""Inline parser: emphasis, links, code spans, autolinks, raw HTML, ..."""
import bisect
import re
import unicodedata

from .node import Node
from .utils import (ENTITY_RE, ESCAPABLE, decode_entity, normalize_label,
                    unescape_string)

WS = r'[ \t\n\x0b\x0c\r]'
_TAGNAME = r'[A-Za-z][A-Za-z0-9-]*'
_ATTRNAME = r'[a-zA-Z_:][a-zA-Z0-9:._-]*'
_ATTRVAL = r'(?:[^"\'=<>`\x00-\x20]+|\'[^\']*\'|"[^"]*")'
_ATTR = r'(?:' + WS + r'+' + _ATTRNAME + r'(?:' + WS + r'*=' + WS + r'*' + _ATTRVAL + r')?)'
OPEN_TAG = r'<' + _TAGNAME + _ATTR + r'*' + WS + r'*/?>'
CLOSE_TAG = r'</' + _TAGNAME + WS + r'*>'
RE_HTML_TAG = re.compile(
    '(?:' + OPEN_TAG + '|' + CLOSE_TAG + r'|<!-->|<!--->|<!--[\s\S]*?-->'
    r'|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)')
RE_AUTOLINK = re.compile(r'<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>')
RE_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9]"
    r"(?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")
RE_ENTITY = re.compile(ENTITY_RE)
RE_LABEL = re.compile(r'\[(?:[^\\\[\]]|\\.)*\]', re.S)
RE_MAIN = re.compile(r'[^\n\\`*_\[\]!&<]+')
RE_TICKS = re.compile(r'`+')
RE_SPACES = re.compile(r' *')
RE_FINAL_SPACE = re.compile(r' *$')


def is_space(c):
    """Unicode whitespace as defined by the spec."""
    return c in ' \t\n\r\f' or unicodedata.category(c) == 'Zs'


def is_punct(c):
    """Unicode punctuation (P* or S* categories) as defined by the spec."""
    return unicodedata.category(c)[0] in 'PS'


def parse_label(s, pos):
    """Return the end index of a link label starting at ``pos`` or -1."""
    m = RE_LABEL.match(s, pos)
    if m is None or m.end() - pos > 1001:
        return -1
    return m.end()


def spnl(s, pos):
    """Skip spaces/tabs and at most one line ending."""
    n = len(s)
    while pos < n and s[pos] in ' \t':
        pos += 1
    if pos < n and s[pos] == '\n':
        pos += 1
        while pos < n and s[pos] in ' \t':
            pos += 1
    return pos


def parse_destination(s, pos, allow_empty=False):
    """Parse a link destination; return (dest, newpos) or None."""
    n = len(s)
    if pos < n and s[pos] == '<':
        i = pos + 1
        while i < n:
            c = s[i]
            if c == '>':
                return unescape_string(s[pos + 1:i]), i + 1
            if c == '\n' or c == '<':
                return None
            if c == '\\' and i + 1 < n and s[i + 1] in ESCAPABLE:
                i += 2
                continue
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
            if depth > 32:
                return None
        elif c == ')':
            if depth == 0:
                break
            depth -= 1
        elif c <= ' ' or c == '\x7f':
            break
        i += 1
    if depth != 0:
        return None
    if i == pos and not allow_empty:
        return None
    return unescape_string(s[pos:i]), i


def parse_title(s, pos):
    """Parse a link title; return (title, newpos) or None."""
    n = len(s)
    if pos >= n or s[pos] not in '"\'(':
        return None
    opener = s[pos]
    closer = ')' if opener == '(' else opener
    i = pos + 1
    while i < n:
        c = s[i]
        if c == '\\' and i + 1 < n and s[i + 1] in ESCAPABLE:
            i += 2
            continue
        if c == closer:
            return unescape_string(s[pos + 1:i]), i + 1
        if opener == '(' and c == '(':
            return None
        i += 1
    return None


def parse_reference(s, refmap):
    """Parse a link reference definition at the start of ``s``.

    Returns the number of characters consumed (0 if there is none).
    """
    end = parse_label(s, 0)
    if end < 0 or end >= len(s) or s[end] != ':':
        return 0
    label = s[1:end - 1]
    if not label.strip(' \t\r\n'):
        return 0
    pos = spnl(s, end + 1)
    r = parse_destination(s, pos)
    if r is None:
        return 0
    dest, pos = r
    before_title = pos
    title = None
    tpos = spnl(s, pos)
    if tpos != before_title:
        t = parse_title(s, tpos)
        if t is not None:
            title, pos = t
    n = len(s)

    def line_end(p):
        while p < n and s[p] in ' \t':
            p += 1
        if p >= n:
            return p
        if s[p] == '\n':
            return p + 1
        return -1

    e = line_end(pos)
    if e < 0:
        if title is None:
            return 0
        title = None
        e = line_end(before_title)
        if e < 0:
            return 0
    key = normalize_label(label)
    if key not in refmap:
        refmap[key] = (dest, title)
    return e


class Delim:
    """An entry of the delimiter stack."""
    __slots__ = ('cc', 'numdelims', 'origdelims', 'node', 'previous', 'next',
                 'can_open', 'can_close')

    def __init__(self, cc, numdelims, node, can_open, can_close):
        self.cc = cc
        self.numdelims = self.origdelims = numdelims
        self.node = node
        self.previous = self.next = None
        self.can_open = can_open
        self.can_close = can_close


class Bracket:
    """An entry of the bracket stack."""
    __slots__ = ('node', 'previous', 'previous_delimiter', 'index', 'image',
                 'active', 'bracket_after')

    def __init__(self, node, previous, previous_delimiter, index, image):
        self.node = node
        self.previous = previous
        self.previous_delimiter = previous_delimiter
        self.index = index
        self.image = image
        self.active = True
        self.bracket_after = False


class InlineParser:
    """Parses the inline content of one block into child nodes."""

    def __init__(self, refmap):
        self.refmap = refmap

    def parse(self, block):
        """Parse ``block.content`` and append inline children to ``block``."""
        self.block = block
        self.subject = s = block.content
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        self.runs = {}
        if '`' in s:
            for m in RE_TICKS.finditer(s):
                self.runs.setdefault(m.end() - m.start(), []).append(m.start())
        n = len(s)
        while self.pos < n:
            self.parse_inline()
        self.process_emphasis(None)

    def text(self, t):
        node = Node('text', t)
        self.block.append_child(node)
        return node

    def parse_inline(self):
        s = self.subject
        c = s[self.pos]
        if c == '\n':
            self.parse_newline()
        elif c == '\\':
            self.parse_backslash()
        elif c == '`':
            self.parse_backticks()
        elif c == '*' or c == '_':
            self.handle_delim(c)
        elif c == '[':
            self.parse_open_bracket()
        elif c == '!':
            self.parse_bang()
        elif c == ']':
            self.parse_close_bracket()
        elif c == '&':
            self.parse_entity()
        elif c == '<':
            self.parse_lt()
        else:
            m = RE_MAIN.match(s, self.pos)
            self.pos = m.end()
            self.text(m.group())

    def parse_newline(self):
        self.pos += 1
        last = self.block.last_child
        if last is not None and last.type == 'text' and last.literal.endswith(' '):
            hard = last.literal.endswith('  ')
            last.literal = RE_FINAL_SPACE.sub('', last.literal)
            self.block.append_child(Node('linebreak' if hard else 'softbreak'))
        else:
            self.block.append_child(Node('softbreak'))
        self.pos = RE_SPACES.match(self.subject, self.pos).end()

    def parse_backslash(self):
        s = self.subject
        self.pos += 1
        if self.pos < len(s) and s[self.pos] == '\n':
            self.block.append_child(Node('linebreak'))
            self.pos += 1
            self.pos = RE_SPACES.match(s, self.pos).end()
        elif self.pos < len(s) and s[self.pos] in ESCAPABLE:
            self.text(s[self.pos])
            self.pos += 1
        else:
            self.text('\\')

    def parse_backticks(self):
        s = self.subject
        m = RE_TICKS.match(s, self.pos)
        length = m.end() - m.start()
        after = m.end()
        starts = self.runs.get(length, ())
        i = bisect.bisect_left(starts, after)
        if i < len(starts):
            close = starts[i]
            content = s[after:close].replace('\n', ' ')
            if len(content) >= 2 and content[0] == ' ' \
                    and content[-1] == ' ' and content.strip(' '):
                content = content[1:-1]
            self.block.append_child(Node('code', content))
            self.pos = close + length
        else:
            self.text(m.group())
            self.pos = after

    def handle_delim(self, cc):
        s = self.subject
        start = self.pos
        pos = start
        n = len(s)
        while pos < n and s[pos] == cc:
            pos += 1
        numdelims = pos - start
        before = s[start - 1] if start > 0 else '\n'
        after = s[pos] if pos < n else '\n'
        after_ws = is_space(after)
        after_punct = is_punct(after)
        before_ws = is_space(before)
        before_punct = is_punct(before)
        left = not after_ws and (not after_punct or before_ws or before_punct)
        right = not before_ws and (not before_punct or after_ws or after_punct)
        if cc == '_':
            can_open = left and (not right or before_punct)
            can_close = right and (not left or after_punct)
        else:
            can_open, can_close = left, right
        self.pos = pos
        node = self.text(s[start:pos])
        if can_open or can_close:
            d = Delim(cc, numdelims, node, can_open, can_close)
            d.previous = self.delimiters
            if self.delimiters is not None:
                self.delimiters.next = d
            self.delimiters = d

    def remove_delimiter(self, d):
        if d.previous is not None:
            d.previous.next = d.next
        if d.next is None:
            self.delimiters = d.previous
        else:
            d.next.previous = d.previous

    def process_emphasis(self, stack_bottom):
        openers_bottom = {}
        closer = self.delimiters
        while closer is not None and closer.previous is not stack_bottom:
            closer = closer.previous
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.cc, closer.can_open, closer.origdelims % 3)
            bottom = openers_bottom.get(key, stack_bottom)
            opener = closer.previous
            found = False
            while opener is not None and opener is not stack_bottom \
                    and opener is not bottom:
                odd = ((closer.can_open or opener.can_close)
                       and closer.origdelims % 3 != 0
                       and (opener.origdelims + closer.origdelims) % 3 == 0)
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.previous
            old_closer = closer
            if found:
                use = 2 if closer.numdelims >= 2 and opener.numdelims >= 2 else 1
                oi = opener.node
                ci = closer.node
                opener.numdelims -= use
                closer.numdelims -= use
                oi.literal = oi.literal[:len(oi.literal) - use]
                ci.literal = ci.literal[:len(ci.literal) - use]
                emph = Node('strong' if use == 2 else 'emph')
                tmp = oi.next
                while tmp is not None and tmp is not ci:
                    nxt = tmp.next
                    emph.append_child(tmp)
                    tmp = nxt
                oi.insert_after(emph)
                # remove delimiters between opener and closer
                if opener.next is not closer:
                    opener.next = closer
                    closer.previous = opener
                if opener.numdelims == 0:
                    oi.unlink()
                    self.remove_delimiter(opener)
                if closer.numdelims == 0:
                    ci.unlink()
                    tmp = closer.next
                    self.remove_delimiter(closer)
                    closer = tmp
            else:
                closer = closer.next
                openers_bottom[key] = old_closer.previous
                if not old_closer.can_open:
                    self.remove_delimiter(old_closer)
        while self.delimiters is not stack_bottom and self.delimiters is not None:
            self.remove_delimiter(self.delimiters)

    def add_bracket(self, node, index, image):
        if self.brackets is not None:
            self.brackets.bracket_after = True
        self.brackets = Bracket(node, self.brackets, self.delimiters, index, image)

    def parse_open_bracket(self):
        start = self.pos
        self.pos += 1
        node = self.text('[')
        self.add_bracket(node, start, False)

    def parse_bang(self):
        start = self.pos
        self.pos += 1
        if self.pos < len(self.subject) and self.subject[self.pos] == '[':
            self.pos += 1
            node = self.text('![')
            self.add_bracket(node, start + 1, True)
        else:
            self.text('!')

    def parse_close_bracket(self):
        s = self.subject
        n = len(s)
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            self.text(']')
            return
        if not opener.active:
            self.text(']')
            self.brackets = opener.previous
            return
        is_image = opener.image
        savepos = self.pos
        matched = False
        dest = ''
        title = None
        if self.pos < n and s[self.pos] == '(':
            p = spnl(s, self.pos + 1)
            r = parse_destination(s, p, allow_empty=True)
            if r is not None:
                d, p = r
                p2 = spnl(s, p)
                t = None
                if p2 > p:
                    tr = parse_title(s, p2)
                    if tr is not None:
                        t, p2 = tr
                p2 = spnl(s, p2)
                if p2 < n and s[p2] == ')':
                    matched = True
                    dest, title = d, t
                    self.pos = p2 + 1
        if not matched:
            self.pos = savepos
            reflabel = None
            end = parse_label(s, self.pos)
            if end > 0 and end - self.pos > 2:
                reflabel = s[self.pos:end]
                self.pos = end
            elif end > 0:
                self.pos = end   # "[]"
                if not opener.bracket_after:
                    reflabel = s[opener.index:startpos]
            elif not opener.bracket_after:
                reflabel = s[opener.index:startpos]
            if reflabel is not None:
                link = self.refmap.get(normalize_label(reflabel[1:-1]))
                if link is not None:
                    dest, title = link
                    matched = True
            if not matched:
                self.pos = startpos
        if matched:
            node = Node('image' if is_image else 'link')
            node.destination = dest
            node.title = title
            tmp = opener.node.next
            while tmp is not None:
                nxt = tmp.next
                node.append_child(tmp)
                tmp = nxt
            self.block.append_child(node)
            self.process_emphasis(opener.previous_delimiter)
            self.brackets = opener.previous
            opener.node.unlink()
            if not is_image:
                b = self.brackets
                while b is not None:
                    if not b.image:
                        b.active = False
                    b = b.previous
        else:
            self.brackets = opener.previous
            self.text(']')

    def parse_entity(self):
        m = RE_ENTITY.match(self.subject, self.pos)
        if m is not None:
            d = decode_entity(m.group())
            if d is not None:
                self.pos = m.end()
                self.text(d)
                return
        self.pos += 1
        self.text('&')

    def parse_lt(self):
        s = self.subject
        m = RE_AUTOLINK.match(s, self.pos)
        if m is not None:
            self.pos = m.end()
            node = Node('link')
            node.destination = m.group(1)
            node.append_child(Node('text', m.group(1)))
            self.block.append_child(node)
            return
        m = RE_EMAIL.match(s, self.pos)
        if m is not None:
            self.pos = m.end()
            node = Node('link')
            node.destination = 'mailto:' + m.group(1)
            node.append_child(Node('text', m.group(1)))
            self.block.append_child(node)
            return
        m = RE_HTML_TAG.match(s, self.pos)
        if m is not None:
            self.pos = m.end()
            self.block.append_child(Node('html_inline', m.group()))
            return
        self.pos += 1
        self.text('<')
