"""Inline parser (CommonMark 0.31.2, section 'Inlines') and link reference parsing."""

import re
import unicodedata
from bisect import bisect_right

from .nodes import Node
from .util import ASCII_PUNCT, decode_entity, ENTITY_RE, normalize_label, normalize_uri, unescape_string

_LABEL_RE = re.compile(r"\[(?:[^\\\[\]]|\\.){0,1000}\]", re.DOTALL)
_TEXT_RE = re.compile(r"[^\n`\\!\[\]<&*_]+")
_ANGLE_DEST_RE = re.compile(r"<(?:[^<>\n\\]|\\[^\n])*>")
_TITLE_RE = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|\((?:\\.|[^()\\])*\)', re.DOTALL
)
_EOL_RE = re.compile(r"[ \t]*(?:\n|$)")
_SPNL_RE = re.compile(r"[ \t]*(?:\n[ \t]*)?")
_AUTOLINK_RE = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>")
_EMAIL_RE = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9]"
    r"(?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>"
)
_TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
_ATTR = r"""(?:\s+[a-zA-Z_:][a-zA-Z0-9:._-]*(?:\s*=\s*(?:[^\s"'=<>`]+|'[^']*'|"[^"]*"))?)"""
_HTML_TAG_RE = re.compile(
    "<" + _TAGNAME + _ATTR + r"*\s*/?>"
    "|</" + _TAGNAME + r"\s*>"
    r"|<!-->|<!--->|<!--[\s\S]*?-->"
    r"|<\?[\s\S]*?\?>"
    r"|<![A-Za-z][^>]*>"
    r"|<!\[CDATA\[[\s\S]*?\]\]>"
)
_BACKTICK_RE = re.compile(r"`+")


def _is_ws(c):
    return c in "\t\n\f\r" or unicodedata.category(c) == "Zs"


def _is_punct(c):
    return c in ASCII_PUNCT or unicodedata.category(c)[0] in "PS"


def parse_link_destination(s, pos):
    """Parse a link destination at ``pos``; return ``(raw, newpos, angled)`` or None."""
    if s.startswith("<", pos):
        m = _ANGLE_DEST_RE.match(s, pos)
        if not m:
            return None
        return m.group(0)[1:-1], m.end(), True
    n = len(s)
    i = pos
    depth = 0
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n and s[i + 1] in ASCII_PUNCT:
            i += 2
        elif c == "(":
            depth += 1
            i += 1
        elif c == ")":
            if depth == 0:
                break
            depth -= 1
            i += 1
        elif c <= " " or c == "\x7f":
            break
        else:
            i += 1
    if depth != 0:
        return None
    return s[pos:i], i, False


def parse_reference(s, refmap):
    """Parse a link reference definition at the start of ``s``.

    Registers it in ``refmap`` (first definition wins) and returns the number
    of characters consumed, or 0 if ``s`` does not start with a definition.
    """
    m = _LABEL_RE.match(s)
    if not m:
        return 0
    label = m.group(0)[1:-1]
    if not label.strip(" \t\r\n"):
        return 0
    pos = m.end()
    if s[pos:pos + 1] != ":":
        return 0
    pos = _SPNL_RE.match(s, pos + 1).end()
    d = parse_link_destination(s, pos)
    if d is None:
        return 0
    raw, pos, angled = d
    if raw == "" and not angled:
        return 0
    before_title = pos
    pos = _SPNL_RE.match(s, pos).end()
    title = None
    if pos != before_title:
        tm = _TITLE_RE.match(s, pos)
        if tm:
            title = tm.group(0)[1:-1]
            pos = tm.end()
    if title is None:
        pos = before_title
    em = _EOL_RE.match(s, pos)
    if not em:
        if title is None:
            return 0
        title = None
        em = _EOL_RE.match(s, before_title)
        if not em:
            return 0
    key = normalize_label(label)
    if key not in refmap:
        refmap[key] = (
            normalize_uri(unescape_string(raw)),
            unescape_string(title) if title is not None else None,
        )
    return em.end()


class _Delim:
    __slots__ = ("cc", "num", "orig", "node", "prev", "next", "can_open", "can_close")


class _Bracket:
    __slots__ = ("node", "prev", "prev_delim", "index", "image", "active", "bracket_after")


