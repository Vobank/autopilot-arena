"""Inline parsing and rendering."""
import re
import unicodedata
from bisect import bisect_left
from html.entities import html5

ASCII_PUNCT = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
ESCAPABLE = set(ASCII_PUNCT)

ENTITY_RE_S = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
ENTITY_RE = re.compile(ENTITY_RE_S)
UNESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])|(" + ENTITY_RE_S + ")")


def decode_entity(ent):
    """ent includes & and ;. Returns decoded string or None."""
    if ent[1] == "#":
        if ent[2] in "xX":
            cp = int(ent[3:-1], 16)
        else:
            cp = int(ent[2:-1])
        if cp == 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
            return "\ufffd"
        return chr(cp)
    return html5.get(ent[1:])


def _unescape_repl(m):
    if m.group(1):
        return m.group(1)
    d = decode_entity(m.group(2))
    return d if d is not None else m.group(2)


def unescape_string(s):
    if "\\" not in s and "&" not in s:
        return s
    return UNESCAPE_RE.sub(_unescape_repl, s)


def escape_html(s):
    if "&" in s:
        s = s.replace("&", "&amp;")
    if "<" in s:
        s = s.replace("<", "&lt;")
    if ">" in s:
        s = s.replace(">", "&gt;")
    if '"' in s:
        s = s.replace('"', "&quot;")
    return s


_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789;/?:@&=+$,-_.!~*'()#")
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
            out.append("".join("%%%02X" % b for b in c.encode("utf-8", "surrogatepass")))
        i += 1
    return "".join(out)


def normalize_label(s):
    return re.sub(r"[ \t\r\n]+", " ", s.strip(" \t\r\n")).casefold()


def is_punct(ch):
    return ch in ESCAPABLE or unicodedata.category(ch)[0] in "PS"


def is_ws(ch):
    return ch in "\t\n\f\r" or unicodedata.category(ch) == "Zs"


# ---- link destination / title / label parsing (shared with block refdefs)

_DEST_BR = re.compile(r"<(?:[^<>\n\\]|\\.)*>", re.S)
_LABEL = re.compile(r"\[(?:[^\\\[\]]|\\.)*\]", re.S)
_TITLE_D = re.compile(r'"(?:[^"\\]|\\.)*"', re.S)
_TITLE_S = re.compile(r"'(?:[^'\\]|\\.)*'", re.S)
_TITLE_P = re.compile(r"\((?:[^()\\]|\\.)*\)", re.S)


def parse_dest(s, p):
    """Returns (url, newpos) or None."""
    n = len(s)
    if p < n and s[p] == "<":
        m = _DEST_BR.match(s, p)
        if not m:
            return None
        return unescape_string(m.group()[1:-1]), m.end()
    depth = 0
    i = p
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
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
    return unescape_string(s[p:i]), i


def parse_title(s, p):
    if p >= len(s):
        return None
    c = s[p]
    rx = _TITLE_D if c == '"' else _TITLE_S if c == "'" else _TITLE_P if c == "(" else None
    if rx is None:
        return None
    m = rx.match(s, p)
    if not m:
        return None
    return unescape_string(m.group()[1:-1]), m.end()


def parse_label(s, p):
    """Returns end position (after ']') of link label at p, or None."""
    m = _LABEL.match(s, p)
    if not m:
        return None
    if m.end() - p > 1001:
        return None
    if not m.group()[1:-1].strip(" \t\r\n"):
        return None
    return m.end()


# ---- inline nodes

class N:
    __slots__ = ("t", "lit", "parent", "prev", "next", "first", "last", "dest", "title")

    def __init__(self, t, lit=None):
        self.t = t
        self.lit = lit
        self.parent = self.prev = self.next = self.first = self.last = None
        self.dest = self.title = None

    def append(self, c):
        c.unlink()
        c.parent = self
        if self.last:
            self.last.next = c
            c.prev = self.last
            self.last = c
        else:
            self.first = self.last = c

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

    def insert_after(self, s):
        s.unlink()
        s.prev = self
        s.next = self.next
        if self.next:
            self.next.prev = s
        else:
            self.parent.last = s
        self.next = s
        s.parent = self.parent


class Delim:
    __slots__ = ("cc", "num", "orig", "node", "prev", "next", "can_open", "can_close")


class Bracket:
    __slots__ = ("node", "prev", "prev_delim", "index", "image", "active", "bracket_after")


