"""Inline parsing: emphasis, links, code spans, autolinks, raw HTML, entities."""

import re
import unicodedata
from html.entities import html5 as _HTML5

from .node import Node

ESCAPABLE = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
_WS = r"[ \t\n\r\f\v]"
_ENTITY_RE = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
_UNESCAPE_RE = re.compile(r"\\[!-/:-@\[-`{-~]|" + _ENTITY_RE)
_ENTITY_ONLY = re.compile(_ENTITY_RE)

_TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
_ATTRNAME = r"[A-Za-z_:][A-Za-z0-9_.:-]*"
_ATTRVAL = r"(?:[^ \t\n\r\f\v\"'=<>`]+|'[^']*'|\"[^\"]*\")"
_ATTR = r"(?:" + _WS + r"+" + _ATTRNAME + r"(?:" + _WS + r"*=" + _WS + r"*" + _ATTRVAL + r")?)"
OPEN_TAG = r"<" + _TAGNAME + _ATTR + r"*" + _WS + r"*/?>"
CLOSE_TAG = r"</" + _TAGNAME + _WS + r"*>"
_HTML_INLINE = re.compile(
    "(?:" + OPEN_TAG + "|" + CLOSE_TAG
    + r"|<!--(?:-?>|[\s\S]*?-->)"
    + r"|<\?[\s\S]*?\?>"
    + r"|<![A-Za-z][^>]*>"
    + r"|<!\[CDATA\[[\s\S]*?\]\]>)"
)
_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^\x00-\x20<>]*)>")
_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9]"
    r"(?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>"
)
_TEXT_RUN = re.compile(r"[^\n`\[\]\\!<&*_]+")
_SPACE_RE = re.compile(r"[ \t\r\n]+")
_SAFE_URL = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    ";/?:@&=+$,-_.!~*'()#"
)
_HEX = set("0123456789abcdefABCDEF")


def decode_entity(m):
    """Return the text for a matched entity, or None if it is not valid."""
    s = m if isinstance(m, str) else m.group(0)
    body = s[1:-1]
    if body[0] == "#":
        try:
            cp = int(body[2:], 16) if body[1] in "xX" else int(body[1:])
        except ValueError:
            return None
        if cp == 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
            return "\ufffd"
        return chr(cp)
    return _HTML5.get(body + ";")


def _unescape_sub(m):
    s = m.group(0)
    if s[0] == "\\":
        return s[1]
    r = decode_entity(s)
    return s if r is None else r


def unescape_string(s):
    """Resolve backslash escapes and character references in ``s``."""
    if "\\" not in s and "&" not in s:
        return s
    return _UNESCAPE_RE.sub(_unescape_sub, s)


def escape_html(s):
    """Escape the four characters that are special in HTML text/attributes."""
    if "&" in s:
        s = s.replace("&", "&amp;")
    if "<" in s:
        s = s.replace("<", "&lt;")
    if ">" in s:
        s = s.replace(">", "&gt;")
    if '"' in s:
        s = s.replace('"', "&quot;")
    return s


def normalize_uri(uri):
    """Percent-encode a URL the way CommonMark reference output does."""
    out = []
    n = len(uri)
    i = 0
    while i < n:
        c = uri[i]
        if c in _SAFE_URL:
            out.append(c)
        elif c == "%" and i + 2 < n and uri[i + 1] in _HEX and uri[i + 2] in _HEX:
            out.append(c)
        else:
            for b in c.encode("utf-8", "replace"):
                out.append("%%%02X" % b)
        i += 1
    return "".join(out)


def normalize_label(label):
    """Normalise a link label for case-insensitive, whitespace-folded matching."""
    return _SPACE_RE.sub(" ", label.strip(" \t\r\n")).casefold()


def is_punct(c):
    """Unicode punctuation or symbol (CommonMark 0.31 definition) or ASCII punct."""
    return unicodedata.category(c)[0] in "PS"


def is_unicode_ws(c):
    return c in " \t\n\r\f\v" or unicodedata.category(c) == "Zs"


class Delimiter:
    __slots__ = ("cc", "numdelims", "origdelims", "node", "previous", "next",
                 "can_open", "can_close")


class Bracket:
    __slots__ = ("node", "previous", "previous_delimiter", "index", "image",
                 "active", "bracket_after")


