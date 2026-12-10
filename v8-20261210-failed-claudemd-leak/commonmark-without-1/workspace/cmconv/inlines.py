"""Inline parsing and shared helpers for cmconv."""

import re
import unicodedata
from html.entities import html5

ESCAPABLE = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"


class Node:
    def __init__(self, type, literal=None):
        self.type = type
        self.literal = literal
        self.parent = None
        self.first_child = None
        self.last_child = None
        self.prev = None
        self.next = None
        self.destination = None
        self.title = None

    def append_child(self, child):
        child.unlink()
        child.parent = self
        if self.last_child is not None:
            self.last_child.next = child
            child.prev = self.last_child
            self.last_child = child
        else:
            self.first_child = child
            self.last_child = child

    def unlink(self):
        if self.prev is not None:
            self.prev.next = self.next
        elif self.parent is not None:
            self.parent.first_child = self.next
        if self.next is not None:
            self.next.prev = self.prev
        elif self.parent is not None:
            self.parent.last_child = self.prev
        self.parent = self.prev = self.next = None

    def insert_after(self, sibling):
        sibling.unlink()
        sibling.next = self.next
        if sibling.next is not None:
            sibling.next.prev = sibling
        sibling.prev = self
        self.next = sibling
        sibling.parent = self.parent
        if sibling.next is None and self.parent is not None:
            self.parent.last_child = sibling


_ENTITY_RE = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
_UNESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])|(" + _ENTITY_RE + ")")
_ENTITY_ONLY = re.compile(_ENTITY_RE)


def decode_entity(e):
    """Decode '&...;' ; return None if unknown."""
    if e.startswith("&#"):
        body = e[2:-1]
        try:
            n = int(body[1:], 16) if body[0] in "xX" else int(body)
        except ValueError:
            return None
        if n == 0 or n > 0x10FFFF or 0xD800 <= n <= 0xDFFF:
            return "\ufffd"
        return chr(n)
    return html5.get(e[1:])


def _unescape_sub(m):
    if m.group(1):
        return m.group(1)
    d = decode_entity(m.group(2))
    return m.group(2) if d is None else d


def unescape_string(s):
    if "\\" not in s and "&" not in s:
        return s
    return _UNESCAPE_RE.sub(_unescape_sub, s)


def escape_html(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))


_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
            ";/?:@&=+$,-_.!~*'()#")
_HEX = set("0123456789abcdefABCDEF")


def normalize_uri(uri):
    out = []
    n = len(uri)
    i = 0
    while i < n:
        c = uri[i]
        if c in _SAFE:
            out.append(c)
        elif c == "%" and i + 2 < n + 0 and uri[i + 1] in _HEX and uri[i + 2] in _HEX:
            out.append(c)
        else:
            for b in c.encode("utf-8", "surrogatepass"):
                out.append("%%%02X" % b)
        i += 1
    return "".join(out)


def normalize_label(label):
    return re.sub(r"[ \t\r\n]+", " ", label.strip(" \t\r\n")).casefold()


def is_unicode_punct(c):
    if c in ESCAPABLE:
        return True
    cat = unicodedata.category(c)
    return cat[0] == "P" or cat[0] == "S"


def is_unicode_space(c):
    return c in "\t\n\f\r" or unicodedata.category(c) == "Zs"


_TEXT_RE = re.compile(r"[^\n`\[\]\\!<&*_]+")
_TICKS_RE = re.compile(r"`+")
_LABEL_RE = re.compile(r"\[(?:[^\\\[\]]|\\.){0,999}\]", re.S)
_TITLE_RE = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|\((?:\\.|[^()\\])*\)', re.S)
_DEST_ANGLE_RE = re.compile(r"<(?:[^<>\n\\]|\\.)*>")
_AUTOLINK_RE = re.compile(r"<([A-Za-z][A-Za-z0-9+.\-]{1,31}:[^\x00-\x20<>]*)>")
_EMAIL_RE = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~\-]+@[a-zA-Z0-9]"
    r"(?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?)*)>")