_TEXT = re.compile(r"[^\n\\`*_\[\]!<&]+")
_TICKS = re.compile(r"`+")
_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>")
_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")
_ATTR = r"(?:\s+[a-zA-Z_:][a-zA-Z0-9:._-]*(?:\s*=\s*(?:[^\"'=<>`\x00-\x20]+|'[^']*'|\"[^\"]*\"))?)"
OPEN_TAG = r"<[A-Za-z][A-Za-z0-9-]*" + _ATTR + r"*\s*/?>"
CLOSE_TAG = r"</[A-Za-z][A-Za-z0-9-]*\s*>"
_HTML_INLINE = re.compile(
    "(?:" + OPEN_TAG + "|" + CLOSE_TAG + r"|<!-->|<!--->|<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)")


class InlineParser:
    def __init__(self, s, refmap):
        self.s = s
        self.pos = 0
        self.refmap = refmap
        self.root = N("root")
        self.delims = None
        self.brackets = None
        self._bt = None

    def text(self, lit):
        self.root.append(N("text", lit))

    def parse(self):
        s = self.s
        n = len(s)
        while self.pos < n:
            self.parse_one()
        self.process_emphasis(None)
        return self.root

    def parse_one(self):
        s = self.s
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
            if self.pos + 1 < len(s) and s[self.pos + 1] == "[":
                self.open_bracket(True)
            else:
                self.text("!")
                self.pos += 1
        elif c == "]":
            self.close_bracket()
        elif c == "<":
            if not (self.autolink() or self.html_inline()):
                self.text("<")
                self.pos += 1
        elif c == "&":
            m = ENTITY_RE.match(s, self.pos)
            d = decode_entity(m.group()) if m else None
            if d is not None:
                self.text(d)
                self.pos = m.end()
            else:
                self.text("&")
                self.pos += 1
        else:
            m = _TEXT.match(s, self.pos)
            self.text(m.group())
            self.pos = m.end()

    def newline(self):
        s = self.s
        last = self.root.last
        hard = False
        if last is not None and last.t == "text" and last.lit.endswith(" "):
            hard = last.lit.endswith("  ")
            last.lit = last.lit.rstrip(" ")
        self.root.append(N("linebreak" if hard else "softbreak"))
        self.pos += 1
        n = len(s)
        while self.pos < n and s[self.pos] in " \t":
            self.pos += 1

    def backslash(self):
        s = self.s
        nxt = s[self.pos + 1] if self.pos + 1 < len(s) else None
        if nxt == "\n":
            self.root.append(N("linebreak"))
            self.pos += 2
            n = len(s)
            while self.pos < n and s[self.pos] in " \t":
                self.pos += 1
        elif nxt is not None and nxt in ESCAPABLE:
            self.text(nxt)
            self.pos += 2
        else:
            self.text("\\")
            self.pos += 1

    def backticks(self):
        s = self.s
        m = _TICKS.match(s, self.pos)
        run = m.group()
        n = len(run)
        after = m.end()
        if self._bt is None:
            bt = {}
            for mm in _TICKS.finditer(s):
                bt.setdefault(len(mm.group()), []).append(mm.start())
            self._bt = bt
        lst = self._bt.get(n)
        if lst:
            i = bisect_left(lst, after)
            if i < len(lst):
                st = lst[i]
                content = s[after:st].replace("\n", " ")
                if len(content) > 1 and content[0] == " " and content[-1] == " " and content.strip(" ") != "":
                    content = content[1:-1]
                self.root.append(N("code", content))
                self.pos = st + n
                return
        self.text(run)
        self.pos = after

    def delimiter(self, c):
        s = self.s
        start = self.pos
        n = len(s)
        i = start
        while i < n and s[i] == c:
            i += 1
        num = i - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[i] if i < n else "\n"
        a_ws, b_ws = is_ws(after), is_ws(before)
        a_p, b_p = is_punct(after), is_punct(before)
        left = not a_ws and (not a_p or b_ws or b_p)
        right = not b_ws and (not b_p or a_ws or a_p)
        if c == "_":
            can_open = left and (not right or b_p)
            can_close = right and (not left or a_p)
        else:
            can_open, can_close = left, right
        self.pos = i
        node = N("text", s[start:i])
        self.root.append(node)
        d = Delim()
        d.cc = c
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
            lim = bottoms.get(key)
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
            if not found:
                closer = closer.next
                bottoms[key] = old.prev
                if not old.can_open:
                    self.remove_delim(old)
            else:
                use = 2 if closer.num >= 2 and opener.num >= 2 else 1
                oi, ci = opener.node, closer.node
                opener.num -= use
                closer.num -= use
                oi.lit = oi.lit[:len(oi.lit) - use]
                ci.lit = ci.lit[:len(ci.lit) - use]
                emph = N("emph" if use == 1 else "strong")
                tmp = oi.next
                while tmp is not None and tmp is not ci:
                    nx = tmp.next
                    emph.append(tmp)
                    tmp = nx
                oi.insert_after(emph)
                if opener.next is not closer:
                    opener.next = closer
                    closer.prev = opener
                if opener.num == 0:
                    oi.unlink()
                    self.remove_delim(opener)
                if closer.num == 0:
                    ci.unlink()
                    tmp = closer.next
                    self.remove_delim(closer)
                    closer = tmp
        while self.delims is not None and self.delims is not bottom:
            self.remove_delim(self.delims)

    def open_bracket(self, image):
        start = self.pos
        self.pos += 2 if image else 1
        node = N("text", "![" if image else "[")
        self.root.append(node)
        if self.brackets:
            self.brackets.bracket_after = True
        b = Bracket()
        b.node = node
        b.prev = self.brackets
        b.prev_delim = self.delims
        b.index = start + (2 if image else 1)  # start of link text
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def close_bracket(self):
        s = self.s
        n = len(s)
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            self.text("]")
            return
        if not opener.active:
            self.brackets = opener.prev
            self.text("]")
            return
        is_image = opener.image
        matched = False
        dest = title = None
        p = self.pos
        if p < n and s[p] == "(":
            q = p + 1
            while q < n and s[q] in " \t\n":
                q += 1
            r = parse_dest(s, q)
            if r is not None:
                d, q2 = r
                q = q2
                q3 = q
                while q3 < n and s[q3] in " \t\n":
                    q3 += 1
                t = None
                if q3 > q:
                    rt = parse_title(s, q3)
                    if rt is not None:
                        t, q3 = rt
                        while q3 < n and s[q3] in " \t\n":
                            q3 += 1
                if q3 < n and s[q3] == ")":
                    matched = True
                    dest, title = d, t
                    self.pos = q3 + 1
        if not matched:
            label = None
            e = parse_label(s, startpos) if startpos < n and s[startpos] == "[" else None
            if e is not None and e - startpos > 2:
                label = s[startpos + 1:e - 1]
                after = e
            elif not opener.bracket_after:
                label = s[opener.index:startpos - 1]
                after = e if e is not None else startpos
            else:
                after = startpos
            if label:
                ref = self.refmap.get(normalize_label(label))
                if ref is not None:
                    matched = True
                    dest, title = ref
                    self.pos = after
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
            self.pos = startpos
            self.text("]")

    def autolink(self):
        s = self.s
        m = _EMAIL.match(s, self.pos)
        if m:
            node = N("link")
            node.dest = "mailto:" + m.group(1)
            node.append(N("text", m.group(1)))
            self.root.append(node)
            self.pos = m.end()
            return True
        m = _AUTOLINK.match(s, self.pos)
        if m:
            node = N("link")
            node.dest = m.group(1)
            node.append(N("text", m.group(1)))
            self.root.append(node)
            self.pos = m.end()
            return True
        return False

    def html_inline(self):
        m = _HTML_INLINE.match(self.s, self.pos)
        if m:
            self.root.append(N("html_inline", m.group()))
            self.pos = m.end()
            return True
        return False


