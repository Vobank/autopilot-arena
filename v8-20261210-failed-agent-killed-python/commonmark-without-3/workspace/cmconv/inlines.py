"""Inline parsing and shared helpers."""

import re
import unicodedata
from html.entities import html5

ESCAPABLE = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_UNESC_RE = re.compile(
    r"\\[!-/:-@\[-`{-~]|&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});")
_ENTITY_RE = re.compile(r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});")


def decode_entity(m):
    s = m
    if s[1] == "#":
        try:
            code = int(s[3:-1], 16) if s[2] in "xX" else int(s[2:-1])
        except ValueError:
            return "\ufffd"
        if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            return "\ufffd"
        return chr(code)
    r = html5.get(s[1:])
    return r if r is not None else s


def _unesc_sub(m):
    s = m.group(0)
    if s[0] == "\\":
        return s[1]
    return decode_entity(s)


def unescape_string(s):
    if "\\" not in s and "&" not in s:
        return s
    return _UNESC_RE.sub(_unesc_sub, s)


def escape_html(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


_SAFE = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
            ";/?:@&=+$,-_.!~*'()#")
_HEX = set("0123456789abcdefABCDEF")


def normalize_uri(uri):
    out = []
    i = 0
    n = len(uri)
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


_LABEL_RE = re.compile(r"\[(?:[^\\\[\]]|\\[\s\S]){0,1000}\]")


def parse_link_label(s, pos):
    """Return length of label starting at pos (including brackets) or 0."""
    m = _LABEL_RE.match(s, pos)
    if not m or m.end() - pos > 1001:
        return 0
    return m.end() - pos


def parse_link_destination(s, pos):
    n = len(s)
    if pos < n and s[pos] == "<":
        i = pos + 1
        while i < n:
            c = s[i]
            if c == ">":
                return unescape_string(s[pos + 1:i]), i + 1
            if c == "\n" or c == "<":
                return None
            if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
                i += 2
            else:
                i += 1
        return None
    depth = 0
    i = pos
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
            i += 2
            continue
        if c == "(":
            depth += 1
            if depth > 32:
                return None
        elif c == ")":
            if depth == 0:
                break
            depth -= 1
        elif c <= " " or c == "\x7f":
            break
        i += 1
    if i == pos and not (i < n and s[i] == ")"):
        return None
    if depth != 0:
        return None
    return unescape_string(s[pos:i]), i


def parse_link_title(s, pos):
    n = len(s)
    if pos >= n:
        return None
    o = s[pos]
    if o == '"' or o == "'":
        close = o
    elif o == "(":
        close = ")"
    else:
        return None
    i = pos + 1
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
            i += 2
            continue
        if c == close:
            return unescape_string(s[pos + 1:i]), i + 1
        if o == "(" and c == "(":
            return None
        i += 1
    return None


_SPNL = re.compile(r"[ \t]*(?:\n[ \t]*)?")


def parse_reference(s, refmap):
    """Parse a link reference definition at start of s. Return chars consumed or 0."""
    n = len(s)
    ln = parse_link_label(s, 0)
    if ln == 0:
        return 0
    label = s[1:ln - 1]
    if not label.strip(" \t\r\n"):
        return 0
    pos = ln
    if pos >= n or s[pos] != ":":
        return 0
    pos = _SPNL.match(s, pos + 1).end()
    r = parse_link_destination(s, pos)
    if r is None:
        return 0
    dest, pos = r
    before_title = pos
    pos = _SPNL.match(s, pos).end()
    title = None
    if pos != before_title:
        r = parse_link_title(s, pos)
        if r is not None:
            title, pos = r
        else:
            pos = before_title
    ok = True
    p2 = pos
    while p2 < n and s[p2] in " \t":
        p2 += 1
    if p2 < n and s[p2] != "\n":
        if title is None:
            ok = False
        else:
            title = None
            pos = before_title
            p2 = pos
            while p2 < n and s[p2] in " \t":
                p2 += 1
            if p2 < n and s[p2] != "\n":
                ok = False
    if not ok:
        return 0
    pos = p2
    if pos < n and s[pos] == "\n":
        pos += 1
    key = normalize_label(label)
    if not key:
        return 0
    if key not in refmap:
        refmap[key] = (dest, title)
    return pos


class Node:
    def __init__(self, type, literal=None):
        self.type = type
        self.literal = literal
        self.parent = None
        self.first_child = None
        self.last_child = None
        self.prev = None
        self.next = None
        self.dest = None
        self.title = None

    def append_child(self, c):
        c.unlink()
        c.parent = self
        if self.last_child:
            self.last_child.next = c
            c.prev = self.last_child
        else:
            self.first_child = c
        self.last_child = c

    def insert_after(self, sib):
        sib.unlink()
        sib.prev = self
        sib.next = self.next
        if self.next:
            self.next.prev = sib
        else:
            self.parent.last_child = sib
        self.next = sib
        sib.parent = self.parent

    def unlink(self):
        if self.prev:
            self.prev.next = self.next
        elif self.parent:
            self.parent.first_child = self.next
        if self.next:
            self.next.prev = self.prev
        elif self.parent:
            self.parent.last_child = self.prev
        self.parent = self.prev = self.next = None


