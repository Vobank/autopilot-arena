"""Inline parsing for cmconv (CommonMark 0.31.2)."""
import re
import unicodedata
from html.entities import html5

ESCAPABLE = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"

_ENTITY = r"&(?:#[xX][0-9a-fA-F]{1,6};|#[0-9]{1,7};|[A-Za-z][A-Za-z0-9]{1,31};)"
RE_ENTITY = re.compile(_ENTITY)
RE_UNESCAPE = re.compile(r"\\[!-/:-@\[-`{-~]|" + _ENTITY)

_TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
_ATTRNAME = r"[a-zA-Z_:][a-zA-Z0-9:._-]*"
_ATTRVALUE = r"(?:[^\"'=<>`\x00-\x20]+|'[^']*'|\"[^\"]*\")"
_ATTR = r"(?:\s+" + _ATTRNAME + r"(?:\s*=\s*" + _ATTRVALUE + r")?)"
OPENTAG = r"<" + _TAGNAME + _ATTR + r"*\s*/?>"
CLOSETAG = r"</" + _TAGNAME + r"\s*>"
RE_HTML_TAG = re.compile(
    "(?:" + OPENTAG + "|" + CLOSETAG + r"|<!--(?:>|->|[\s\S]*?-->)|<\?[\s\S]*?\?>"
    r"|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)", re.ASCII)
RE_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")
RE_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>")
RE_LABEL = re.compile(r"\[(?:[^\\\[\]]|\\.){0,999}\]", re.S)
RE_TITLE = re.compile(
    r"\"(?:\\.|[^\"\\\x00])*\"|'(?:\\.|[^'\\\x00])*'|\((?:\\.|[^()\\\x00])*\)", re.S)
RE_ANGLE_DEST = re.compile(r"<(?:[^<>\n\\\x00]|\\.)*>", re.S)
RE_TEXT = re.compile(r"[^\n\\`*_\[\]!<&]+")
RE_TICKS = re.compile(r"`+")
RE_SPNL = re.compile(r"[ \t]*(?:\n[ \t]*)?")
RE_EOL = re.compile(r"[ \t]*(?:\n|$)")
RE_WS_RUN = re.compile(r"[ \t\r\n\f\v]+")
STRIP = " \t\r\n\f\v"


def _entity_text(m):
    s = m.group(0)
    if s[1] == "#":
        try:
            n = int(s[3:-1], 16) if s[2] in "xX" else int(s[2:-1])
        except ValueError:
            return s
        if n == 0 or n > 0x10FFFF or 0xD800 <= n <= 0xDFFF:
            return "\ufffd"
        return chr(n)
    return html5.get(s[1:], s)


def unescape_string(s):
    if "\\" not in s and "&" not in s:
        return s

    def rep(m):
        t = m.group(0)
        if t[0] == "\\":
            return t[1]
        return _entity_text(m)
    return RE_UNESCAPE.sub(rep, s)


def normalize_label(s):
    return RE_WS_RUN.sub(" ", s.strip(STRIP)).casefold()


def _is_ws(c):
    return c in "\t\n\x0c\r" or unicodedata.category(c) == "Zs"


def _is_punct(c):
    if c in ESCAPABLE:
        return True
    cat = unicodedata.category(c)
    return cat[0] in "PS"


class N:
    __slots__ = ("t", "lit", "dest", "title", "first", "last", "prev", "next", "parent")

    def __init__(self, t, lit=""):
        self.t = t
        self.lit = lit
        self.dest = None
        self.title = None
        self.first = self.last = self.prev = self.next = self.parent = None

    def append(self, c):
        c.unlink()
        c.parent = self
        if self.last:
            self.last.next = c
            c.prev = self.last
        else:
            self.first = c
        self.last = c

    def unlink(self):
        if self.prev:
            self.prev.next = self.next
        elif self.parent:
            self.parent.first = self.next
        if self.next:
            self.next.prev = self.prev
        elif self.parent:
            self.parent.last = self.prev
        self.parent = self.prev = self.next = None

    def insert_after(self, sib):
        sib.unlink()
        sib.next = self.next
        if self.next:
            self.next.prev = sib
        sib.prev = self
        self.next = sib
        sib.parent = self.parent
        if not sib.next:
            sib.parent.last = sib


class Delim:
    __slots__ = ("cc", "num", "orig", "node", "prev", "next", "can_open", "can_close")


class Bracket:
    __slots__ = ("node", "prev", "prev_delim", "index", "image", "active", "bracket_after")


def parse_reference(s, refmap):
    """Parse a link reference definition at the start of s; return chars consumed."""
    p = InlineParser(s, refmap)
    return p.parse_reference()


