"""Inline parser (emphasis, links, code spans, autolinks, raw HTML, ...)."""

import re
from bisect import bisect_left

from .node import Node
from .utils import (
    is_unicode_punct, is_unicode_space, normalize_reference, normalize_uri,
    unescape_string, decode_entity,
)

_ESCAPABLE = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")

_TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
_ATTRNAME = r"[a-zA-Z_:][a-zA-Z0-9:._-]*"
_UNQUOTED = r"[^\"'=<>`\x00-\x20]+"
_SQ = r"'[^']*'"
_DQ = r'"[^"]*"'
_ATTRVAL = "(?:" + _UNQUOTED + "|" + _SQ + "|" + _DQ + ")"
_ATTR = r"(?:[ \t\r\n]+" + _ATTRNAME + r"(?:[ \t\r\n]*=[ \t\r\n]*" + _ATTRVAL + ")?)"
OPENTAG = "<" + _TAGNAME + _ATTR + r"*[ \t\r\n]*/?>"
CLOSETAG = "</" + _TAGNAME + r"[ \t\r\n]*>"
_HTMLTAG_RE = re.compile(
    "(?:" + OPENTAG + "|" + CLOSETAG
    + r"|<!-->|<!--->|<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>"
    + r"|<!\[CDATA\[[\s\S]*?\]\]>)"
)
_ENTITY_RE = re.compile(
    r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
)
_EMAIL_RE = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9]"
    r"(?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>"
)
_AUTOLINK_RE = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>")
_TICKS_RE = re.compile(r"`+")
_MAIN_RE = re.compile(r"[^\n`\[\]\\!<&*_]+")
_LABEL_RE = re.compile(r"\[(?:[^\\\[\]]|\\.)*\]", re.S)
_DEST_BRACES_RE = re.compile(r"<(?:[^<>\n\\\x00]|\\.)*>")
_TITLE_RE = re.compile(
    r'"(?:\\.|[^"\\\x00])*"' + r"|'(?:\\.|[^'\\\x00])*'" + r"|\((?:\\.|[^()\\\x00])*\)",
    re.S,
)
_SPACE_AT_EOL_RE = re.compile(r" *(?:\n|$)")
_NONSPACE_RE = re.compile(r"[^ \t\r\n]")


class _Delim:
    __slots__ = ("cc", "numdelims", "origdelims", "node", "previous", "next",
                 "can_open", "can_close")


class _Bracket:
    __slots__ = ("node", "previous", "previous_delim", "index", "image",
                 "active", "bracket_after")


