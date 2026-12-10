"""Inline parser: turns paragraph/heading text into inline nodes."""

import re

from .node import Node
from .util import (ENTITY_RE, ESCAPABLE, decode_entity, is_punctuation,
                   is_unicode_whitespace, normalize_reference, normalize_uri,
                   unescape_string)

_WS = r"[ \t\n]"
_TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
_ATTRNAME = r"[a-zA-Z_:][a-zA-Z0-9:._-]*"
_UNQUOTED = r"[^\"'=<>`\x00-\x20]+"
_ATTRVAL = r"(?:" + _UNQUOTED + r"|'[^']*'|\"[^\"]*\")"
_ATTR = r"(?:" + _WS + r"+" + _ATTRNAME + r"(?:" + _WS + r"*=" + _WS + r"*" + _ATTRVAL + r")?)"
OPENTAG = r"<" + _TAGNAME + _ATTR + r"*" + _WS + r"*/?>"
CLOSETAG = r"</" + _TAGNAME + _WS + r"*>"
HTMLTAG_RE = re.compile(
    "(?:" + OPENTAG + "|" + CLOSETAG + r"|<!-->|<!--->|<!--[\s\S]*?-->"
    r"|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)"
)
EMAIL_RE = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}"
    r"[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>"
)
AUTOLINK_RE = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>")
LABEL_RE = re.compile(r"\[(?:[^\\\[\]]|\\.){0,1000}\]", re.S)
TITLE_RE = re.compile(
    r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\)", re.S)
ANGLE_DEST_RE = re.compile(r"<(?:[^<>\n\\\x00]|\\.)*>", re.S)
TEXT_RE = re.compile(r"[^\n`\[\]\\!<&*_]+")
TICKS_RE = re.compile(r"`+")
SPNL_RE = re.compile(r" *(?:\n *)?")
EOL_RE = re.compile(r" *(?:\n|$)")
INITIAL_SPACE_RE = re.compile(r" *")


class _Delim:
    __slots__ = ("cc", "numdelims", "origdelims", "node", "previous", "next",
                 "can_open", "can_close")


class _Bracket:
    __slots__ = ("node", "previous", "previous_delimiter", "index", "image",
                 "active", "bracket_after")


def _text(s):
    n = Node("text")
    n.literal = s
    return n


