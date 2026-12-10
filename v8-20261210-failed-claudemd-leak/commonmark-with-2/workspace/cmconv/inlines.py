"""Inline parser (second phase): emphasis, links, code spans, autolinks, raw HTML..."""
import re
import unicodedata

from .node import Node
from .util import ASCII_PUNCT, decode_entity, normalize_label, unescape_string

_WS = r'[ \t\n\x0b\x0c\r]'
_ATTR = _WS + r'+[A-Za-z_:][A-Za-z0-9_.:-]*(?:' + _WS + r'*=' + _WS + r'*(?:[^ \t\n\x0b\x0c\r"\'=<>`]+|\'[^\']*\'|"[^"]*"))?'
RE_HTML_TAG = re.compile(
    '<[A-Za-z][A-Za-z0-9-]*(?:' + _ATTR + ')*' + _WS + r'*/?>'
    '|</[A-Za-z][A-Za-z0-9-]*' + _WS + '*>'
    r'|<!---?>|<!--[\s\S]*?-->'
    r'|<\?[\s\S]*?\?>'
    r'|<![A-Za-z][^>]*>'
    r'|<!\[CDATA\[[\s\S]*?\]\]>')
RE_AUTOLINK = re.compile(r'<[A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*>')
RE_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")
RE_ENTITY = re.compile(r'&(?:#[xX]([0-9a-fA-F]{1,6})|#([0-9]{1,7})|([A-Za-z][A-Za-z0-9]{1,31}));')
RE_TEXT = re.compile(r'[^\n`\[\]\\!<&*_]+')
RE_LABEL = re.compile(r'\[(?:[^\\\[\]]|\\.){0,999}\]', re.S)
RE_TITLE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|\((?:\\.|[^()\\])*\)', re.S)
RE_ANGLE_DEST = re.compile(r'<(?:[^<>\n\\]|\\.)*>')
RE_SPNL = re.compile(r'[ \t]*(?:\n[ \t]*)?')
RE_LINE_END = re.compile(r'[ \t]*(?:\n|$)')
RE_TICKS = re.compile(r'`+')


def _is_ws(c):
    return c in '\t\n\x0b\x0c\r ' or unicodedata.category(c) == 'Zs'


def _is_punct(c):
    return c in ASCII_PUNCT or unicodedata.category(c)[0] in 'PS'


class Delim:
    """An entry of the emphasis delimiter stack."""

    def __init__(self, cc, num, node, can_open, can_close):
        self.cc = cc
        self.numdelims = num
        self.origdelims = num
        self.node = node
        self.can_open = can_open
        self.can_close = can_close
        self.previous = None
        self.next = None


class Bracket:
    """An entry of the link/image opener stack."""

    def __init__(self, node, previous, prev_delim, index, image):
        self.node = node
        self.previous = previous
        self.previous_delimiter = prev_delim
        self.index = index
        self.image = image
        self.active = True
        self.bracket_after = False