class InlineParser:
    """Parses the text of one leaf block into inline nodes."""

    def __init__(self, refmap):
        self.refmap = refmap
        self.subject = ""
        self.pos = 0
        self.delimiters = None
        self.brackets = None

    # -- helpers -----------------------------------------------------------
    def peek(self):
        return self.subject[self.pos] if self.pos < len(self.subject) else None

    def spnl(self):
        """Skip spaces/tabs and at most one line ending."""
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

    def parse_label(self):
        """Parse ``[label]`` at pos; return its length (0 if none)."""
        s = self.subject
        n = len(s)
        p = self.pos
        if p >= n or s[p] != "[":
            return 0
        i = p + 1
        count = 0
        while i < n:
            c = s[i]
            if c == "\\" and i + 1 < n:
                i += 2
                count += 2
            elif c == "[":
                return 0
            elif c == "]":
                if count > 999:
                    return 0
                self.pos = i + 1
                return i - p + 1
            else:
                i += 1
                count += 1
            if count > 999:
                return 0
        return 0

    def parse_destination(self, allow_empty):
        """Parse a link destination; return the unescaped string or None."""
        s = self.subject
        n = len(s)
        p = self.pos
        if p < n and s[p] == "<":
            i = p + 1
            while i < n:
                c = s[i]
                if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
                    i += 2
                elif c == ">":
                    self.pos = i + 1
                    return unescape_string(s[p + 1:i])
                elif c == "\n" or c == "<":
                    return None
                else:
                    i += 1
            return None
        i = p
        depth = 0
        while i < n:
            c = s[i]
            if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
                i += 2
            elif c == "(":
                depth += 1
                if depth > 32:
                    return None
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
        if i == p and not allow_empty:
            return None
        self.pos = i
        return unescape_string(s[p:i])

    def parse_title(self):
        """Parse a link title at pos; return unescaped string or None."""
        s = self.subject
        n = len(s)
        p = self.pos
        if p >= n:
            return None
        open_c = s[p]
        if open_c == '"' or open_c == "'":
            close_c = open_c
        elif open_c == "(":
            close_c = ")"
        else:
            return None
        i = p + 1
        while i < n:
            c = s[i]
            if c == "\\" and i + 1 < n:
                i += 2
            elif c == close_c:
                self.pos = i + 1
                return unescape_string(s[p + 1:i])
            elif open_c == "(" and c == "(":
                return None
            else:
                i += 1
        return None

    # -- reference definitions --------------------------------------------
    def parse_reference(self, s, refmap):
        """Parse one link reference definition at the start of ``s``.

        Returns the number of characters consumed, or 0 if there is none.
        """
        self.subject = s
        self.pos = 0
        n = len(s)
        ln = self.parse_label()
        if ln == 0:
            return 0
        rawlabel = s[1:ln - 1]
        self.pos = ln
        if self.peek() != ":":
            return 0
        self.pos += 1
        self.spnl()
        dest = self.parse_destination(False)
        if dest is None:
            # "<>" is handled by parse_destination returning ''.
            return 0
        beforetitle = self.pos
        self.spnl()
        title = None
        if self.pos != beforetitle:
            title = self.parse_title()
        if title is None:
            title = ""
            self.pos = beforetitle

        def at_line_end(p):
            while p < n and s[p] in " \t":
                p += 1
            if p >= n:
                return n
            if s[p] == "\n":
                return p + 1
            return -1

        end = at_line_end(self.pos)
        if end < 0:
            if title == "" and self.pos == beforetitle:
                return 0
            self.pos = beforetitle
            end = at_line_end(self.pos)
            if end < 0:
                return 0
        label = normalize_label(rawlabel)
        if not label:
            return 0
        if label not in refmap:
            refmap[label] = (dest, title)
        return end

    # -- main loop ---------------------------------------------------------
    def parse(self, block):
        self.subject = block.content.strip(" \t\n")
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        n = len(self.subject)
        while self.pos < n:
            self.parse_inline(block)
        self.process_emphasis(None)

    def parse_inline(self, block):
        s = self.subject
        c = s[self.pos]
        if c == "\n":
            self.parse_newline(block)
        elif c == "\\":
            self.parse_backslash(block)
        elif c == "`":
            self.parse_backticks(block)
        elif c == "*" or c == "_":
            self.parse_delims(c, block)
        elif c == "[":
            self.parse_open_bracket(block)
        elif c == "!":
            self.parse_bang(block)
        elif c == "]":
            self.parse_close_bracket(block)
        elif c == "<":
            if not (self.parse_autolink(block) or self.parse_html(block)):
                self.pos += 1
                self.text(block, "<")
        elif c == "&":
            self.parse_entity(block)
        else:
            m = _TEXT_RUN.match(s, self.pos)
            self.pos = m.end()
            self.text(block, m.group(0))

    def text(self, block, literal):
        node = Node("text")
        node.literal = literal
        block.append_child(node)
        return node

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
        while self.pos < n and s[self.pos] == " ":
            self.pos += 1

    def parse_backslash(self, block):
        s = self.subject
        self.pos += 1
        if self.pos < len(s) and s[self.pos] == "\n":
            self.pos += 1
            block.append_child(Node("linebreak"))
        elif self.pos < len(s) and s[self.pos] in ESCAPABLE:
            self.text(block, s[self.pos])
            self.pos += 1
        else:
            self.text(block, "\\")

    def parse_backticks(self, block):
        s = self.subject
        n = len(s)
        start = self.pos
        i = start
        while i < n and s[i] == "`":
            i += 1
        ticks = s[start:i]
        count = i - start
        j = i
        while True:
            k = s.find("`", j)
            if k < 0:
                self.pos = i
                self.text(block, ticks)
                return
            e = k
            while e < n and s[e] == "`":
                e += 1
            if e - k == count:
                content = s[i:k].replace("\n", " ")
                if (len(content) > 2 or (len(content) == 2)) and content[0] == " " \
                        and content[-1] == " " and content.strip(" ") != "":
                    content = content[1:-1]
                node = Node("code")
                node.literal = content
                block.append_child(node)
                self.pos = e
                return
            j = e

    def parse_entity(self, block):
        m = _ENTITY_ONLY.match(self.subject, self.pos)
        if m:
            r = decode_entity(m.group(0))
            if r is not None:
                self.pos = m.end()
                self.text(block, r)
                return
        self.pos += 1
        self.text(block, "&")

    def parse_autolink(self, block):
        s = self.subject
        m = _EMAIL.match(s, self.pos)
        if m:
            dest = m.group(1)
            node = Node("link")
            node.destination = normalize_uri("mailto:" + dest)
            self.pos = m.end()
        else:
            m = _AUTOLINK.match(s, self.pos)
            if not m:
                return False
            dest = m.group(1)
            node = Node("link")
            node.destination = normalize_uri(dest)
            self.pos = m.end()
        self.text(node, dest)
        block.append_child(node)
        return True

    def parse_html(self, block):
        m = _HTML_INLINE.match(self.subject, self.pos)
        if not m:
            return False
        self.pos = m.end()
        node = Node("html_inline")
        node.literal = m.group(0)
        block.append_child(node)
        return True

    # -- emphasis ----------------------------------------------------------
    def scan_delims(self, cc):
        s = self.subject
        n = len(s)
        start = self.pos
        i = start
        while i < n and s[i] == cc:
            i += 1
        numdelims = i - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[i] if i < n else "\n"
        after_ws = is_unicode_ws(after)
        after_p = is_punct(after)
        before_ws = is_unicode_ws(before)
        before_p = is_punct(before)
        left = (not after_ws) and (not after_p or before_ws or before_p)
        right = (not before_ws) and (not before_p or after_ws or after_p)
        if cc == "_":
            can_open = left and (not right or before_p)
            can_close = right and (not left or after_p)
        else:
            can_open = left
            can_close = right
        self.pos = i
        return numdelims, can_open, can_close

    def parse_delims(self, cc, block):
        numdelims, can_open, can_close = self.scan_delims(cc)
        node = self.text(block, cc * numdelims)
        if can_open or can_close:
            d = Delimiter()
            d.cc = cc
            d.numdelims = d.origdelims = numdelims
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

    def remove_delimiters_between(self, bottom, top):
        if bottom.next is not top:
            bottom.next = top
            top.previous = bottom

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
                self.remove_delimiters_between(opener, closer)
                if opener.numdelims == 0:
                    oi.unlink()
                    self.remove_delimiter(opener)
                if closer.numdelims == 0:
                    ci.unlink()
                    tmpd = closer.next
                    self.remove_delimiter(closer)
                    closer = tmpd
            else:
                closer = closer.next
                openers_bottom[key] = old_closer.previous
                if not old_closer.can_open:
                    self.remove_delimiter(old_closer)
        while self.delimiters is not None and self.delimiters is not stack_bottom:
            self.remove_delimiter(self.delimiters)

    # -- links and images --------------------------------------------------
    def add_bracket(self, node, index, image):
        if self.brackets is not None:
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

    def parse_open_bracket(self, block):
        start = self.pos
        self.pos += 1
        node = self.text(block, "[")
        self.add_bracket(node, start, False)

    def parse_bang(self, block):
        start = self.pos
        self.pos += 1
        if self.peek() == "[":
            self.pos += 1
            node = self.text(block, "![")
            self.add_bracket(node, start + 1, True)
        else:
            self.text(block, "!")

    def parse_close_bracket(self, block):
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            self.text(block, "]")
            return
        if not opener.active:
            self.text(block, "]")
            self.brackets = opener.previous
            return
        is_image = opener.image
        savepos = self.pos
        matched = False
        dest = title = None
        s = self.subject
        if self.peek() == "(":
            self.pos += 1
            self.spnl()
            dest = self.parse_destination(True)
            if dest is not None:
                before = self.pos
                self.spnl()
                title = ""
                if self.pos != before:
                    t = self.parse_title()
                    if t is not None:
                        title = t
                        self.spnl()
                    else:
                        self.pos = before
                        self.spnl()
                if self.peek() == ")":
                    self.pos += 1
                    matched = True
            if not matched:
                self.pos = savepos
        if not matched:
            beforelabel = self.pos
            n = self.parse_label()
            reflabel = None
            if n > 2:
                reflabel = s[beforelabel + 1:beforelabel + n - 1]
            elif not opener.bracket_after:
                reflabel = s[opener.index + 1:startpos - 1]
            if n == 0:
                self.pos = savepos
            if reflabel is not None:
                link = self.refmap.get(normalize_label(reflabel))
                if link is not None:
                    dest, title = link
                    matched = True
        if matched:
            node = Node("image" if is_image else "link")
            node.destination = normalize_uri(dest)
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
            self.text(block, "]")


def parse_inlines(root, refmap):
    """Fill every paragraph/heading under ``root`` with inline children."""
    parser = InlineParser(refmap)
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in ("paragraph", "heading"):
            parser.parse(node)
        else:
            c = node.first_child
            while c is not None:
                stack.append(c)
                c = c.next
