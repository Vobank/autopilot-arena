import re
import unicodedata
from html.entities import html5

from .node import Node

ASCII_PUNCT = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
ESCAPABLE = set(ASCII_PUNCT)

_ENTITY = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
RE_ENTITY = re.compile(_ENTITY)
RE_UNESCAPE = re.compile(r"\\[" + re.escape(ASCII_PUNCT) + r"]|" + _ENTITY)

WS = r"[ \t\n\x0b\x0c\r]"
_tagname = r"[A-Za-z][A-Za-z0-9-]*"
_attrname = r"[a-zA-Z_:][a-zA-Z0-9:._-]*"
_unq = r"[^\"'=<>`\x00-\x20]+"
_attrval = "(?:" + _unq + r"|'[^']*'|\"[^\"]*\")"
_attr = WS + "+" + _attrname + "(?:" + WS + "*=" + WS + "*" + _attrval + ")?"
OPENTAG = "<" + _tagname + "(?:" + _attr + ")*" + WS + r"*/?>"
CLOSETAG = "</" + _tagname + WS + "*>"
RE_HTMLTAG = re.compile(
    "(?:" + OPENTAG + "|" + CLOSETAG + r"|<!-->|<!--->|<!--[\s\S]*?-->|<\?[\s\S]*?\?>"
    r"|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)")

RE_AUTOLINK = re.compile(r"<[A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*>")
RE_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")
RE_TEXT = re.compile(r"[^\n\\`*_\[\]!<&]+")
RE_LABEL = re.compile(r"\[(?:[^\\\[\]]|\\.){0,1000}\]", re.S)
RE_TITLE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|\((?:\\.|[^()\\])*\)', re.S)
RE_BRACKET_DEST = re.compile(r"<(?:[^<>\n\\]|\\.)*>")


def decode_entity(m):
    e = m.group(0)
    if e[1] == "#":
        try:
            code = int(e[3:-1], 16) if e[2] in "xX" else int(e[2:-1])
        except ValueError:
            return e
        if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            return "\ufffd"
        return chr(code)
    return html5.get(e[1:], e)


def _unesc(m):
    s = m.group(0)
    if s[0] == "\\":
        return s[1]
    return decode_entity(m)


def unescape_string(s):
    if "\\" not in s and "&" not in s:
        return s
    return RE_UNESCAPE.sub(_unesc, s)


def normalize_label(s):
    return " ".join(s[1:-1].split()).casefold()


def is_ws(c):
    return c in "\t\n\x0b\x0c\r" or unicodedata.category(c) == "Zs"


def is_punct(c):
    return c in ESCAPABLE or unicodedata.category(c)[0] in "PS"


class Delim:
    __slots__ = ("cc", "numdelims", "origdelims", "node", "previous", "next",
                 "can_open", "can_close")


class Bracket:
    __slots__ = ("node", "previous", "previous_delimiter", "index", "image",
                 "active", "bracket_after")