class InlineParser:
    """Parses inline content; `refmap` maps normalised labels to definitions."""

    def __init__(self, refmap):
        self.refmap = refmap
        self.subject = ""
        self.pos = 0
        self.delimiters = None
        self.brackets = None

    # -- helpers -----------------------------------------------------------
    def peek(self):
        if self.pos < len(self.subject):
            return self.subject[self.pos]
        return None

    def match(self, regex):
        m = regex.match(self.subject, self.pos)
        if m is None:
            return None
        self.pos = m.end()
        return m.group(0)

    def spnl(self):
        self.match(SPNL_RE)
        return True

    # -- reference definitions --------------------------------------------
    def parse_reference(self, s):
        """Parse a link reference definition at the start of `s`.

        Returns the number of characters consumed (0 if none)."""
        self.subject = s
        self.pos = 0
        startpos = 0
        m = LABEL_RE.match(s, 0)
        if not m:
            return 0
        rawlabel = m.group(0)
        self.pos = m.end()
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
            title = ""
            has_title = False
            self.pos = beforetitle
        else:
            has_title = True
        if self.match(EOL_RE) is None:
            if has_title:
                title = ""
                self.pos = beforetitle
                if self.match(EOL_RE) is None:
                    return 0
            else:
                return 0
        normlabel = normalize_reference(rawlabel[1:-1])
        if normlabel == "":
            return 0
        if normlabel not in self.refmap:
            self.refmap[normlabel] = (dest, title)
        return self.pos - startpos

    # -- link pieces -------------------------------------------------------
    def parse_link_title(self):
        t = self.match(TITLE_RE)
        if t is None:
            return None
        return unescape_string(t[1:-1])

    def parse_link_destination(self):
        s = self.subject
        t = self.match(ANGLE_DEST_RE)
        if t is not None:
            return normalize_uri(unescape_string(t[1:-1]))
        if self.peek() == "<":
            return None
        savepos = self.pos
        openparens = 0
        n = len(s)
        c = None
        while self.pos < n:
            c = s[self.pos]
            if c == "\\" and self.pos + 1 < n and s[self.pos + 1] in ESCAPABLE:
                self.pos += 2
            elif c == "(":
                self.pos += 1
                openparens += 1
                if openparens > 32:  # same nesting cap as cmark; avoids O(n^2)
                    return None
            elif c == ")":
                if openparens < 1:
                    break
                self.pos += 1
                openparens -= 1
            elif c <= " " or c == "\x7f":
                break
            else:
                self.pos += 1
        if self.pos == savepos and c != ")":
            return None
        if openparens != 0:
            return None
        return normalize_uri(unescape_string(s[savepos:self.pos]))

    def parse_link_label(self):
        m = LABEL_RE.match(self.subject, self.pos)
        if not m:
            return 0
        n = m.end() - m.start()
        if n > 1001:
            return 0
        self.pos = m.end()
        return n

    # -- main loop ---------------------------------------------------------
    def parse(self, block):
        self.subject = block.string_content.strip(" \t\n")
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        while self.parse_inline(block):
            pass
        self.process_emphasis(None)

    def parse_inline(self, block):
        c = self.peek()
        if c is None:
            return False
        res = False
        if c == "\n":
            res = self.parse_newline(block)
        elif c == "\\":
            res = self.parse_backslash(block)
        elif c == "`":
            res = self.parse_backticks(block)
        elif c == "*" or c == "_":
            res = self.handle_delim(c, block)
        elif c == "[":
            res = self.parse_open_bracket(block)
        elif c == "!":
            res = self.parse_bang(block)
        elif c == "]":
            res = self.parse_close_bracket(block)
        elif c == "<":
            res = self.parse_autolink(block) or self.parse_html_tag(block)
        elif c == "&":
            res = self.parse_entity(block)
        else:
            res = self.parse_string(block)
        if not res:
            self.pos += 1
            block.append_child(_text(c))
        return True

    def parse_string(self, block):
        m = self.match(TEXT_RE)
        if m is None:
            return False
        block.append_child(_text(m))
        return True

    def parse_newline(self, block):
        self.pos += 1
        lastc = block.last_child
        if lastc is not None and lastc.type == "text" and lastc.literal.endswith(" "):
            hard = lastc.literal.endswith("  ")
            lastc.literal = lastc.literal.rstrip(" ")
            block.append_child(Node("linebreak" if hard else "softbreak"))
        else:
            block.append_child(Node("softbreak"))
        self.match(INITIAL_SPACE_RE)
        return True

    def parse_backslash(self, block):
        self.pos += 1
        c = self.peek()
        if c == "\n":
            self.pos += 1
            block.append_child(Node("linebreak"))
        elif c is not None and c in ESCAPABLE:
            self.pos += 1
            block.append_child(_text(c))
        else:
            block.append_child(_text("\\"))
        return True

    def parse_backticks(self, block):
        ticks = self.match(TICKS_RE)
        if ticks is None:
            return False
        after_open = self.pos
        while True:
            matched = None
            m = TICKS_RE.search(self.subject, self.pos)
            if m is None:
                break
            self.pos = m.end()
            matched = m.group(0)
            if matched == ticks:
                contents = self.subject[after_open:self.pos - len(ticks)]
                contents = contents.replace("\n", " ")
                if (len(contents) > 0 and contents.strip(" ") != ""
                        and contents[0] == " " and contents[-1] == " "):
                    contents = contents[1:-1]
                node = Node("code")
                node.literal = contents
                block.append_child(node)
                return True
        self.pos = after_open
        block.append_child(_text(ticks))
        return True

    def parse_autolink(self, block):
        m = EMAIL_RE.match(self.subject, self.pos)
        if m:
            self.pos = m.end()
            node = Node("link")
            node.destination = normalize_uri("mailto:" + m.group(1))
            node.title = ""
            node.append_child(_text(m.group(1)))
            block.append_child(node)
            return True
        m = AUTOLINK_RE.match(self.subject, self.pos)
        if m:
            self.pos = m.end()
            node = Node("link")
            node.destination = normalize_uri(m.group(1))
            node.title = ""
            node.append_child(_text(m.group(1)))
            block.append_child(node)
            return True
        return False

    def parse_html_tag(self, block):
        m = HTMLTAG_RE.match(self.subject, self.pos)
        if m is None:
            return False
        self.pos = m.end()
        node = Node("html_inline")
        node.literal = m.group(0)
        block.append_child(node)
        return True

    def parse_entity(self, block):
        m = ENTITY_RE.match(self.subject, self.pos)
        if m is None:
            return False
        self.pos = m.end()
        block.append_child(_text(decode_entity(m.group(0))))
        return True

    # -- delimiters --------------------------------------------------------
    def scan_delims(self, cc):
        s = self.subject
        startpos = self.pos
        n = len(s)
        i = startpos
        while i < n and s[i] == cc:
            i += 1
        numdelims = i - startpos
        if numdelims == 0:
            return None
        before = s[startpos - 1] if startpos > 0 else "\n"
        after = s[i] if i < n else "\n"
        after_ws = is_unicode_whitespace(after)
        after_p = is_punctuation(after)
        before_ws = is_unicode_whitespace(before)
        before_p = is_punctuation(before)
        left = (not after_ws) and ((not after_p) or before_ws or before_p)
        right = (not before_ws) and ((not before_p) or after_ws or after_p)
        if cc == "_":
            can_open = left and ((not right) or before_p)
            can_close = right and ((not left) or after_p)
        else:
            can_open = left
            can_close = right
        return numdelims, can_open, can_close

    def handle_delim(self, cc, block):
        res = self.scan_delims(cc)
        if res is None:
            return False
        numdelims, can_open, can_close = res
        startpos = self.pos
        self.pos += numdelims
        node = _text(self.subject[startpos:self.pos])
        block.append_child(node)
        d = _Delim()
        d.cc = cc
        d.numdelims = numdelims
        d.origdelims = numdelims
        d.node = node
        d.previous = self.delimiters
        d.next = None
        d.can_open = can_open
        d.can_close = can_close
        self.delimiters = d
        if d.previous is not None:
            d.previous.next = d
        return True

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
            opener_found = False
            key = (closer.cc, closer.can_open, closer.origdelims % 3)
            bottom = openers_bottom.get(key, stack_bottom)
            while opener is not None and opener is not stack_bottom and opener is not bottom:
                odd_match = ((closer.can_open or opener.can_close)
                             and closer.origdelims % 3 != 0
                             and (opener.origdelims + closer.origdelims) % 3 == 0)
                if opener.cc == closer.cc and opener.can_open and not odd_match:
                    opener_found = True
                    break
                opener = opener.previous
            old_closer = closer
            if not opener_found:
                closer = closer.next
            else:
                use = 2 if (closer.numdelims >= 2 and opener.numdelims >= 2) else 1
                opener_inl = opener.node
                closer_inl = closer.node
                opener.numdelims -= use
                closer.numdelims -= use
                opener_inl.literal = opener_inl.literal[:len(opener_inl.literal) - use]
                closer_inl.literal = closer_inl.literal[:len(closer_inl.literal) - use]
                emph = Node("emph" if use == 1 else "strong")
                tmp = opener_inl.next
                while tmp is not None and tmp is not closer_inl:
                    nxt = tmp.next
                    tmp.unlink()
                    emph.append_child(tmp)
                    tmp = nxt
                opener_inl.insert_after(emph)
                if opener.next is not closer:
                    opener.next = closer
                    closer.previous = opener
                if opener.numdelims == 0:
                    opener_inl.unlink()
                    self.remove_delimiter(opener)
                if closer.numdelims == 0:
                    closer_inl.unlink()
                    tempstack = closer.next
                    self.remove_delimiter(closer)
                    closer = tempstack
            if not opener_found:
                openers_bottom[key] = old_closer.previous
                if not old_closer.can_open:
                    self.remove_delimiter(old_closer)
        while self.delimiters is not stack_bottom and self.delimiters is not None:
            self.remove_delimiter(self.delimiters)

    # -- brackets ----------------------------------------------------------
    def add_bracket(self, node, index, image):
        b = _Bracket()
        b.node = node
        b.previous = self.brackets
        b.previous_delimiter = self.delimiters
        b.index = index
        b.image = image
        b.active = True
        b.bracket_after = False
        if self.brackets is not None:
            self.brackets.bracket_after = True
        self.brackets = b

    def parse_open_bracket(self, block):
        startpos = self.pos
        self.pos += 1
        node = _text("[")
        block.append_child(node)
        self.add_bracket(node, startpos, False)
        return True

    def parse_bang(self, block):
        startpos = self.pos
        self.pos += 1
        if self.peek() == "[":
            self.pos += 1
            node = _text("![")
            block.append_child(node)
            self.add_bracket(node, startpos + 1, True)
        else:
            block.append_child(_text("!"))
        return True

    def parse_close_bracket(self, block):
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            block.append_child(_text("]"))
            return True
        if not opener.active:
            block.append_child(_text("]"))
            self.brackets = opener.previous
            return True
        is_image = opener.image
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
                title = ""
                ok = True
                if self.pos > 0 and self.subject[self.pos - 1] in " \t\n" and self.peek() in ('"', "'", "("):
                    t = self.parse_link_title()
                    if t is None:
                        ok = False
                    else:
                        title = t
                        self.spnl()
                if ok and self.peek() == ")":
                    self.pos += 1
                    matched = True
            if not matched:
                self.pos = savepos
        if not matched:
            beforelabel = self.pos
            n = self.parse_link_label()
            reflabel = None
            if n > 2:
                reflabel = self.subject[beforelabel:beforelabel + n]
            elif not opener.bracket_after:
                reflabel = self.subject[opener.index:startpos]
            if n == 0:
                self.pos = savepos
            if reflabel:
                link = self.refmap.get(normalize_reference(reflabel[1:-1]))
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
                tmp.unlink()
                node.append_child(tmp)
                tmp = nxt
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
            return True
        self.brackets = opener.previous
        self.pos = startpos
        block.append_child(_text("]"))
        return True