class InlineParser:
    """Parses the text of one paragraph or heading into inline nodes."""

    def __init__(self, refmap):
        self.refmap = refmap
        self.subject = ''
        self.pos = 0
        self.delimiters = None
        self.brackets = None

    # -- helpers
    def peek(self):
        return self.subject[self.pos:self.pos + 1]

    def spnl(self):
        self.pos = RE_SPNL.match(self.subject, self.pos).end()

    def parse_label(self):
        m = RE_LABEL.match(self.subject, self.pos)
        if not m:
            return 0
        self.pos = m.end()
        return m.end() - m.start()

    def parse_destination(self):
        s = self.subject
        m = RE_ANGLE_DEST.match(s, self.pos)
        if m:
            self.pos = m.end()
            return unescape_string(m.group(0)[1:-1])
        start = self.pos
        if s[start:start + 1] == '<':
            return None
        depth = 0
        i = start
        n = len(s)
        while i < n:
            c = s[i]
            if c == '\\' and i + 1 < n and s[i + 1] in ASCII_PUNCT:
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
        if i == start and not (i < n and s[i] == ')'):
            return None
        self.pos = i
        return unescape_string(s[start:i])

    def parse_title(self):
        m = RE_TITLE.match(self.subject, self.pos)
        if not m:
            return None
        self.pos = m.end()
        return unescape_string(m.group(0)[1:-1])

    def parse_reference(self, s):
        """Parse a link reference definition at the start of ``s``; return chars consumed or 0."""
        self.subject = s
        self.pos = 0
        n = self.parse_label()
        if n == 0:
            return 0
        rawlabel = s[:n]
        if self.peek() != ':':
            return 0
        self.pos += 1
        self.spnl()
        dest = self.parse_destination()
        if dest is None:
            return 0
        before_title = self.pos
        self.spnl()
        title = None
        if self.pos != before_title:
            title = self.parse_title()
        if title is None:
            self.pos = before_title
        at_end = RE_LINE_END.match(s, self.pos)
        if not at_end and title is not None:
            title = None
            self.pos = before_title
            at_end = RE_LINE_END.match(s, self.pos)
        if not at_end:
            return 0
        self.pos = at_end.end()
        label = normalize_label(rawlabel)
        if label == '':
            return 0
        if label not in self.refmap:
            self.refmap[label] = (dest, title or '')
        return self.pos

    # -- main parse
    def parse(self, block):
        self.subject = block.content.strip(' \t\n')
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        self.block = block
        while self.parse_inline():
            pass
        self.process_emphasis(None)
        block.content = ''

    def text(self, s):
        node = Node('text', s)
        return node

    def add_text(self, s):
        self.block.append_child(Node('text', s))

    def parse_inline(self):
        s = self.subject
        if self.pos >= len(s):
            return False
        c = s[self.pos]
        if c == '\n':
            self.parse_newline()
        elif c == '\\':
            self.parse_backslash()
        elif c == '`':
            self.parse_backticks()
        elif c in '*_':
            self.handle_delim(c)
        elif c == '[':
            self.pos += 1
            node = Node('text', '[')
            self.block.append_child(node)
            self.add_bracket(node, self.pos - 1, False)
        elif c == '!':
            self.pos += 1
            if self.peek() == '[':
                self.pos += 1
                node = Node('text', '![')
                self.block.append_child(node)
                self.add_bracket(node, self.pos - 2, True)
            else:
                self.add_text('!')
        elif c == ']':
            self.parse_close_bracket()
        elif c == '<':
            if not (self.parse_autolink() or self.parse_html_tag()):
                self.pos += 1
                self.add_text('<')
        elif c == '&':
            self.parse_entity()
        else:
            m = RE_TEXT.match(s, self.pos)
            if m:
                self.pos = m.end()
                self.add_text(m.group(0))
            else:
                self.pos += 1
                self.add_text(c)
        return True

    def parse_newline(self):
        self.pos += 1
        last = self.block.last
        hard = False
        if last is not None and last.type == 'text' and last.literal.endswith(' '):
            hard = last.literal.endswith('  ')
            last.literal = last.literal.rstrip(' ')
        self.block.append_child(Node('linebreak' if hard else 'softbreak'))
        while self.peek() == ' ':
            self.pos += 1

    def parse_backslash(self):
        s = self.subject
        self.pos += 1
        nxt = self.peek()
        if nxt == '\n':
            self.pos += 1
            self.block.append_child(Node('linebreak'))
            while self.peek() == ' ':
                self.pos += 1
        elif nxt and nxt in ASCII_PUNCT:
            self.pos += 1
            self.add_text(nxt)
        else:
            self.add_text('\\')

    def parse_backticks(self):
        s = self.subject
        m = RE_TICKS.match(s, self.pos)
        ticks = m.group(0)
        after = m.end()
        pos = after
        while True:
            m2 = RE_TICKS.search(s, pos)
            if not m2:
                self.pos = after
                self.add_text(ticks)
                return
            if m2.group(0) == ticks:
                content = s[after:m2.start()].replace('\n', ' ')
                if len(content) >= 2 and content[0] == ' ' and content[-1] == ' ' and content.strip(' ') != '':
                    content = content[1:-1]
                self.pos = m2.end()
                self.block.append_child(Node('code', content))
                return
            pos = m2.end()

    def parse_entity(self):
        m = RE_ENTITY.match(self.subject, self.pos)
        if m:
            r = decode_entity((m.group(1), m.group(2), m.group(3)))
            if r is not None:
                self.pos = m.end()
                self.add_text(r)
                return
        self.pos += 1
        self.add_text('&')

    def parse_autolink(self):
        s = self.subject
        m = RE_EMAIL.match(s, self.pos)
        if m:
            node = Node('link')
            node.destination = 'mailto:' + m.group(1)
            node.append_child(Node('text', m.group(1)))
            self.block.append_child(node)
            self.pos = m.end()
            return True
        m = RE_AUTOLINK.match(s, self.pos)
        if m:
            dest = m.group(0)[1:-1]
            node = Node('link')
            node.destination = dest
            node.append_child(Node('text', dest))
            self.block.append_child(node)
            self.pos = m.end()
            return True
        return False

    def parse_html_tag(self):
        m = RE_HTML_TAG.match(self.subject, self.pos)
        if not m:
            return False
        self.pos = m.end()
        self.block.append_child(Node('html_inline', m.group(0)))
        return True

    # -- delimiters
    def handle_delim(self, c):
        s = self.subject
        start = self.pos
        i = start
        while i < len(s) and s[i] == c:
            i += 1
        num = i - start
        before = s[start - 1] if start > 0 else '\n'
        after = s[i] if i < len(s) else '\n'
        aws, bws = _is_ws(after), _is_ws(before)
        ap, bp = _is_punct(after), _is_punct(before)
        left = not aws and (not ap or bws or bp)
        right = not bws and (not bp or aws or ap)
        if c == '_':
            can_open = left and (not right or bp)
            can_close = right and (not left or ap)
        else:
            can_open, can_close = left, right
        self.pos = i
        node = Node('text', s[start:i])
        self.block.append_child(node)
        if can_open or can_close:
            d = Delim(c, num, node, can_open, can_close)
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
        bottoms = {}
        closer = self.delimiters
        while closer is not None and closer.previous is not stack_bottom:
            closer = closer.previous
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            opener = closer.previous
            found = False
            key = (closer.cc, closer.can_open, closer.origdelims % 3)
            limit = bottoms.get(key)
            while opener is not None and opener is not stack_bottom and opener is not limit:
                odd = (closer.can_open or opener.can_close) and closer.origdelims % 3 != 0 and \
                    (opener.origdelims + closer.origdelims) % 3 == 0
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.previous
            old = closer
            if found:
                use = 2 if closer.numdelims >= 2 and opener.numdelims >= 2 else 1
                opener.numdelims -= use
                closer.numdelims -= use
                oi, ci = opener.node, closer.node
                oi.literal = oi.literal[:-use]
                ci.literal = ci.literal[:-use]
                emph = Node('strong' if use == 2 else 'emph')
                tmp = oi.next
                while tmp is not None and tmp is not ci:
                    nxt = tmp.next
                    emph.append_child(tmp)
                    tmp = nxt
                oi.insert_after(emph)
                d = closer.previous
                while d is not None and d is not opener:
                    prev = d.previous
                    self.remove_delimiter(d)
                    d = prev
                if opener.numdelims == 0:
                    oi.unlink()
                    self.remove_delimiter(opener)
                if closer.numdelims == 0:
                    ci.unlink()
                    nxt = closer.next
                    self.remove_delimiter(closer)
                    closer = nxt
            else:
                closer = closer.next
                bottoms[key] = old.previous
                if not old.can_open:
                    self.remove_delimiter(old)
        while self.delimiters is not None and self.delimiters is not stack_bottom:
            self.remove_delimiter(self.delimiters)

    # -- brackets
    def add_bracket(self, node, index, image):
        if self.brackets is not None:
            self.brackets.bracket_after = True
        self.brackets = Bracket(node, self.brackets, self.delimiters, index, image)

    def remove_bracket(self):
        self.brackets = self.brackets.previous

    def parse_close_bracket(self):
        s = self.subject
        startpos = self.pos
        self.pos += 1
        opener = self.brackets
        if opener is None:
            self.add_text(']')
            return
        if not opener.active:
            self.add_text(']')
            self.remove_bracket()
            return
        is_image = opener.image
        savepos = self.pos
        matched = False
        dest = title = None
        if self.peek() == '(':
            self.pos += 1
            self.spnl()
            dest = self.parse_destination()
            if dest is not None:
                before = self.pos
                self.spnl()
                title = ''
                if self.pos != before:
                    t = self.parse_title()
                    if t is not None:
                        title = t
                self.spnl()
                if self.peek() == ')':
                    self.pos += 1
                    matched = True
            if not matched:
                self.pos = savepos
        if not matched:
            before_label = self.pos
            n = self.parse_label()
            reflabel = None
            if n > 2:
                reflabel = s[before_label:before_label + n]
            elif not opener.bracket_after:
                reflabel = s[opener.index + (2 if is_image else 1):startpos]
                reflabel = '[' + reflabel + ']'
            if n == 0:
                self.pos = savepos
            if reflabel:
                ref = self.refmap.get(normalize_label(reflabel))
                if ref is not None:
                    dest, title = ref
                    matched = True
        if matched:
            node = Node('image' if is_image else 'link')
            node.destination = dest
            node.title = title or ''
            tmp = opener.node.next
            while tmp is not None:
                nxt = tmp.next
                node.append_child(tmp)
                tmp = nxt
            self.block.append_child(node)
            self.process_emphasis(opener.previous_delimiter)
            self.remove_bracket()
            opener.node.unlink()
            if not is_image:
                b = self.brackets
                while b is not None:
                    if not b.image:
                        b.active = False
                    b = b.previous
        else:
            self.remove_bracket()
            self.pos = startpos + 1
            self.add_text(']')