class InlineParser:
    """Parses the inline content of one block into child nodes."""

    def __init__(self, refmap):
        self.refmap = refmap

    def parse(self, block):
        """Fill ``block`` with inline children parsed from its string content."""
        self.subject = block.string_content.strip(" \t\n")
        self.pos = 0
        self.delims = None
        self.brackets = None
        self.block = block
        self._ticks = None
        n = len(self.subject)
        while self.pos < n:
            self.parse_inline()
        self.process_emphasis(None)

    def text(self, s):
        self.block.append_child(Node("text", s))

    def parse_inline(self):
        s = self.subject
        c = s[self.pos]
        if c == "\n":
            self.newline()
        elif c == "\\":
            self.escape()
        elif c == "`":
            self.backticks()
        elif c == "*" or c == "_":
            self.delimiter_run(c)
        elif c == "[":
            self.open_bracket()
        elif c == "!":
            if s.startswith("![", self.pos):
                self.pos += 2
                node = Node("text", "![")
                self.block.append_child(node)
                self.add_bracket(node, self.pos - 1, True)
            else:
                self.pos += 1
                self.text("!")
        elif c == "]":
            self.close_bracket()
        elif c == "<":
            if not (self.autolink() or self.html_tag()):
                self.pos += 1
                self.text("<")
        elif c == "&":
            m = ENTITY_RE.match(s, self.pos)
            if m:
                self.pos = m.end()
                self.text(decode_entity(m.group(0)))
            else:
                self.pos += 1
                self.text("&")
        else:
            m = _TEXT_RE.match(s, self.pos)
            self.pos = m.end()
            self.text(m.group(0))

    def newline(self):
        self.pos += 1
        last = self.block.last_child
        hard = False
        if last is not None and last.type == "text" and last.literal.endswith(" "):
            hard = last.literal.endswith("  ")
            last.literal = last.literal.rstrip(" ")
        self.block.append_child(Node("linebreak" if hard else "softbreak"))
        s = self.subject
        n = len(s)
        while self.pos < n and s[self.pos] == " ":
            self.pos += 1

    def escape(self):
        s = self.subject
        nxt = s[self.pos + 1:self.pos + 2]
        if nxt == "\n":
            self.pos += 2
            self.block.append_child(Node("linebreak"))
            n = len(s)
            while self.pos < n and s[self.pos] == " ":
                self.pos += 1
        elif nxt and nxt in ASCII_PUNCT:
            self.pos += 2
            self.text(nxt)
        else:
            self.pos += 1
            self.text("\\")

    def _tick_index(self):
        if self._ticks is None:
            by_len = {}
            for m in _BACKTICK_RE.finditer(self.subject):
                by_len.setdefault(len(m.group(0)), []).append(m.start())
            self._ticks = by_len
        return self._ticks

    def backticks(self):
        s = self.subject
        start = self.pos
        m = _BACKTICK_RE.match(s, start)
        n = len(m.group(0))
        after = m.end()
        lst = self._tick_index().get(n)
        if lst:
            i = bisect_right(lst, start)
            if i < len(lst):
                close = lst[i]
                content = s[after:close].replace("\n", " ")
                if (len(content) > 2 or (len(content) == 2)) and content[0] == " " \
                        and content[-1] == " " and content.strip(" ") != "":
                    content = content[1:-1]
                self.pos = close + n
                self.block.append_child(Node("code", content))
                return
        self.pos = after
        self.text(m.group(0))

    def autolink(self):
        s = self.subject
        m = _EMAIL_RE.match(s, self.pos)
        if m:
            node = Node("link")
            node.destination = normalize_uri("mailto:" + m.group(1))
            node.append_child(Node("text", m.group(1)))
            self.pos = m.end()
            self.block.append_child(node)
            return True
        m = _AUTOLINK_RE.match(s, self.pos)
        if m:
            node = Node("link")
            node.destination = normalize_uri(m.group(1))
            node.append_child(Node("text", m.group(1)))
            self.pos = m.end()
            self.block.append_child(node)
            return True
        return False

    def html_tag(self):
        m = _HTML_TAG_RE.match(self.subject, self.pos)
        if not m:
            return False
        self.pos = m.end()
        self.block.append_child(Node("html_inline", m.group(0)))
        return True

    # -- emphasis -------------------------------------------------------

    def delimiter_run(self, c):
        s = self.subject
        start = self.pos
        n = len(s)
        i = start
        while i < n and s[i] == c:
            i += 1
        count = i - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[i] if i < n else "\n"
        after_ws = _is_ws(after)
        after_p = _is_punct(after)
        before_ws = _is_ws(before)
        before_p = _is_punct(before)
        left = not after_ws and (not after_p or before_ws or before_p)
        right = not before_ws and (not before_p or after_ws or after_p)
        if c == "_":
            can_open = left and (not right or before_p)
            can_close = right and (not left or after_p)
        else:
            can_open, can_close = left, right
        self.pos = i
        node = Node("text", s[start:i])
        self.block.append_child(node)
        if can_open or can_close:
            d = _Delim()
            d.cc = c
            d.num = d.orig = count
            d.node = node
            d.can_open = can_open
            d.can_close = can_close
            d.prev = self.delims
            d.next = None
            if d.prev is not None:
                d.prev.next = d
            self.delims = d

    def remove_delim(self, d):
        if d.prev is not None:
            d.prev.next = d.next
        if d.next is not None:
            d.next.prev = d.prev
        else:
            self.delims = d.prev

    def process_emphasis(self, stack_bottom):
        bottoms = {}
        # find the first delimiter above stack_bottom
        closer = self.delims
        if closer is None or closer is stack_bottom:
            return
        while closer.prev is not None and closer.prev is not stack_bottom:
            closer = closer.prev
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.cc, closer.can_open, closer.orig % 3)
            lower = bottoms.get(key, stack_bottom)
            opener = closer.prev
            found = False
            while opener is not None and opener is not stack_bottom and opener is not lower:
                odd = (closer.can_open or opener.can_close) and closer.orig % 3 != 0 \
                    and (opener.orig + closer.orig) % 3 == 0
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.prev
            old_closer = closer
            if found:
                use = 2 if closer.num >= 2 and opener.num >= 2 else 1
                o_node, c_node = opener.node, closer.node
                opener.num -= use
                closer.num -= use
                o_node.literal = o_node.literal[:-use]
                c_node.literal = c_node.literal[:-use]
                emph = Node("strong" if use == 2 else "emph")
                tmp = o_node.next
                while tmp is not None and tmp is not c_node:
                    nxt = tmp.next
                    emph.append_child(tmp)
                    tmp = nxt
                o_node.insert_after(emph)
                # drop delimiters between opener and closer
                d = closer.prev
                while d is not None and d is not opener:
                    p = d.prev
                    self.remove_delim(d)
                    d = p
                if opener.num == 0:
                    o_node.unlink()
                    self.remove_delim(opener)
                if closer.num == 0:
                    c_node.unlink()
                    nxt = closer.next
                    self.remove_delim(closer)
                    closer = nxt
            else:
                closer = closer.next
                bottoms[key] = old_closer.prev
                if not old_closer.can_open:
                    self.remove_delim(old_closer)
        # remove all delimiters above stack_bottom
        while self.delims is not None and self.delims is not stack_bottom:
            self.delims = self.delims.prev
        if self.delims is not None:
            self.delims.next = None

    # -- links and images -----------------------------------------------

    def add_bracket(self, node, index, image):
        if self.brackets is not None:
            self.brackets.bracket_after = True
        b = _Bracket()
        b.node = node
        b.prev = self.brackets
        b.prev_delim = self.delims
        b.index = index
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def open_bracket(self):
        self.pos += 1
        node = Node("text", "[")
        self.block.append_child(node)
        self.add_bracket(node, self.pos - 1, False)

    def spnl(self):
        s = self.subject
        n = len(s)
        while self.pos < n and s[self.pos] in " \t\n":
            self.pos += 1

    def close_bracket(self):
        s = self.subject
        startpos = self.pos
        self.pos += 1
        opener = self.brackets
        if opener is None:
            self.text("]")
            return
        if not opener.active:
            self.brackets = opener.prev
            self.text("]")
            return
        is_image = opener.image
        savepos = self.pos
        dest = title = None
        matched = False
        if s.startswith("(", self.pos):
            self.pos += 1
            self.spnl()
            d = parse_link_destination(s, self.pos)
            if d is not None:
                dest_raw, self.pos, _ = d
                before = self.pos
                self.spnl()
                title_raw = None
                if self.pos != before:
                    tm = _TITLE_RE.match(s, self.pos)
                    if tm:
                        title_raw = tm.group(0)[1:-1]
                        self.pos = tm.end()
                        self.spnl()
                if s.startswith(")", self.pos):
                    self.pos += 1
                    matched = True
                    dest = normalize_uri(unescape_string(dest_raw))
                    title = unescape_string(title_raw) if title_raw is not None else None
            if not matched:
                self.pos = savepos
        if not matched:
            reflabel = None
            m = _LABEL_RE.match(s, self.pos)
            n = m.end() - self.pos if m else 0
            if n > 2:
                reflabel = s[self.pos + 1:self.pos + n - 1]
                self.pos += n
            elif not opener.bracket_after:
                reflabel = s[opener.index + 1:startpos]
                if n == 2:
                    self.pos += 2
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
            node.title = title or ""
            tmp = opener.node.next
            while tmp is not None:
                nxt = tmp.next
                node.append_child(tmp)
                tmp = nxt
            self.block.append_child(node)
            self.process_emphasis(opener.prev_delim)
            self.brackets = opener.prev
            opener.node.unlink()
            if not is_image:
                b = self.brackets
                while b is not None:
                    if not b.image:
                        b.active = False
                    b = b.prev
        else:
            self.brackets = opener.prev
            self.text("]")