class InlineParser:
    def __init__(self, subject, refmap):
        self.subject = subject
        self.pos = 0
        self.refmap = refmap
        self.delims = None
        self.brackets = None
        self.root = None

    # ---- helpers
    def peek(self):
        return self.subject[self.pos] if self.pos < len(self.subject) else ""

    def spnl(self):
        m = RE_SPNL.match(self.subject, self.pos)
        self.pos = m.end()
        return True

    def parse_label_len(self):
        m = RE_LABEL.match(self.subject, self.pos)
        if not m:
            return 0
        self.pos = m.end()
        return m.end() - m.start()

    def parse_dest(self):
        s = self.subject
        if self.peek() == "<":
            m = RE_ANGLE_DEST.match(s, self.pos)
            if not m:
                return None
            self.pos = m.end()
            return unescape_string(m.group(0)[1:-1])
        start = self.pos
        depth = 0
        n = len(s)
        while self.pos < n:
            c = s[self.pos]
            if c == "\\" and self.pos + 1 < n and s[self.pos + 1] in ESCAPABLE:
                self.pos += 2
            elif c == "(":
                depth += 1
                self.pos += 1
            elif c == ")":
                if depth < 1:
                    break
                depth -= 1
                self.pos += 1
            elif c == " " or ord(c) < 0x20 or ord(c) == 0x7F:
                break
            else:
                self.pos += 1
        if self.pos == start and self.peek() != ")":
            return None
        if depth != 0:
            return None
        return unescape_string(s[start:self.pos])

    def parse_title(self):
        m = RE_TITLE.match(self.subject, self.pos)
        if not m:
            return None
        self.pos = m.end()
        return unescape_string(m.group(0)[1:-1])

    def parse_reference(self):
        s = self.subject
        start = self.pos
        n = self.parse_label_len()
        if n == 0:
            return 0
        raw = s[start:start + n]
        if self.peek() != ":":
            return 0
        self.pos += 1
        self.spnl()
        bracketed = self.peek() == "<"
        dest = self.parse_dest()
        if dest is None or (dest == "" and not bracketed):
            return 0
        before = self.pos
        self.spnl()
        title = None
        if self.pos != before:
            title = self.parse_title()
        if title is None:
            self.pos = before
        at_end = RE_EOL.match(s, self.pos)
        if not at_end:
            if title is None:
                return 0
            title = None
            self.pos = before
            at_end = RE_EOL.match(s, self.pos)
            if not at_end:
                return 0
        self.pos = at_end.end()
        label = normalize_label(raw[1:-1])
        if label == "":
            return 0
        if label not in self.refmap:
            self.refmap[label] = (dest, title)
        return self.pos - start

    # ---- main
    def run(self):
        self.root = N("root")
        n = len(self.subject)
        while self.pos < n:
            self.parse_inline()
        self.process_emphasis(None)
        return self.root

    def text(self, s):
        self.root.append(N("text", s))

    def parse_inline(self):
        s = self.subject
        c = s[self.pos]
        if c == "\n":
            self.newline()
        elif c == "\\":
            self.backslash()
        elif c == "`":
            self.backticks()
        elif c == "*" or c == "_":
            self.delimiter(c)
        elif c == "[":
            self.open_bracket(False)
        elif c == "!":
            if s[self.pos + 1:self.pos + 2] == "[":
                self.open_bracket(True)
            else:
                self.pos += 1
                self.text("!")
        elif c == "]":
            self.close_bracket()
        elif c == "<":
            self.angle()
        elif c == "&":
            m = RE_ENTITY.match(s, self.pos)
            if m:
                self.pos = m.end()
                self.text(_entity_text(m))
            else:
                self.pos += 1
                self.text("&")
        else:
            m = RE_TEXT.match(s, self.pos)
            self.pos = m.end()
            self.text(m.group(0))

    def skip_spaces(self):
        s = self.subject
        while self.pos < len(s) and s[self.pos] == " ":
            self.pos += 1

    def newline(self):
        self.pos += 1
        last = self.root.last
        if last is not None and last.t == "text" and last.lit.endswith(" "):
            hard = last.lit.endswith("  ")
            last.lit = last.lit.rstrip(" ")
            self.root.append(N("hardbreak" if hard else "softbreak"))
        else:
            self.root.append(N("softbreak"))
        self.skip_spaces()

    def backslash(self):
        s = self.subject
        self.pos += 1
        nxt = s[self.pos:self.pos + 1]
        if nxt == "\n":
            self.pos += 1
            self.root.append(N("hardbreak"))
            self.skip_spaces()
        elif nxt and nxt in ESCAPABLE:
            self.pos += 1
            self.text(nxt)
        else:
            self.text("\\")

    def backticks(self):
        s = self.subject
        m = RE_TICKS.match(s, self.pos)
        ticks = m.group(0)
        after = m.end()
        pos = after
        while True:
            m2 = RE_TICKS.search(s, pos)
            if not m2:
                break
            if len(m2.group(0)) == len(ticks):
                content = s[after:m2.start()].replace("\n", " ")
                if (len(content) >= 2 and content[0] == " " and content[-1] == " "
                        and content.strip(" ") != ""):
                    content = content[1:-1]
                self.root.append(N("code", content))
                self.pos = m2.end()
                return
            pos = m2.end()
        self.pos = after
        self.text(ticks)

    def delimiter(self, cc):
        s = self.subject
        start = self.pos
        n = len(s)
        while self.pos < n and s[self.pos] == cc:
            self.pos += 1
        num = self.pos - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[self.pos] if self.pos < n else "\n"
        a_ws, a_p = _is_ws(after), _is_punct(after)
        b_ws, b_p = _is_ws(before), _is_punct(before)
        left = (not a_ws) and ((not a_p) or b_ws or b_p)
        right = (not b_ws) and ((not b_p) or a_ws or a_p)
        if cc == "_":
            can_open = left and ((not right) or b_p)
            can_close = right and ((not left) or a_p)
        else:
            can_open, can_close = left, right
        node = N("text", s[start:self.pos])
        self.root.append(node)
        if can_open or can_close:
            d = Delim()
            d.cc = cc
            d.num = d.orig = num
            d.node = node
            d.can_open = can_open
            d.can_close = can_close
            d.prev = self.delims
            d.next = None
            if self.delims:
                self.delims.next = d
            self.delims = d

    def remove_delim(self, d):
        if d.prev:
            d.prev.next = d.next
        if d.next is None:
            self.delims = d.prev
        else:
            d.next.prev = d.prev

    def process_emphasis(self, bottom):
        bottoms = {}
        closer = self.delims
        while closer is not None and closer.prev is not bottom:
            closer = closer.prev
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.cc, closer.can_open, closer.orig % 3)
            lim = bottoms.get(key, bottom)
            opener = closer.prev
            found = False
            while opener is not None and opener is not bottom and opener is not lim:
                odd = ((closer.can_open or opener.can_close) and closer.orig % 3 != 0
                       and (opener.orig + closer.orig) % 3 == 0)
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.prev
            old = closer
            if found:
                use = 2 if closer.num >= 2 and opener.num >= 2 else 1
                oi, ci = opener.node, closer.node
                opener.num -= use
                closer.num -= use
                oi.lit = oi.lit[:-use]
                ci.lit = ci.lit[:-use]
                emph = N("strong" if use == 2 else "emph")
                tmp = oi.next
                while tmp is not None and tmp is not ci:
                    nx = tmp.next
                    emph.append(tmp)
                    tmp = nx
                oi.insert_after(emph)
                d = closer.prev
                while d is not None and d is not opener:
                    p = d.prev
                    self.remove_delim(d)
                    d = p
                if opener.num == 0:
                    oi.unlink()
                    self.remove_delim(opener)
                if closer.num == 0:
                    ci.unlink()
                    nxt = closer.next
                    self.remove_delim(closer)
                    closer = nxt
            else:
                closer = closer.next
                bottoms[key] = old.prev
                if not old.can_open:
                    self.remove_delim(old)
        while self.delims is not None and self.delims is not bottom:
            self.remove_delim(self.delims)

    # ---- brackets
    def open_bracket(self, image):
        start = self.pos
        self.pos += 2 if image else 1
        node = N("text", "![" if image else "[")
        self.root.append(node)
        if self.brackets is not None:
            self.brackets.bracket_after = True
        b = Bracket()
        b.node = node
        b.prev = self.brackets
        b.prev_delim = self.delims
        b.index = self.pos
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def close_bracket(self):
        s = self.subject
        start = self.pos
        self.pos += 1
        opener = self.brackets
        if opener is None:
            self.text("]")
            return
        if not opener.active:
            self.text("]")
            self.brackets = opener.prev
            return
        is_image = opener.image
        save = self.pos
        matched = False
        dest = title = None
        if self.peek() == "(":
            self.pos += 1
            self.spnl()
            dest = self.parse_dest()
            if dest is not None:
                self.spnl()
                if self.pos > 0 and s[self.pos - 1] in " \t\n":
                    title = self.parse_title()
                self.spnl()
                if self.peek() == ")":
                    self.pos += 1
                    matched = True
            if not matched:
                self.pos = save
                dest = title = None
        if not matched:
            before = self.pos
            n = self.parse_label_len()
            label = None
            if n > 2:
                label = s[before + 1:before + n - 1]
            elif not opener.bracket_after:
                label = s[opener.index:start]
            if n == 0:
                self.pos = save
            if label:
                ref = self.refmap.get(normalize_label(label))
                if ref:
                    dest, title = ref
                    matched = True
        if matched:
            node = N("image" if is_image else "link")
            node.dest = dest
            node.title = title
            tmp = opener.node.next
            while tmp is not None:
                nx = tmp.next
                node.append(tmp)
                tmp = nx
            self.root.append(node)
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
            self.pos = start + 1
            self.text("]")

    def angle(self):
        s = self.subject
        m = RE_EMAIL.match(s, self.pos)
        if m:
            self.pos = m.end()
            n = N("link")
            n.dest = "mailto:" + m.group(1)
            n.append(N("text", m.group(1)))
            self.root.append(n)
            return
        m = RE_AUTOLINK.match(s, self.pos)
        if m:
            self.pos = m.end()
            n = N("link")
            n.dest = m.group(1)
            n.append(N("text", m.group(1)))
            self.root.append(n)
            return
        m = RE_HTML_TAG.match(s, self.pos)
        if m:
            self.pos = m.end()
            self.root.append(N("html_inline", m.group(0)))
            return
        self.pos += 1
        self.text("<")


def parse_inlines(content, refmap):
    return InlineParser(content.strip(STRIP), refmap).run()