def _plain(node, out):
    c = node.first
    while c is not None:
        t = c.t
        if t == "text" or t == "code":
            out.append(escape_html(c.lit))
        elif t == "softbreak" or t == "linebreak":
            out.append("\n")
        elif t in ("emph", "strong", "link", "image"):
            _plain(c, out)
        c = c.next


def _render(node, out):
    c = node.first
    while c is not None:
        t = c.t
        if t == "text":
            out.append(escape_html(c.lit))
        elif t == "softbreak":
            out.append("\n")
        elif t == "linebreak":
            out.append("<br />\n")
        elif t == "code":
            out.append("<code>" + escape_html(c.lit) + "</code>")
        elif t == "html_inline":
            out.append(c.lit)
        elif t == "emph":
            out.append("<em>")
            _render(c, out)
            out.append("</em>")
        elif t == "strong":
            out.append("<strong>")
            _render(c, out)
            out.append("</strong>")
        elif t == "link":
            out.append('<a href="' + escape_html(normalize_uri(c.dest)) + '"')
            if c.title:
                out.append(' title="' + escape_html(c.title) + '"')
            out.append(">")
            _render(c, out)
            out.append("</a>")
        elif t == "image":
            out.append('<img src="' + escape_html(normalize_uri(c.dest)) + '" alt="')
            _plain(c, out)
            out.append('"')
            if c.title:
                out.append(' title="' + escape_html(c.title) + '"')
            out.append(" />")
        c = c.next


def render_inlines(content, refmap):
    root = InlineParser(content, refmap).parse()
    out = []
    _render(root, out)
    return "".join(out)
