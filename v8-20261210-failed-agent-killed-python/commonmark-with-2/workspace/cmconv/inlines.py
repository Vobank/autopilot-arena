"""Inline parsing: emphasis, links, code spans, raw HTML, entities, ..."""

import re
import unicodedata
from html.entities import html5

from .nodes import Node

ESCAPABLE = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
RE_UNESCAPE = re.compile(
    r"\\([!-/:-@\[-`{-~])"
    r"|&(#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});")
RE_ENTITY = re.compile(
    r"&(#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});")
RE_TITLE = re.compile(
    r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\)", re.S)
RE_LABEL = re.compile(r"\[(?:[^\\\[\]]|\\.){0,999}\]", re.S)
RE_TICKS = re.compile(r"`+")
RE_MAIN = re.compile(r"[^\n\\`&_*\[\]<!]+")
RE_SPNL = re.compile(r"[ \t]*(?:\n[ \t]*)?")
RE_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9]"
    r"(?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")
RE_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>")
_ATTR = (r"(?:\s+[a-zA-Z_:][a-zA-Z0-9:._-]*"
         r"(?:\s*=\s*(?:[^\"'=<>`\x00-\x20]+|'[^']*'|\"[^\"]*\"))?)")
OPENTAG = r"<[A-Za-z][A-Za-z0-9-]*" + _ATTR + r"*\s*/?>"
CLOSETAG = r"</[A-Za-z][A-Za-z0-9-]*\s*>"
RE_HTMLTAG = re.compile(
    "(?:" + OPENTAG + "|" + CLOSETAG + r"|<!-->|<!--->|<!--[\s\S]*?-->"
    r"|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)")
RE_LINE_END = re.compile(r" *(?:\n|$)")


def decode_entity(body):
    """Decode the inside of an entity (without & and ;); None if unknown."""
    if body[0] == "#":
        if body[1] in "xX":
            code = int(body[2:], 16)
        else:
            code = int(body[1:])
        if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            return "\ufffd"
        return chr(code)
    return html5.get(body + ";")


def _unescape_sub(m):
    if m.group(1) is not None:
        return m.group(1)
    dec = decode_entity(m.group(2))
    return dec if dec is not None else m.group(0)


def unescape_string(s):
    """Process backslash escapes and entities in `s`."""
    if "\\" not in s and "&" not in s:
        return s
    return RE_UNESCAPE.sub(_unescape_sub, s)


_URL_SAFE = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    ";/?:@&=+$,-_.!~*'()#")
_HEX = frozenset("0123456789abcdefABCDEF")


def normalize_uri(s):
    """Percent-encode characters not allowed in a URL, keeping %XX."""
    out = []
    n = len(s)
    i = 0
    while i < n:
        c = s[i]
        if c in _URL_SAFE:
            out.append(c)
        elif c == "%" and i + 2 < n + 0 and s[i + 1] in _HEX and s[i + 2] in _HEX:
            out.append(c)
        else:
            out.append("".join("%%%02X" % b for b in c.encode("utf-8", "surrogatepass")))
        i += 1
    return "".join(out)


def normalize_label(s):
    """Normalize a link label for matching (case fold, collapse space)."""
    return " ".join(s.strip(" \t\n").split()).casefold() if s.strip() else ""


def _is_ws(c):
    return c in " \t\n\r\f\v" or unicodedata.category(c) == "Zs"


def _is_punct(c):
    return unicodedata.category(c)[0] in "PS"


class _Delim:
    __slots__ = ("cc", "numdelims", "origdelims", "node", "previous", "next",
                 "can_open", "can_close")


class _Bracket:
    __slots__ = ("node", "previous", "previous_delim", "index", "image",
                 "active", "bracket_after")