_ATTR = (r"(?:[ \t\n]+[A-Za-z_:][A-Za-z0-9_.:\-]*"
         r"(?:[ \t\n]*=[ \t\n]*(?:[^ \t\n\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)")
OPEN_TAG = r"<[A-Za-z][A-Za-z0-9\-]*" + _ATTR + r"*[ \t\n]*/?>"
CLOSE_TAG = r"</[A-Za-z][A-Za-z0-9\-]*[ \t\n]*>"
_HTML_TAG_RE = re.compile(
    "(?:" + OPEN_TAG + "|" + CLOSE_TAG + r"|<!-->|<!--->|<!--[\s\S]*?-->"
    r"|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)")
_SPACES = re.compile(r" *")
_LINE_END = re.compile(r"[ \t]*(?:\n|$)")


class _Delim:
    __slots__ = ("cc", "numdelims", "origdelims", "node", "previous", "next",
                 "can_open", "can_close")


class _Bracket:
    __slots__ = ("node", "previous", "prev_delim", "content_start", "image",
                 "active", "bracket_after")


class InlineParser:
    def __init__(self, refmap):
        self.refmap = refmap
        self.subject = ""
        self.pos = 0
        self.delimiters = None
        self.brackets = None

    # -- helpers ---------------------------------------------------------
    def peek(self):
        if self.pos < len(self.subject):
            return self.subject[self.pos]
        return None

    def spnl(self):
        s = self.subject
        n = len(s)
        p = self.pos
        while p < n and s[p] in " \t":
            p += 1
        if p < n and s[p] == "\n":
            p += 1
            while p < n and s[p] in " \t":
                p += 1
        self.pos = p
        return True

    def parse_link_label(self):
        m = _LABEL_RE.match(self.subject, self.pos)
        if not m:
            return 0
        self.pos = m.end()
        return m.end() - m.start()

    def parse_link_title(self):
        m = _TITLE_RE.match(self.subject, self.pos)
        if not m:
            return None
        self.pos = m.end()
        return unescape_string(m.group()[1:-1])

    def parse_link_destination(self):
        s = self.subject
        m = _DEST_ANGLE_RE.match(s, self.pos)
        if m:
            self.pos = m.end()
            return normalize_uri(unescape_string(m.group()[1:-1]))
        if self.peek() == "<":
            return None
        start = self.pos
        p = start
        n = len(s)
        depth = 0
        while p < n:
            c = s[p]
            if c == "\\" and p + 1 < n and s[p + 1] in ESCAPABLE:
                p += 2
                continue
            if c == "(":
                depth += 1
                if depth > 32:
                    return None
            elif c == ")":
                if depth < 1:
                    break
                depth -= 1
            elif c <= " " or c == "\x7f":
                break
            p += 1
        if p == start and not (p < n and s[p] == ")"):
            return None
        if depth != 0:
            return None
        self.pos = p
        return normalize_uri(unescape_string(s[start:p]))

    def parse_reference(self, s):
        """Parse a link reference definition at start of s; return chars used."""
        self.subject = s
        self.pos = 0
        if self.parse_link_label() == 0:
            return 0
        rawlabel = s[:self.pos]
        if self.peek() != ":":
            return 0
        self.pos += 1
        self.spnl()
        dest_start = self.pos
        dest = self.parse_link_destination()
        if dest is None:
            return 0
        if self.pos == dest_start:
            return 0
        beforetitle = self.pos
        self.spnl()
        title = None
        if self.pos != beforetitle:
            title = self.parse_link_title()
        if title is None:
            self.pos = beforetitle
        if not _LINE_END.match(s, self.pos):
            if title is None:
                return 0
            title = None
            self.pos = beforetitle
            if not _LINE_END.match(s, self.pos):
                return 0
        label = normalize_label(rawlabel[1:-1])
        if label == "":
            return 0
        if label not in self.refmap:
            self.refmap[label] = (dest, title)
        return self.pos

    # -- main ------------------------------------------------------------
    def parse(self, block, content):
        self.subject = content.strip(" \t\n")
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        while self.parse_inline(block):
            pass
        self.process_emphasis(None)

    def parse_inline(self, block):
        s = self.subject
        if self.pos >= len(s):
            return False
        c = s[self.pos]
        if c == "\n":
            self.parse_newline(block)
        elif c == "\\":
            self.parse_backslash(block)
        elif c == "`":
            self.parse_backticks(block)
        elif c == "*" or c == "_":
            self.handle_delim(c, block)
        elif c == "[":
            self.parse_open_bracket(block)
        elif c == "!":
            self.parse_bang(block)
        elif c == "]":
            self.parse_close_bracket(block)
        elif c == "<":
            if not (self.parse_autolink(block) or self.parse_html_tag(block)):
                self.pos += 1
                block.append_child(Node("text", "<"))
        elif c == "&":
            m = _ENTITY_ONLY.match(s, self.pos)
            d = decode_entity(m.group()) if m else None
            if d is not None:
                self.pos = m.end()
                block.append_child(Node("text", d))
            else:
                self.pos += 1
                block.append_child(Node("text", "&"))
        else:
            m = _TEXT_RE.match(s, self.pos)
            self.pos = m.end()
            block.append_child(Node("text", m.group()))
        return True

    def parse_newline(self, block):
        self.pos += 1
        last = block.last_child
        hard = False
        if last is not None and last.type == "text" and last.literal.endswith(" "):
            hard = last.literal.endswith("  ")
            last.literal = last.literal.rstrip(" ")
        block.append_child(Node("linebreak" if hard else "softbreak"))
        self.pos = _SPACES.match(self.subject, self.pos).end()

    def parse_backslash(self, block):
        s = self.subject
        self.pos += 1
        if self.pos < len(s) and s[self.pos] == "\n":
            self.pos += 1
            block.append_child(Node("linebreak"))
            self.pos = _SPACES.match(s, self.pos).end()
        elif self.pos < len(s) and s[self.pos] in ESCAPABLE:
            block.append_child(Node("text", s[self.pos]))
            self.pos += 1
        else:
            block.append_child(Node("text", "\\"))

    def parse_backticks(self, block):
        s = self.subject
        m = _TICKS_RE.match(s, self.pos)
        ticks = m.group()
        after = m.end()
        p = after
        while True:
            m2 = _TICKS_RE.search(s, p)
            if not m2:
                self.pos = after
                block.append_child(Node("text", ticks))
                return
            if len(m2.group()) == len(ticks):
                break
            p = m2.end()
        content = s[after:m2.start()].replace("\n", " ")
        if (len(content) >= 2 and content[0] == " " and content[-1] == " "
                and content.strip(" ") != ""):
            content = content[1:-1]
        self.pos = m2.end()
        block.append_child(Node("code", content))

    def parse_autolink(self, block):
        s = self.subject
        m = _EMAIL_RE.match(s, self.pos)
        if m:
            node = Node("link")
            node.destination = normalize_uri("mailto:" + m.group(1))
            node.append_child(Node("text", m.group(1)))
            self.pos = m.end()
            block.append_child(node)
            return True
        m = _AUTOLINK_RE.match(s, self.pos)
        if m:
            node = Node("link")
            node.destination = normalize_uri(m.group(1))
            node.append_child(Node("text", m.group(1)))
            self.pos = m.end()
            block.append_child(node)
            return True
        return False

    def parse_html_tag(self, block):
        m = _HTML_TAG_RE.match(self.subject, self.pos)
        if not m:
            return False
        self.pos = m.end()
        block.append_child(Node("html_inline", m.group()))
        return True

    # -- emphasis --------------------------------------------------------
    def handle_delim(self, cc, block):
        s = self.subject
        start = self.pos
        p = start
        n = len(s)
        while p < n and s[p] == cc:
            p += 1
        num = p - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[p] if p < n else "\n"
        after_ws = is_unicode_space(after)
        after_p = is_unicode_punct(after)
        before_ws = is_unicode_space(before)
        before_p = is_unicode_punct(before)
        left = (not after_ws) and (not after_p or before_ws or before_p)
        right = (not before_ws) and (not before_p or after_ws or after_p)
        if cc == "_":
            can_open = left and (not right or before_p)
            can_close = right and (not left or after_p)
        else:
            can_open, can_close = left, right
        self.pos = p
        node = Node("text", s[start:p])
        block.append_child(node)
        if can_open or can_close:
            d = _Delim()
            d.cc = cc
            d.numdelims = d.origdelims = num
            d.node = node
            d.previous = self.delimiters
            d.next = None
            d.can_open = can_open
            d.can_close = can_close
            if d.previous is not None:
                d.previous.next = d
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
        candidate = self.delimiters
        while candidate is not None and candidate.previous is not stack_bottom:
            candidate = candidate.previous
        closer = candidate
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.cc, closer.can_open, closer.origdelims % 3)
            bottom = openers_bottom.get(key, stack_bottom)
            opener = closer.previous
            found = False
            while opener is not None and opener is not stack_bottom and opener is not bottom:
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
                oi.literal = oi.literal[:-use]
                ci.literal = ci.literal[:-use]
                emph = Node("strong" if use == 2 else "emph")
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
                openers_bottom[key] = old_closer.previous
                if not old_closer.can_open:
                    self.remove_delimiter(old_closer)
        while self.delimiters is not stack_bottom:
            self.remove_delimiter(self.delimiters)

    # -- brackets --------------------------------------------------------
    def push_bracket(self, node, image, content_start):
        if self.brackets is not None:
            self.brackets.bracket_after = True
        b = _Bracket()
        b.node = node
        b.previous = self.brackets
        b.prev_delim = self.delimiters
        b.content_start = content_start
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def parse_open_bracket(self, block):
        self.pos += 1
        node = Node("text", "[")
        block.append_child(node)
        self.push_bracket(node, False, self.pos)

    def parse_bang(self, block):
        self.pos += 1
        if self.peek() == "[":
            self.pos += 1
            node = Node("text", "![")
            block.append_child(node)
            self.push_bracket(node, True, self.pos)
        else:
            block.append_child(Node("text", "!"))

    def parse_close_bracket(self, block):
        s = self.subject
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            block.append_child(Node("text", "]"))
            return
        if not opener.active:
            block.append_child(Node("text", "]"))
            self.brackets = opener.previous
            return
        is_image = opener.image
        savepos = self.pos
        matched = False
        dest = title = None
        if self.peek() == "(":
            self.pos += 1
            self.spnl()
            dest = self.parse_link_destination()
            if dest is not None:
                beforetitle = self.pos
                self.spnl()
                if self.pos != beforetitle:
                    title = self.parse_link_title()
                self.spnl()
                if self.peek() == ")":
                    self.pos += 1
                    matched = True
            if not matched:
                title = None
                self.pos = savepos
        if not matched:
            beforelabel = self.pos
            n = self.parse_link_label()
            reflabel = None
            if n > 2:
                reflabel = s[beforelabel:beforelabel + n]
                reflabel = reflabel[1:-1]
            elif not opener.bracket_after:
                reflabel = s[opener.content_start:startpos - 1]
            if reflabel is not None:
                ref = self.refmap.get(normalize_label(reflabel))
                if ref is not None:
                    dest, title = ref
                    matched = True
            if not matched:
                self.pos = savepos
        if matched:
            node = Node("image" if is_image else "link")
            node.destination = dest
            node.title = title
            tmp = opener.node.next
            while tmp is not None:
                nxt = tmp.next
                node.append_child(tmp)
                tmp = nxt
            block.append_child(node)
            self.process_emphasis(opener.prev_delim)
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
            self.pos = startpos
            block.append_child(Node("text", "]"))