class InlineParser:
    def __init__(self, refmap):
        self.refmap = refmap
        self.s = ""
        self.pos = 0
        self.delimiters = None
        self.brackets = None

    # ---- helpers for links
    def spnl(self):
        s = self.s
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
        m = RE_LABEL.match(self.s, self.pos)
        if not m:
            return 0
        n = m.end() - m.start()
        if n > 1001:
            return 0
        return n

    def parse_dest(self):
        s = self.s
        m = RE_BRACKET_DEST.match(s, self.pos)
        if m:
            self.pos = m.end()
            return unescape_string(m.group(0)[1:-1])
        start = self.pos
        p = start
        depth = 0
        n = len(s)
        while p < n:
            c = s[p]
            if c == "\\" and p + 1 < n and s[p + 1] in ESCAPABLE:
                p += 2
            elif c == "(":
                depth += 1
                p += 1
                if depth > 32:
                    return None
            elif c == ")":
                if depth == 0:
                    break
                depth -= 1
                p += 1
            elif c == " " or ord(c) < 0x20 or ord(c) == 0x7f:
                break
            else:
                p += 1
        if depth != 0:
            return None
        if p == start and not (p < n and s[p] == ")"):
            return None
        self.pos = p
        return unescape_string(s[start:p])

    def parse_title(self):
        m = RE_TITLE.match(self.s, self.pos)
        if not m:
            return None
        self.pos = m.end()
        return unescape_string(m.group(0)[1:-1])

    def parse_reference(self, s, refmap):
        self.s = s
        self.pos = 0
        n = self.parse_label()
        if n == 0:
            return 0
        rawlabel = s[:n]
        if not rawlabel[1:-1].strip():
            return 0
        self.pos = n
        if self.pos >= len(s) or s[self.pos] != ":":
            return 0
        self.pos += 1
        self.spnl()
        dest = self.parse_dest()
        if dest is None:
            return 0
        before = self.pos
        self.spnl()
        title = None
        if self.pos != before:
            title = self.parse_title()
            if title is None:
                self.pos = before
        at_end = True
        m = re.compile(r"[ \t]*(?:\n|$)").match(s, self.pos)
        if not m:
            if title is None:
                at_end = False
            else:
                title = None
                self.pos = before
                m = re.compile(r"[ \t]*(?:\n|$)").match(s, self.pos)
                if not m:
                    at_end = False
        if not at_end:
            return 0
        self.pos = m.end()
        label = normalize_label(rawlabel)
        if label and label not in refmap:
            refmap[label] = (dest, title or "")
        return self.pos

    # ---- main
    def parse(self, block):
        self.s = block.content.strip(" \t\n")
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        n = len(self.s)
        while self.pos < n:
            self.parse_inline(block)
        self.process_emphasis(None)

    def text(self, block, t):
        nd = Node("text")
        nd.literal = t
        block.append_child(nd)
        return nd

    def parse_inline(self, block):
        s = self.s
        c = s[self.pos]
        if c == "\n":
            self.pos += 1
            last = block.last_child
            if last and last.type == "text" and last.literal.endswith(" "):
                hard = last.literal.endswith("  ")
                last.literal = last.literal.rstrip(" ")
                block.append_child(Node("linebreak" if hard else "softbreak"))
            else:
                block.append_child(Node("softbreak"))
            while self.pos < len(s) and s[self.pos] in " \t":
                self.pos += 1
        elif c == "\\":
            self.pos += 1
            if self.pos < len(s) and s[self.pos] == "\n":
                self.pos += 1
                block.append_child(Node("linebreak"))
                while self.pos < len(s) and s[self.pos] in " \t":
                    self.pos += 1
            elif self.pos < len(s) and s[self.pos] in ESCAPABLE:
                self.text(block, s[self.pos])
                self.pos += 1
            else:
                self.text(block, "\\")
        elif c == "`":
            self.code_span(block)
        elif c == "*" or c == "_":
            self.delim_run(block, c)
        elif c == "[":
            self.pos += 1
            nd = self.text(block, "[")
            self.add_bracket(nd, self.pos, False)
        elif c == "!":
            self.pos += 1
            if self.pos < len(s) and s[self.pos] == "[":
                self.pos += 1
                nd = self.text(block, "![")
                self.add_bracket(nd, self.pos, True)
            else:
                self.text(block, "!")
        elif c == "]":
            self.close_bracket(block)
        elif c == "<":
            m = RE_AUTOLINK.match(s, self.pos)
            if m:
                dest = m.group(0)[1:-1]
                nd = Node("link")
                nd.dest = dest
                self.text(nd, dest)
                block.append_child(nd)
                self.pos = m.end()
                return
            m = RE_EMAIL.match(s, self.pos)
            if m:
                dest = m.group(1)
                nd = Node("link")
                nd.dest = "mailto:" + dest
                self.text(nd, dest)
                block.append_child(nd)
                self.pos = m.end()
                return
            m = RE_HTMLTAG.match(s, self.pos)
            if m:
                nd = Node("html_inline")
                nd.literal = m.group(0)
                block.append_child(nd)
                self.pos = m.end()
                return
            self.pos += 1
            self.text(block, "<")
        elif c == "&":
            m = RE_ENTITY.match(s, self.pos)
            if m:
                self.text(block, decode_entity(m))
                self.pos = m.end()
            else:
                self.pos += 1
                self.text(block, "&")
        else:
            m = RE_TEXT.match(s, self.pos)
            self.text(block, m.group(0))
            self.pos = m.end()

    def code_span(self, block):
        s = self.s
        start = self.pos
        p = start
        while p < len(s) and s[p] == "`":
            p += 1
        n = p - start
        q = p
        while True:
            q = s.find("`", q)
            if q < 0:
                self.pos = p
                self.text(block, "`" * n)
                return
            e = q
            while e < len(s) and s[e] == "`":
                e += 1
            if e - q == n:
                content = s[p:q].replace("\n", " ")
                if (len(content) >= 2 and content[0] == " " and content[-1] == " "
                        and content.strip(" ")):
                    content = content[1:-1]
                nd = Node("code")
                nd.literal = content
                block.append_child(nd)
                self.pos = e
                return
            q = e

    def delim_run(self, block, c):
        s = self.s
        start = self.pos
        p = start
        while p < len(s) and s[p] == c:
            p += 1
        n = p - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[p] if p < len(s) else "\n"
        aws, bws = is_ws(after), is_ws(before)
        ap, bp = is_punct(after), is_punct(before)
        left = not aws and (not ap or bws or bp)
        right = not bws and (not bp or aws or ap)
        if c == "_":
            can_open = left and (not right or bp)
            can_close = right and (not left or ap)
        else:
            can_open, can_close = left, right
        self.pos = p
        nd = self.text(block, c * n)
        d = Delim()
        d.cc = c
        d.numdelims = d.origdelims = n
        d.node = nd
        d.previous = self.delimiters
        d.next = None
        if d.previous:
            d.previous.next = d
        d.can_open = can_open
        d.can_close = can_close
        self.delimiters = d

    def remove_delim(self, d):
        if d.previous:
            d.previous.next = d.next
        if d.next:
            d.next.previous = d.previous
        else:
            self.delimiters = d.previous

    def process_emphasis(self, bottom):
        bottoms = {}
        closer = self.delimiters
        while closer and closer.previous is not bottom:
            closer = closer.previous
        while closer:
            if not closer.can_close:
                closer = closer.next
                continue
            opener = closer.previous
            found = False
            key = (closer.cc, closer.can_open, closer.origdelims % 3)
            lim = bottoms.get(key)
            while opener and opener is not bottom and opener is not lim:
                odd = ((closer.can_open or opener.can_close)
                       and closer.origdelims % 3 != 0
                       and (opener.origdelims + closer.origdelims) % 3 == 0)
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.previous
            old = closer
            if found:
                use = 2 if closer.numdelims >= 2 and opener.numdelims >= 2 else 1
                oi, ci = opener.node, closer.node
                opener.numdelims -= use
                closer.numdelims -= use
                oi.literal = oi.literal[:-use]
                ci.literal = ci.literal[:-use]
                emph = Node("strong" if use == 2 else "emph")
                tmp = oi.next
                while tmp and tmp is not ci:
                    nx = tmp.next
                    emph.append_child(tmp)
                    tmp = nx
                oi.insert_after(emph)
                if opener.next is not closer:
                    opener.next = closer
                    closer.previous = opener
                if opener.numdelims == 0:
                    oi.unlink()
                    self.remove_delim(opener)
                if closer.numdelims == 0:
                    ci.unlink()
                    nxt = closer.next
                    self.remove_delim(closer)
                    closer = nxt
            else:
                closer = closer.next
                bottoms[key] = old.previous
                if not old.can_open:
                    self.remove_delim(old)
        while self.delimiters is not None and self.delimiters is not bottom:
            self.remove_delim(self.delimiters)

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

    def close_bracket(self, block):
        s = self.s
        startpos = self.pos
        self.pos += 1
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
        if self.pos < len(s) and s[self.pos] == "(":
            self.pos += 1
            self.spnl()
            dest = self.parse_dest()
            if dest is not None:
                before = self.pos
                self.spnl()
                title = ""
                ok = True
                if self.pos != before:
                    t = self.parse_title()
                    if t is not None:
                        title = t
                        self.spnl()
                if self.pos < len(s) and s[self.pos] == ")":
                    self.pos += 1
                    matched = True
            if not matched:
                self.pos = savepos
        if not matched:
            beforelabel = self.pos
            n = self.parse_label()
            reflabel = None
            if n > 2:
                reflabel = s[beforelabel:beforelabel + n]
            elif not opener.bracket_after:
                reflabel = s[opener.index - 1:startpos + 1]
            if n == 0:
                self.pos = savepos
            else:
                self.pos = beforelabel + n
            if reflabel:
                ref = self.refmap.get(normalize_label(reflabel))
                if ref:
                    dest, title = ref
                    matched = True
        if matched:
            nd = Node("image" if is_image else "link")
            nd.dest = dest
            nd.title = title or ""
            tmp = opener.node.next
            while tmp:
                nx = tmp.next
                nd.append_child(tmp)
                tmp = nx
            block.append_child(nd)
            self.process_emphasis(opener.previous_delimiter)
            self.brackets = opener.previous
            opener.node.unlink()
            if not is_image:
                b = self.brackets
                while b:
                    if not b.image:
                        b.active = False
                    b = b.previous
        else:
            self.brackets = opener.previous
            self.pos = startpos + 1
            self.text(block, "]")