class InlineParser:
    """Parses the string content of paragraphs and headings into inlines."""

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
        self.pos = RE_SPNL.match(self.subject, self.pos).end()

    def parse_link_label(self):
        m = RE_LABEL.match(self.subject, self.pos)
        if not m:
            return 0
        self.pos = m.end()
        return m.end() - m.start()

    def parse_link_destination(self, allow_empty=False):
        s = self.subject
        n = len(s)
        pos = self.pos
        if pos < n and s[pos] == "<":
            i = pos + 1
            while i < n:
                c = s[i]
                if c == ">":
                    self.pos = i + 1
                    return unescape_string(s[pos + 1:i])
                if c == "\n" or c == "<":
                    return None
                if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
                    i += 2
                else:
                    i += 1
            return None
        i = pos
        depth = 0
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
                if depth < 1:
                    break
                depth -= 1
            elif c <= " " or c == "\x7f":
                break
            i += 1
        if depth != 0:
            return None
        if i == pos and not (allow_empty and i < n and s[i] == ")"):
            return None
        self.pos = i
        return unescape_string(s[pos:i])

    def parse_link_title(self):
        m = RE_TITLE.match(self.subject, self.pos)
        if m:
            self.pos = m.end()
            return unescape_string(m.group()[1:-1])
        return None

    def parse_reference(self, s):
        """Parse a link reference definition at the start of `s`.

        Returns the number of characters consumed (0 if none)."""
        self.subject = s
        self.pos = 0
        if self.parse_link_label() == 0:
            return 0
        rawlabel = s[:self.pos]
        if self.peek() != ":":
            return 0
        self.pos += 1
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
            self.pos = beforetitle
        m = RE_LINE_END.match(s, self.pos)
        if m is None:
            if title == "":
                return 0
            title = ""
            self.pos = beforetitle
            m = RE_LINE_END.match(s, self.pos)
            if m is None:
                return 0
        self.pos = m.end()
        label = normalize_label(rawlabel[1:-1])
        if not label:
            return 0
        if label not in self.refmap:
            self.refmap[label] = (dest, title)
        return self.pos

    # -- inline constructs -----------------------------------------------
    def parse_inlines(self, block):
        self.subject = block.string_content.strip(" \t\n")
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        while self.parse_inline(block):
            pass
        self.process_emphasis(None)

    @staticmethod
    def _text(s):
        node = Node("text")
        node.literal = s
        return node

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
                block.append_child(self._text("<"))
        elif c == "&":
            self.parse_entity(block)
        else:
            m = RE_MAIN.match(s, self.pos)
            self.pos = m.end()
            block.append_child(self._text(m.group()))
        return True

    def parse_newline(self, block):
        self.pos += 1
        last = block.last_child
        hard = False
        if last is not None and last.type == "text" and last.literal.endswith(" "):
            hard = last.literal.endswith("  ")
            last.literal = last.literal.rstrip(" ")
            if last.literal == "":
                last.unlink()
        block.append_child(Node("linebreak" if hard else "softbreak"))
        s = self.subject
        while self.pos < len(s) and s[self.pos] == " ":
            self.pos += 1

    def parse_backslash(self, block):
        s = self.subject
        self.pos += 1
        if self.pos < len(s) and s[self.pos] == "\n":
            self.pos += 1
            block.append_child(Node("linebreak"))
            while self.pos < len(s) and s[self.pos] == " ":
                self.pos += 1
        elif self.pos < len(s) and s[self.pos] in ESCAPABLE:
            block.append_child(self._text(s[self.pos]))
            self.pos += 1
        else:
            block.append_child(self._text("\\"))

    def parse_backticks(self, block):
        s = self.subject
        m = RE_TICKS.match(s, self.pos)
        opener = m.group()
        after = m.end()
        i = after
        while True:
            m2 = RE_TICKS.search(s, i)
            if m2 is None:
                self.pos = after
                block.append_child(self._text(opener))
                return
            if m2.end() - m2.start() == len(opener):
                content = s[after:m2.start()].replace("\n", " ")
                if (len(content) > 2 or len(content) == 2) and content[0] == " " \
                        and content[-1] == " " and content.strip(" "):
                    content = content[1:-1]
                node = Node("code")
                node.literal = content
                block.append_child(node)
                self.pos = m2.end()
                return
            i = m2.end()

    def parse_entity(self, block):
        m = RE_ENTITY.match(self.subject, self.pos)
        if m:
            dec = decode_entity(m.group(1))
            if dec is not None:
                self.pos = m.end()
                block.append_child(self._text(dec))
                return
        self.pos += 1
        block.append_child(self._text("&"))

    def parse_autolink(self, block):
        s = self.subject
        m = RE_EMAIL.match(s, self.pos)
        if m:
            node = Node("link")
            node.destination = "mailto:" + m.group(1)
            node.title = ""
            node.append_child(self._text(m.group(1)))
            block.append_child(node)
            self.pos = m.end()
            return True
        m = RE_AUTOLINK.match(s, self.pos)
        if m:
            node = Node("link")
            node.destination = m.group(1)
            node.title = ""
            node.append_child(self._text(m.group(1)))
            block.append_child(node)
            self.pos = m.end()
            return True
        return False

    def parse_html_tag(self, block):
        m = RE_HTMLTAG.match(self.subject, self.pos)
        if m is None:
            return False
        node = Node("html_inline")
        node.literal = m.group()
        block.append_child(node)
        self.pos = m.end()
        return True

    # -- delimiters ------------------------------------------------------
    def scan_delims(self, c):
        s = self.subject
        start = self.pos
        i = start
        while i < len(s) and s[i] == c:
            i += 1
        num = i - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[i] if i < len(s) else "\n"
        after_ws = _is_ws(after)
        after_p = _is_punct(after)
        before_ws = _is_ws(before)
        before_p = _is_punct(before)
        left = (not after_ws) and (not after_p or before_ws or before_p)
        right = (not before_ws) and (not before_p or after_ws or after_p)
        if c == "_":
            can_open = left and (not right or before_p)
            can_close = right and (not left or after_p)
        else:
            can_open, can_close = left, right
        self.pos = i
        return num, can_open, can_close

    def handle_delim(self, c, block):
        num, can_open, can_close = self.scan_delims(c)
        node = self._text(c * num)
        block.append_child(node)
        if can_open or can_close:
            d = _Delim()
            d.cc = c
            d.numdelims = d.origdelims = num
            d.node = node
            d.previous = self.delimiters
            d.next = None
            if d.previous is not None:
                d.previous.next = d
            d.can_open = can_open
            d.can_close = can_close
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
            key = (closer.cc, closer.can_open, closer.origdelims % 3)
            bottom = bottoms.get(key, stack_bottom)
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
                emph = Node("strong" if use == 2 else "emph")
                tmp = oi.next
                while tmp is not None and tmp is not ci:
                    nxt = tmp.next
                    emph.append_child(tmp)
                    tmp = nxt
                oi.insert_after(emph)
                # drop delimiters between opener and closer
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
        while self.delimiters is not stack_bottom and self.delimiters is not None:
            self.remove_delimiter(self.delimiters)

    # -- brackets --------------------------------------------------------
    def push_bracket(self, node, image):
        if self.brackets is not None:
            self.brackets.bracket_after = True
        b = _Bracket()
        b.node = node
        b.previous = self.brackets
        b.previous_delim = self.delimiters
        b.index = self.pos
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def parse_open_bracket(self, block):
        self.pos += 1
        node = self._text("[")
        block.append_child(node)
        self.push_bracket(node, False)

    def parse_bang(self, block):
        self.pos += 1
        if self.peek() == "[":
            self.pos += 1
            node = self._text("![")
            block.append_child(node)
            self.push_bracket(node, True)
        else:
            block.append_child(self._text("!"))

    def parse_close_bracket(self, block):
        s = self.subject
        startpos = self.pos
        self.pos += 1
        opener = self.brackets
        if opener is None:
            block.append_child(self._text("]"))
            return
        if not opener.active:
            block.append_child(self._text("]"))
            self.brackets = opener.previous
            return
        is_image = opener.image
        savepos = self.pos
        dest = title = None
        matched = False
        if self.peek() == "(":
            self.pos += 1
            self.spnl()
            dest = self.parse_link_destination(True)
            if dest is not None:
                before = self.pos
                self.spnl()
                title = None
                if self.pos > before:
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
                reflabel = s[beforelabel + 1:beforelabel + n - 1]
            elif not opener.bracket_after:
                reflabel = s[opener.index:startpos]
            if n == 0:
                self.pos = savepos
            if reflabel:
                ref = self.refmap.get(normalize_label(reflabel))
                if ref is not None:
                    dest, title = ref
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
            self.pos = startpos + 1
            block.append_child(self._text("]"))