class InlineParser:
    def __init__(self, refmap):
        self.refmap = refmap
        self.subject = ""
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        self._ticks = None

    # -- helpers -----------------------------------------------------------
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

    # -- reference definitions ----------------------------------------------
    def parse_reference(self, s, refmap):
        """Parse a link reference definition at the start of s; return chars consumed."""
        self.subject = s
        self.pos = 0
        n = self.parse_link_label()
        if n == 0:
            return 0
        rawlabel = s[:n]
        if self.peek() == ":":
            self.pos += 1
        else:
            return 0
        self.spnl()
        dest = self.parse_link_destination()
        if dest is None:
            return 0
        beforetitle = self.pos
        self.spnl()
        title = None
        if self.pos != beforetitle:
            title = self.parse_link_title()
        if title is None:
            self.pos = beforetitle
        at_end = True
        if _SPACE_AT_EOL_RE.match(s, self.pos) is None:
            if title is None:
                at_end = False
            else:
                title = None
                self.pos = beforetitle
                at_end = _SPACE_AT_EOL_RE.match(s, self.pos) is not None
        if not at_end:
            return 0
        m = _SPACE_AT_EOL_RE.match(s, self.pos)
        self.pos = m.end()
        norm = normalize_reference(rawlabel)
        if norm == "":
            return 0
        if norm not in refmap:
            refmap[norm] = (dest, title)
        return self.pos

    def parse_link_label(self):
        m = _LABEL_RE.match(self.subject, self.pos)
        if m is None or m.end() - m.start() > 1001:
            return 0
        self.pos = m.end()
        return m.end() - m.start()

    def parse_link_destination(self):
        s = self.subject
        m = _DEST_BRACES_RE.match(s, self.pos)
        if m is not None:
            self.pos = m.end()
            return normalize_uri(unescape_string(m.group(0)[1:-1]))
        if self.peek() == "<":
            return None
        start = self.pos
        n = len(s)
        p = start
        depth = 0
        while p < n:
            c = s[p]
            if c == "\\" and p + 1 < n and s[p + 1] in _ESCAPABLE:
                p += 2
            elif c == "(":
                depth += 1
                if depth > 32:
                    return None
                p += 1
            elif c == ")":
                if depth < 1:
                    break
                depth -= 1
                p += 1
            elif c <= " " or c == "\x7f":
                break
            else:
                p += 1
        if p == start and not (p < n and s[p] == ")"):
            return None
        if depth != 0:
            return None
        self.pos = p
        return normalize_uri(unescape_string(s[start:p]))

    def parse_link_title(self):
        m = _TITLE_RE.match(self.subject, self.pos)
        if m is None:
            return None
        self.pos = m.end()
        return unescape_string(m.group(0)[1:-1])

    # -- main driver -------------------------------------------------------------
    def parse(self, block):
        self.subject = block.string_content.strip(" \t\n")
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        self._ticks = None
        s = self.subject
        n = len(s)
        while self.pos < n:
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
                    block.append_child(self.text("<"))
            elif c == "&":
                self.parse_entity(block)
            else:
                m = _MAIN_RE.match(s, self.pos)
                self.pos = m.end()
                block.append_child(self.text(m.group(0)))
        self.process_emphasis(None)

    @staticmethod
    def text(s):
        node = Node("text")
        node.literal = s
        return node

    def parse_newline(self, block):
        self.pos += 1
        last = block.last_child
        if last is not None and last.type == "text" and last.literal.endswith(" "):
            hard = last.literal.endswith("  ")
            last.literal = last.literal.rstrip(" ")
            block.append_child(Node("linebreak" if hard else "softbreak"))
        else:
            block.append_child(Node("softbreak"))
        s = self.subject
        n = len(s)
        while self.pos < n and s[self.pos] == " ":
            self.pos += 1

    def parse_backslash(self, block):
        s = self.subject
        self.pos += 1
        if self.pos < len(s) and s[self.pos] == "\n":
            self.pos += 1
            block.append_child(Node("linebreak"))
        elif self.pos < len(s) and s[self.pos] in _ESCAPABLE:
            block.append_child(self.text(s[self.pos]))
            self.pos += 1
        else:
            block.append_child(self.text("\\"))

    def _tick_index(self):
        if self._ticks is None:
            idx = {}
            for m in _TICKS_RE.finditer(self.subject):
                idx.setdefault(m.end() - m.start(), []).append(m.start())
            self._ticks = idx
        return self._ticks

    def parse_backticks(self, block):
        s = self.subject
        m = _TICKS_RE.match(s, self.pos)
        opener = m.group(0)
        after = m.end()
        starts = self._tick_index().get(len(opener))
        if starts:
            i = bisect_left(starts, after)
            if i < len(starts):
                close = starts[i]
                content = s[after:close].replace("\n", " ")
                if (len(content) > 0 and content[0] == " " and content[-1] == " "
                        and content.strip(" ") != ""):
                    content = content[1:-1]
                node = Node("code")
                node.literal = content
                block.append_child(node)
                self.pos = close + len(opener)
                return
        self.pos = after
        block.append_child(self.text(opener))

    # -- delimiters ----------------------------------------------------------------
    def scan_delims(self, cc):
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
        after_punct = is_unicode_punct(after)
        before_ws = is_unicode_space(before)
        before_punct = is_unicode_punct(before)
        left = (not after_ws) and ((not after_punct) or before_ws or before_punct)
        right = (not before_ws) and ((not before_punct) or after_ws or after_punct)
        if cc == "_":
            can_open = left and ((not right) or before_punct)
            can_close = right and ((not left) or after_punct)
        else:
            can_open = left
            can_close = right
        self.pos = p
        return num, can_open, can_close

    def handle_delim(self, cc, block):
        num, can_open, can_close = self.scan_delims(cc)
        node = self.text(cc * num)
        block.append_child(node)
        if can_open or can_close:
            d = _Delim()
            d.cc = cc
            d.numdelims = num
            d.origdelims = num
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
        bottoms = {}
        closer = self.delimiters
        while closer is not None and closer.previous is not stack_bottom:
            closer = closer.previous
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.cc, closer.origdelims % 3, closer.can_open)
            bottom = bottoms.get(key)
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
                use = 2 if (closer.numdelims >= 2 and opener.numdelims >= 2) else 1
                oi = opener.node
                ci = closer.node
                opener.numdelims -= use
                closer.numdelims -= use
                oi.literal = oi.literal[:-use]
                ci.literal = ci.literal[:-use]
                emph = Node("emph" if use == 1 else "strong")
                tmp = oi.next
                while tmp is not None and tmp is not ci:
                    nxt = tmp.next
                    tmp.unlink()
                    emph.append_child(tmp)
                    tmp = nxt
                oi.insert_after(emph)
                # remove delimiters between opener and closer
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
                bottoms[key] = old_closer.previous
                if not old_closer.can_open:
                    self.remove_delimiter(old_closer)
        while self.delimiters is not None and self.delimiters is not stack_bottom:
            self.remove_delimiter(self.delimiters)

    # -- brackets ------------------------------------------------------------------
    def add_bracket(self, node, index, image):
        if self.brackets is not None:
            self.brackets.bracket_after = True
        b = _Bracket()
        b.node = node
        b.previous = self.brackets
        b.previous_delim = self.delimiters
        b.index = index
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def parse_open_bracket(self, block):
        start = self.pos
        self.pos += 1
        node = self.text("[")
        block.append_child(node)
        self.add_bracket(node, start, False)

    def parse_bang(self, block):
        start = self.pos
        self.pos += 1
        if self.peek() == "[":
            self.pos += 1
            node = self.text("![")
            block.append_child(node)
            self.add_bracket(node, start + 1, True)
        else:
            block.append_child(self.text("!"))

    def parse_close_bracket(self, block):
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
        s = self.subject
        savepos = self.pos
        matched = False
        dest = None
        title = None
        if self.peek() == "(":
            self.pos += 1
            self.spnl()
            dest = self.parse_link_destination()
            if dest is not None:
                self.spnl()
                if self.pos > 0 and s[self.pos - 1] in " \t\n\x0b\x0c\r" and self.peek() != ")":
                    title = self.parse_link_title()
                self.spnl()
                if self.peek() == ")":
                    self.pos += 1
                    matched = True
            if not matched:
                self.pos = savepos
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
            if reflabel:
                link = self.refmap.get(normalize_reference(reflabel))
                if link is not None:
                    dest, title = link
                    matched = True
        if matched:
            node = Node("image" if is_image else "link")
            node.destination = dest
            node.title = title
            tmp = opener.node.next
            while tmp is not None:
                nxt = tmp.next
                tmp.unlink()
                node.append_child(tmp)
                tmp = nxt
            block.append_child(node)
            self.process_emphasis(opener.previous_delim)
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
            block.append_child(self.text("]"))

    # -- autolinks, html, entities ----------------------------------------------------
    def parse_autolink(self, block):
        s = self.subject
        m = _EMAIL_RE.match(s, self.pos)
        if m is not None:
            node = Node("link")
            node.destination = normalize_uri("mailto:" + m.group(1))
            node.title = None
            node.append_child(self.text(m.group(1)))
            block.append_child(node)
            self.pos = m.end()
            return True
        m = _AUTOLINK_RE.match(s, self.pos)
        if m is not None:
            node = Node("link")
            node.destination = normalize_uri(m.group(1))
            node.title = None
            node.append_child(self.text(m.group(1)))
            block.append_child(node)
            self.pos = m.end()
            return True
        return False

    def parse_html_tag(self, block):
        m = _HTMLTAG_RE.match(self.subject, self.pos)
        if m is None:
            return False
        node = Node("html_inline")
        node.literal = m.group(0)
        block.append_child(node)
        self.pos = m.end()
        return True

    def parse_entity(self, block):
        m = _ENTITY_RE.match(self.subject, self.pos)
        if m is not None:
            self.pos = m.end()
            block.append_child(self.text(decode_entity(m.group(0))))
        else:
            self.pos += 1
            block.append_child(self.text("&"))
