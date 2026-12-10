"""Inline parsing: emphasis, links, code spans, autolinks, raw HTML, entities."""

import re
import unicodedata

from .nodes import Node
from .util import ENTITY_RE, ESCAPABLE, decode_entity, normalize_label, unescape_string

_WS = "[ \\t\\n\\f\\r]"
_TAGNAME = "[A-Za-z][A-Za-z0-9-]*"
_ATTRNAME = "[a-zA-Z_:][a-zA-Z0-9:._-]*"
_ATTRVAL = "(?:[^\"'=<>`\\x00-\\x20]+|'[^']*'|\"[^\"]*\")"
_ATTR = "(?:" + _WS + "+" + _ATTRNAME + "(?:" + _WS + "*=" + _WS + "*" + _ATTRVAL + ")?)"
OPEN_TAG = "<" + _TAGNAME + _ATTR + "*" + _WS + "*/?>"
CLOSE_TAG = "</" + _TAGNAME + _WS + "*>"
HTML_INLINE_RE = re.compile(
    "(?:" + OPEN_TAG + "|" + CLOSE_TAG
    + "|<!-->|<!--->|<!--[\\s\\S]*?-->|<\\?[\\s\\S]*?\\?>"
    + "|<![A-Za-z]+" + _WS + "+[^>]*>|<!\\[CDATA\\[[\\s\\S]*?\\]\\]>)"
)
EMAIL_RE = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9]"
    r"(?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>"
)
AUTOLINK_RE = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>")
SPECIAL_RE = re.compile(r"[\n\\`*_\[\]<&!]")
TITLE_RE = re.compile(
    r"\"(?:\\[!-/:-@\[-`{-~]|[^\"\x00])*\"|'(?:\\[!-/:-@\[-`{-~]|[^'\x00])*'"
    r"|\((?:\\[!-/:-@\[-`{-~]|[^()\x00])*\)"
)
LABEL_RE = re.compile(r"\[(?:[^\\\[\]]|\\.){0,999}\]", re.S)
TRAILING_EOL_RE = re.compile(r"[ \t]*(?:\n|$)")
BACKTICKS_RE = re.compile(r"`+")


def _is_ws(c):
    return c in " \t\n\f\r" or unicodedata.category(c) == "Zs"


def _is_punct(c):
    return unicodedata.category(c)[0] in "PS"


class _Delim:
    __slots__ = ("cc", "numdelims", "origdelims", "node", "previous", "next", "can_open", "can_close")


class _Bracket:
    __slots__ = ("node", "previous", "previous_delimiter", "index", "image", "active", "bracket_after")


def text_node(s):
    n = Node("text")
    n.literal = s
    return n