class Delim:
    __slots__ = ("cc", "numdelims", "origdelims", "node", "previous", "next",
                 "can_open", "can_close")


class Bracket:
    __slots__ = ("node", "previous", "previous_delimiter", "index", "image",
                 "active", "bracket_after")


_TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
_ATTR = r"(?:\s+[a-zA-Z_:][a-zA-Z0-9:._-]*(?:\s*=\s*(?:[^\"'=<>`\x00-\x20]+|'[^']*'|\"[^\"]*\"))?)"
OPENTAG = "<" + _TAGNAME + _ATTR + r"*\s*/?>"
CLOSETAG = "</" + _TAGNAME + r"\s*>"
_HTML_INLINE = re.compile(
    "(?:" + OPENTAG + "|" + CLOSETAG + r"|<!-->|<!--->|<!--[\s\S]*?-->|<\?[\s\S]*?\?>"
    r"|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)")
_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>")
_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")
_TEXT = re.compile(r"[^\n`\\\[\]<&*_!]+")
_TICKS = re.compile(r"`+")


def _is_punct(c):
    return c in ESCAPABLE or unicodedata.category(c)[0] in "PS"


def _is_ws(c):
    return c in "\t\n\f\r " or unicodedata.category(c) == "Zs"


class InlineParser:
    def __init__(self, refmap):
        self.refmap = refmap

    def parse(self, block):
        self.subject = block.content.strip(" \t\n")
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        self.root = block
        while self.parse_inline(block):
            pass
        self.process_emphasis(None)

    def text(self, s):
        return Node("text", s)

    def parse_inline(self, block):
        s = self.subject
        if self.pos >= len(s):
            return False
        c = s[self.pos]
        node = None
        if c == "\n":
            self.parse_newline(block)
            return True
        elif c == "\\":
            self.parse_backslash(block)
            return True
        elif c == "`":
            self.parse_backticks(block)
            return True
        elif c == "*" or c == "_":
            self.parse_delimiters(c, block)
            return True
        elif c == "[":
            self.pos += 1
            n = self.text("[")
            block.append_child(n)
            self.add_bracket(n, self.pos, False)
            return True
        elif c == "!":
            self.pos += 1
            if self.pos < len(s) and s[self.pos] == "[":
                self.pos += 1
                n = self.text("![")
                block.append_child(n)
                self.add_bracket(n, self.pos, True)
            else:
                block.append_child(self.text("!"))
            return True
        elif c == "]":
            self.parse_close_bracket(block)
            return True
        elif c == "<":
            if self.parse_autolink(block) or self.parse_html(block):
                return True
            self.pos += 1
            block.append_child(self.text("<"))
            return True
        elif c == "&":
            m = _ENTITY_RE.match(s, self.pos)
            if m:
                self.pos = m.end()
                block.append_child(self.text(decode_entity(m.group(0))))
            else:
                self.pos += 1
                block.append_child(self.text("&"))
            return True
        else:
            m = _TEXT.match(s, self.pos)
            self.pos = m.end()
            block.append_child(self.text(m.group(0)))
            return True

    def parse_newline(self, block):
        self.pos += 1
        last = block.last_child
        hard = False
        if last is not None and last.type == "text" and last.literal.endswith(" "):
            hard = last.literal.endswith("  ")
            last.literal = last.literal.rstrip(" ")
        block.append_child(Node("linebreak" if hard else "softbreak"))
        s = self.subject
        while self.pos < len(s) and s[self.pos] in " \t":
            self.pos += 1

    def parse_backslash(self, block):
        s = self.subject
        self.pos += 1
        if self.pos < len(s) and s[self.pos] == "\n":
            self.pos += 1
            block.append_child(Node("linebreak"))
            while self.pos < len(s) and s[self.pos] in " \t":
                self.pos += 1
        elif self.pos < len(s) and s[self.pos] in ESCAPABLE:
            block.append_child(self.text(s[self.pos]))
            self.pos += 1
        else:
            block.append_child(self.text("\\"))

    def parse_backticks(self, block):
        s = self.subject
        m = _TICKS.match(s, self.pos)
        n = len(m.group(0))
        start = m.end()
        for m2 in _TICKS.finditer(s, start):
            if len(m2.group(0)) == n:
                content = s[start:m2.start()].replace("\n", " ")
                if (len(content) >= 2 and content[0] == " " and content[-1] == " "
                        and content.strip(" ") != ""):
                    content = content[1:-1]
                block.append_child(Node("code", content))
                self.pos = m2.end()
                return
        self.pos = start
        block.append_child(self.text(m.group(0)))

    def parse_autolink(self, block):
        s = self.subject
        m = _EMAIL.match(s, self.pos)
        if m:
            self.pos = m.end()
            n = Node("link")
            n.dest = normalize_uri("mailto:" + m.group(1))
            n.append_child(self.text(m.group(1)))
            block.append_child(n)
            return True
        m = _AUTOLINK.match(s, self.pos)
        if m:
            self.pos = m.end()
            n = Node("link")
            n.dest = normalize_uri(m.group(1))
            n.append_child(self.text(m.group(1)))
            block.append_child(n)
            return True
        return False

    def parse_html(self, block):
        m = _HTML_INLINE.match(self.subject, self.pos)
        if m:
            self.pos = m.end()
            block.append_child(Node("html_inline", m.group(0)))
            return True
        return False

    def parse_delimiters(self, cc, block):
        s = self.subject
        start = self.pos
        i = start
        while i < len(s) and s[i] == cc:
            i += 1
        numdelims = i - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[i] if i < len(s) else "\n"
        after_ws = _is_ws(after)
        after_p = _is_punct(after)
        before_ws = _is_ws(before)
        before_p = _is_punct(before)
        left = not after_ws and (not after_p or before_ws or before_p)
        right = not before_ws and (not before_p or after_ws or after_p)
        if cc == "_":
            can_open = left and (not right or before_p)
            can_close = right and (not left or after_p)
        else:
            can_open = left
            can_close = right
        self.pos = i
        node = self.text(s[start:i])
        block.append_child(node)
        if can_open or can_close:
            d = Delim()
            d.cc = cc
            d.numdelims = numdelims
            d.origdelims = numdelims
            d.node = node
            d.previous = self.delimiters
            d.next = None
            d.can_open = can_open
            d.can_close = can_close
            if d.previous:
                d.previous.next = d
            self.delimiters = d

    def add_bracket(self, node, index, image):
        if self.brackets:
            self.brackets.bracket_after = True
        b = Bracket()
        b.node = node
        b.previous = self.brackets
        b.previous_delimiter = self.delimiters
        b.index = index
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def remove_delimiter(self, d):
        if d.previous:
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
            bottom = openers_bottom.get(key)
            opener = closer.previous
            found = False
            while opener is not None and opener is not stack_bottom and opener is not bottom:
                odd = ((closer.can_open or opener.can_close) and closer.origdelims % 3 != 0
                       and (opener.origdelims + closer.origdelims) % 3 == 0)
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.previous
            old_closer = closer
            if not found:
                closer = closer.next
            else:
                use = 2 if closer.numdelims >= 2 and opener.numdelims >= 2 else 1
                oi = opener.node
                ci = closer.node
                opener.numdelims -= use
                closer.numdelims -= use
                oi.literal = oi.literal[:-use]
                ci.literal = ci.literal[:-use]
                emph = Node("emph" if use == 1 else "strong")
                tmp = oi.next
                while tmp is not None and tmp is not ci:
                    nx = tmp.next
                    emph.append_child(tmp)
                    tmp = nx
                oi.insert_after(emph)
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
            if not found:
                openers_bottom[key] = old_closer.previous
                if not old_closer.can_open:
                    self.remove_delimiter(old_closer)
        while self.delimiters is not None and self.delimiters is not stack_bottom:
            self.remove_delimiter(self.delimiters)

    def parse_close_bracket(self, block):
        s = self.subject
        n = len(s)
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            block.append_child(self.text("]"))
            return
        if not opener.active:
            block.append_child(self.text("]"))
            self.brackets = opener.previous
            return
        is_image = opener.image
        savepos = self.pos
        matched = False
        dest = title = None
        if self.pos < n and s[self.pos] == "(":
            p = _SPNL.match(s, self.pos + 1).end()
            r = parse_link_destination(s, p)
            if r is not None:
                dest, p = r
                p2 = _SPNL.match(s, p).end()
                title = None
                ok = True
                if p2 > p:
                    t = parse_link_title(s, p2)
                    if t is not None:
                        title, p2 = t
                        p2 = _SPNL.match(s, p2).end()
                if p2 < n and s[p2] == ")":
                    self.pos = p2 + 1
                    matched = True
        if not matched:
            self.pos = savepos
            beforelabel = self.pos
            ln = parse_link_label(s, self.pos)
            reflabel = None
            if ln > 2:
                reflabel = s[beforelabel:beforelabel + ln]
                self.pos = beforelabel + ln
                reflabel = reflabel[1:-1]
            elif not opener.bracket_after:
                reflabel = s[opener.index:startpos - 1]
                if ln == 2:
                    self.pos = beforelabel + 2
            if ln == 0:
                self.pos = savepos
            if reflabel is not None:
                link = self.refmap.get(normalize_label(reflabel))
                if link is not None:
                    dest, title = link
                    matched = True
            if not matched:
                self.pos = savepos
        if matched:
            node = Node("image" if is_image else "link")
            node.dest = normalize_uri(dest)
            node.title = title
            tmp = opener.node.next
            while tmp is not None:
                nx = tmp.next
                node.append_child(tmp)
                tmp = nx
            block.append_child(node)
            self.process_emphasis(opener.previous_delimiter)
            self.brackets = opener.previous
            opener.node.unlink()
            if not is_image:
                o = self.brackets
                while o is not None:
                    if not o.image:
                        o.active = False
                    o = o.previous
        else:
            self.brackets = opener.previous
            self.pos = startpos
            block.append_child(self.text("]"))