class InlineParser:
    """Parses the raw content of paragraphs and headings into inline nodes."""

    def __init__(self, refmap):
        self.refmap = refmap
        self.subject = ""
        self.pos = 0
        self.delimiters = None
        self.brackets = None

    # ---- helpers -------------------------------------------------------
    def peek(self):
        return self.subject[self.pos] if self.pos < len(self.subject) else ""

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
        m = LABEL_RE.match(self.subject, self.pos)
        if not m:
            return 0
        self.pos = m.end()
        return m.end() - m.start()

    def parse_link_title(self):
        m = TITLE_RE.match(self.subject, self.pos)
        if m is None:
            return None
        self.pos = m.end()
        return unescape_string(m.group(0)[1:-1])

    def parse_link_destination(self):
        s = self.subject
        n = len(s)
        if self.peek() == "<":
            p = self.pos + 1
            while p < n:
                c = s[p]
                if c == "\\" and p + 1 < n and s[p + 1] in ESCAPABLE:
                    p += 2
                elif c == ">":
                    dest = s[self.pos + 1:p]
                    self.pos = p + 1
                    return unescape_string(dest)
                elif c == "\n" or c == "<":
                    return None
                else:
                    p += 1
            return None
        p = self.pos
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
                if depth == 0:
                    break
                depth -= 1
            elif c <= " " or c == "\x7f":
                break
            p += 1
        if depth != 0:
            return None
        dest = s[self.pos:p]
        self.pos = p
        return unescape_string(dest)

    def parse_reference(self, s, refmap):
        """Parse one reference definition at the start of s; return chars consumed or 0."""
        self.subject = s
        self.pos = 0
        n = self.parse_link_label()
        if n == 0:
            return 0
        rawlabel = s[:n]
        if not rawlabel[1:-1].strip(" \t\n\r"):
            return 0
        self.pos = n
        if self.peek() != ":":
            return 0
        self.pos += 1
        self.spnl()
        angle = self.peek() == "<"
        start = self.pos
        dest = self.parse_link_destination()
        if dest is None or (self.pos == start and not angle):
            return 0
        before_title = self.pos
        self.spnl()
        title = None
        if self.pos != before_title:
            title = self.parse_link_title()
        if title is None:
            title = ""
            self.pos = before_title
        at_end = True
        m = TRAILING_EOL_RE.match(s, self.pos)
        if m is None:
            if title == "":
                at_end = False
            else:
                title = ""
                self.pos = before_title
                m = TRAILING_EOL_RE.match(s, self.pos)
                at_end = m is not None
        if not at_end:
            return 0
        self.pos = m.end()
        norm = normalize_label(rawlabel)
        if norm not in refmap:
            refmap[norm] = (dest, title)
        return self.pos

    # ---- main parse ----------------------------------------------------
    def parse(self, block):
        self.subject = block.content.strip(" \t\n")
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
            self.pos += 1
            node = text_node("[")
            block.append_child(node)
            self.add_bracket(node, self.pos - 1, False)
        elif c == "!":
            self.pos += 1
            if self.peek() == "[":
                self.pos += 1
                node = text_node("![")
                block.append_child(node)
                self.add_bracket(node, self.pos - 1, True)
            else:
                block.append_child(text_node("!"))
        elif c == "]":
            self.parse_close_bracket(block)
        elif c == "<":
            if not (self.parse_autolink(block) or self.parse_html_tag(block)):
                self.pos += 1
                block.append_child(text_node("<"))
        elif c == "&":
            m = ENTITY_RE.match(s, self.pos)
            if m:
                self.pos = m.end()
                block.append_child(text_node(decode_entity(m.group(0))))
            else:
                self.pos += 1
                block.append_child(text_node("&"))
        else:
            m = SPECIAL_RE.search(s, self.pos + 1)
            end = m.start() if m else len(s)
            block.append_child(text_node(s[self.pos:end]))
            self.pos = end
        return True

    def parse_newline(self, block):
        s = self.subject
        self.pos += 1
        last = block.last_child
        hard = False
        if last is not None and last.type == "text" and last.literal.endswith(" "):
            hard = last.literal.endswith("  ")
            last.literal = last.literal.rstrip(" ")
        block.append_child(Node("linebreak" if hard else "softbreak"))
        n = len(s)
        while self.pos < n and s[self.pos] in " \t":
            self.pos += 1

    def parse_backslash(self, block):
        s = self.subject
        self.pos += 1
        if self.peek() == "\n":
            self.pos += 1
            block.append_child(Node("linebreak"))
            n = len(s)
            while self.pos < n and s[self.pos] in " \t":
                self.pos += 1
        elif self.peek() and self.peek() in ESCAPABLE:
            block.append_child(text_node(self.peek()))
            self.pos += 1
        else:
            block.append_child(text_node("\\"))

    def parse_backticks(self, block):
        s = self.subject
        m = BACKTICKS_RE.match(s, self.pos)
        ticks = m.group(0)
        after = m.end()
        p = after
        while True:
            m2 = BACKTICKS_RE.search(s, p)
            if m2 is None:
                self.pos = after
                block.append_child(text_node(ticks))
                return
            if m2.group(0) == ticks:
                content = s[after:m2.start()].replace("\n", " ")
                if len(content) >= 2 and content[0] == " " and content[-1] == " " and content.strip(" "):
                    content = content[1:-1]
                node = Node("code")
                node.literal = content
                block.append_child(node)
                self.pos = m2.end()
                return
            p = m2.end()

    def parse_autolink(self, block):
        s = self.subject
        m = EMAIL_RE.match(s, self.pos)
        if m:
            dest = m.group(1)
            node = Node("link")
            node.destination = "mailto:" + dest
            node.append_child(text_node(dest))
            block.append_child(node)
            self.pos = m.end()
            return True
        m = AUTOLINK_RE.match(s, self.pos)
        if m:
            dest = m.group(1)
            node = Node("link")
            node.destination = dest
            node.append_child(text_node(dest))
            block.append_child(node)
            self.pos = m.end()
            return True
        return False

    def parse_html_tag(self, block):
        m = HTML_INLINE_RE.match(self.subject, self.pos)
        if not m:
            return False
        node = Node("html_inline")
        node.literal = m.group(0)
        block.append_child(node)
        self.pos = m.end()
        return True

    # ---- delimiters ----------------------------------------------------
    def handle_delim(self, cc, block):
        s = self.subject
        start = self.pos
        p = start
        n = len(s)
        while p < n and s[p] == cc:
            p += 1
        numdelims = p - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[p] if p < n else "\n"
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
            can_open, can_close = left, right
        self.pos = p
        node = text_node(s[start:p])
        block.append_child(node)
        if can_open or can_close:
            d = _Delim()
            d.cc = cc
            d.numdelims = numdelims
            d.origdelims = numdelims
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
            bottom = openers_bottom.get(key, stack_bottom)
            while opener is not None and opener is not stack_bottom and opener is not bottom:
                odd = (
                    (closer.can_open or opener.can_close)
                    and closer.origdelims % 3 != 0
                    and (opener.origdelims + closer.origdelims) % 3 == 0
                )
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.previous
            old_closer = closer
            if not found:
                closer = closer.next
            else:
                use = 2 if closer.numdelims >= 2 and opener.numdelims >= 2 else 1
                oin = opener.node
                cin = closer.node
                opener.numdelims -= use
                closer.numdelims -= use
                oin.literal = oin.literal[:-use]
                cin.literal = cin.literal[:-use]
                emph = Node("strong" if use == 2 else "emph")
                tmp = oin.next
                while tmp is not None and tmp is not cin:
                    nxt = tmp.next
                    emph.append_child(tmp)
                    tmp = nxt
                oin.insert_after(emph)
                opener.next = closer
                closer.previous = opener
                if opener.numdelims == 0:
                    oin.unlink()
                    self.remove_delimiter(opener)
                if closer.numdelims == 0:
                    cin.unlink()
                    nxt = closer.next
                    self.remove_delimiter(closer)
                    closer = nxt
            if not found:
                openers_bottom[key] = old_closer.previous
                if not old_closer.can_open:
                    self.remove_delimiter(old_closer)
        while self.delimiters is not None and self.delimiters is not stack_bottom:
            self.remove_delimiter(self.delimiters)

    # ---- brackets ------------------------------------------------------
    def add_bracket(self, node, index, image):
        if self.brackets is not None:
            self.brackets.bracket_after = True
        b = _Bracket()
        b.node = node
        b.previous = self.brackets
        b.previous_delimiter = self.delimiters
        b.index = index
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def parse_close_bracket(self, block):
        s = self.subject
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            block.append_child(text_node("]"))
            return
        if not opener.active:
            block.append_child(text_node("]"))
            self.brackets = opener.previous
            return
        is_image = opener.image
        dest = None
        title = ""
        matched = False
        savepos = self.pos
        if self.peek() == "(":
            self.pos += 1
            self.spnl()
            dest = self.parse_link_destination()
            ok = dest is not None
            if ok:
                self.spnl()
                if self.pos > 0 and s[self.pos - 1] in " \t\n":
                    t = self.parse_link_title()
                    if t is not None:
                        title = t
                self.spnl()
                ok = self.peek() == ")"
            if ok:
                self.pos += 1
                matched = True
            else:
                self.pos = savepos
                dest = None
                title = ""
        if not matched:
            beforelabel = self.pos
            n = self.parse_link_label()
            reflabel = None
            if n > 2:
                reflabel = s[beforelabel:beforelabel + n]
            elif not opener.bracket_after:
                reflabel = s[opener.index:startpos]
            if n == 0:
                self.pos = savepos
            if reflabel is not None:
                link = self.refmap.get(normalize_label(reflabel))
                if link is not None:
                    dest, title = link
                    matched = True
        if matched:
            node = Node("image" if is_image else "link")
            node.destination = dest
            node.title = title or ""
            tmp = opener.node.next
            while tmp is not None:
                nxt = tmp.next
                node.append_child(tmp)
                tmp = nxt
            block.append_child(node)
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
            self.pos = startpos
            block.append_child(text_node("]"))
