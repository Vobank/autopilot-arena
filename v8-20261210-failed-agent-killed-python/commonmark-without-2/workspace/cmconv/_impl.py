"""CommonMark 0.31.2 parser and HTML renderer (standard library only)."""
import re
import unicodedata
from html.entities import html5

# ---------------------------------------------------------------- nodes


class Node:
    def __init__(self, t):
        self.t = t
        self.parent = self.prev = self.next = self.first = self.last = None
        self.open = True
        self.last_line_blank = False
        self.checked = False
        self.parts = []
        self.literal = ""
        self.info = ""
        self.level = 0
        self.fenced = False
        self.fence_char = ""
        self.fence_len = 0
        self.fence_offset = 0
        self.html_type = 0
        self.list_data = None
        self.dest = ""
        self.title = None
        self.line = 0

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

    def children(self):
        c = self.first
        while c:
            n = c.next
            yield c
            c = n


# ---------------------------------------------------------------- helpers

ESCAPABLE = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
ENTITY_RE = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
UNESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])|(" + ENTITY_RE + ")")


def decode_entity(e):
    body = e[1:-1]
    if body[0] == "#":
        try:
            n = int(body[2:], 16) if body[1] in "xX" else int(body[1:])
        except ValueError:
            return e
        if n == 0 or n > 0x10FFFF or 0xD800 <= n <= 0xDFFF:
            return "\ufffd"
        return chr(n)
    r = html5.get(body + ";")
    return r if r is not None else e


def _unesc(m):
    if m.group(1):
        return m.group(1)
    return decode_entity(m.group(2))


def unescape_string(s):
    if "\\" not in s and "&" not in s:
        return s
    return UNESCAPE_RE.sub(_unesc, s)


def esc(s):
    if "&" in s:
        s = s.replace("&", "&amp;")
    if "<" in s:
        s = s.replace("<", "&lt;")
    if ">" in s:
        s = s.replace(">", "&gt;")
    if '"' in s:
        s = s.replace('"', "&quot;")
    return s


_SAFE = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789;/?:@&=+$,-_.!~*'()#"
)
_HEX = set("0123456789abcdefABCDEF")


def normalize_uri(s):
    out = []
    n = len(s)
    i = 0
    while i < n:
        c = s[i]
        if c in _SAFE:
            out.append(c)
        elif c == "%" and len(s) > i + 2 and s[i + 1] in _HEX and s[i + 2] in _HEX:
            out.append(c)
        else:
            for b in c.encode("utf-8", "surrogatepass"):
                out.append("%%%02X" % b)
        i += 1
    return "".join(out)


def normalize_label(s):
    return re.sub(r"[ \t\r\n]+", " ", s.strip(" \t\r\n")).casefold()


def is_punct(c):
    if c in ESCAPABLE:
        return True
    return unicodedata.category(c)[0] in "PS"


def is_uni_space(c):
    return c in "\t\n\f\r" or unicodedata.category(c) == "Zs"


LABEL_RE = re.compile(r"\[(?:[^\\\[\]]|\\.){0,1000}\]", re.S)
TITLE_RE = re.compile(
    r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\)", re.S
)
SPNL_RE = re.compile(r"[ \t]*(?:\n[ \t]*)?")
EOL_RE = re.compile(r"[ \t]*(?:\n|\Z)")


def parse_destination(s, pos):
    """Return (dest, newpos) or None. Unescaped result."""
    n = len(s)
    if pos < n and s[pos] == "<":
        i = pos + 1
        while i < n:
            c = s[i]
            if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
                i += 2
            elif c == "\n" or c == "<":
                return None
            elif c == ">":
                return unescape_string(s[pos + 1:i]), i + 1
            else:
                i += 1
        return None
    i = pos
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
            if depth < 1:
                break
            depth -= 1
            i += 1
        elif c <= " " or c == "\x7f":
            break
        else:
            i += 1
    if depth != 0:
        return None
    if i == pos and not (i < n and s[i] == ")"):
        return None
    return unescape_string(s[pos:i]), i


def parse_reference(s, refmap):
    m = LABEL_RE.match(s)
    if not m:
        return 0
    label = m.group(0)
    pos = m.end()
    if pos >= len(s) or s[pos] != ":":
        return 0
    pos += 1
    pos = SPNL_RE.match(s, pos).end()
    r = parse_destination(s, pos)
    if r is None:
        return 0
    dest, pos = r
    if dest == "" and s[pos - 1] != ">":
        return 0
    before = pos
    pos = SPNL_RE.match(s, pos).end()
    title = None
    if pos != before:
        t = TITLE_RE.match(s, pos)
        if t:
            title = unescape_string(t.group(0)[1:-1])
            pos = t.end()
    m = EOL_RE.match(s, pos) if title is not None else None
    if not m:
        title = None
        m = EOL_RE.match(s, before)
        if not m:
            return 0
    pos = m.end()
    nl = normalize_label(label[1:-1])
    if not nl:
        return 0
    if nl not in refmap:
        refmap[nl] = (dest, title)
    return pos


# ---------------------------------------------------------------- block parser

TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
ATTRNAME = r"[a-zA-Z_:][a-zA-Z0-9:._-]*"
ATTRVAL = r"(?:[^\"'=<>`\x00-\x20]+|'[^']*'|\"[^\"]*\")"
ATTR = r"(?:\s+" + ATTRNAME + r"(?:\s*=\s*" + ATTRVAL + r")?)"
OPENTAG = r"<" + TAGNAME + ATTR + r"*\s*/?>"
CLOSETAG = r"</" + TAGNAME + r"\s*>"
HTMLTAG = (
    "(?:" + OPENTAG + "|" + CLOSETAG + r"|<!-->|<!--->|<!--(?:(?!-->)[\s\S])*-->"
    r"|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)"
)
HTMLTAG_RE = re.compile(HTMLTAG)

BLOCK_NAMES = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|"
    "form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|"
    "menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|"
    "table|tbody|td|tfoot|th|thead|title|tr|track|ul"
)
HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:\s|>|\Z)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<\?"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + BLOCK_NAMES + r")(?:\s|/?>|\Z)", re.I),
    re.compile(r"(?:" + OPENTAG + "|" + CLOSETAG + r")\s*\Z", re.I),
]
HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]

RE_MAYBE_SPECIAL = re.compile(r"[#`~*+_=<>0-9-]")
RE_ATX = re.compile(r"#{1,6}(?:[ \t]+|\Z)")
RE_FENCE = re.compile(r"`{3,}(?!.*`)|~{3,}")
RE_CLOSE_FENCE = re.compile(r"(?:`{3,}|~{3,})(?=[ \t]*\Z)")
RE_SETEXT = re.compile(r"(?:=+|-+)[ \t]*\Z")
RE_THEMATIC = re.compile(r"(?:\*[ \t]*){3,}\Z|(?:_[ \t]*){3,}\Z|(?:-[ \t]*){3,}\Z")
RE_BULLET = re.compile(r"[*+-]")
RE_ORDERED = re.compile(r"(\d{1,9})([.)])")
RE_NONSPACE = re.compile(r"[^ \t\f\v\r\n]")


class ListData:
    __slots__ = ("ordered", "tight", "bullet", "start", "delim", "padding", "marker_offset")


def can_contain(t, child):
    if t in ("document", "block_quote", "item"):
        return child != "item"
    if t == "list":
        return child == "item"
    return False


def accepts_lines(t):
    return t in ("paragraph", "code_block", "html_block")


class BlockParser:
    def __init__(self):
        self.doc = Node("document")
        self.tip = self.doc
        self.oldtip = self.doc
        self.last_matched = self.doc
        self.refmap = {}
        self.line = ""
        self.offset = 0
        self.column = 0
        self.next_nonspace = 0
        self.next_nonspace_column = 0
        self.indent = 0
        self.indented = False
        self.blank = False
        self.partial_tab = False
        self.all_closed = True
        self.line_number = 0

    # -- scanning helpers
    def peek(self, i):
        return self.line[i] if i < len(self.line) else ""

    def find_next_nonspace(self):
        line = self.line
        i = self.offset
        cols = self.column
        n = len(line)
        while i < n:
            c = line[i]
            if c == " ":
                i += 1
                cols += 1
            elif c == "\t":
                i += 1
                cols += 4 - (cols % 4)
            else:
                break
        self.blank = i >= n
        self.next_nonspace = i
        self.next_nonspace_column = cols
        self.indent = cols - self.column
        self.indented = self.indent >= 4

    def advance_next_nonspace(self):
        self.offset = self.next_nonspace
        self.column = self.next_nonspace_column
        self.partial_tab = False

    def advance_offset(self, count, columns=False):
        line = self.line
        n = len(line)
        while count > 0 and self.offset < n:
            c = line[self.offset]
            if c == "\t":
                to_tab = 4 - (self.column % 4)
                if columns:
                    self.partial_tab = to_tab > count
                    adv = min(count, to_tab)
                    self.column += adv
                    if not self.partial_tab:
                        self.offset += 1
                    count -= adv
                else:
                    self.partial_tab = False
                    self.column += to_tab
                    self.offset += 1
                    count -= 1
            else:
                self.partial_tab = False
                self.offset += 1
                self.column += 1
                count -= 1

    def add_line(self):
        if self.partial_tab:
            self.offset += 1
            to_tab = 4 - (self.column % 4)
            self.tip.parts.append(" " * to_tab)
        self.tip.parts.append(self.line[self.offset:] + "\n")

    def add_child(self, t, offset):
        while not can_contain(self.tip.t, t):
            self.finalize(self.tip)
        n = Node(t)
        n.line = self.line_number
        self.tip.append(n)
        self.tip = n
        return n

    def close_unmatched(self):
        if not self.all_closed:
            while self.oldtip is not self.last_matched:
                p = self.oldtip.parent
                self.finalize(self.oldtip)
                self.oldtip = p
            self.all_closed = True

    # -- finalize
    def finalize(self, b):
        above = b.parent
        b.open = False
        self.tip = above
        t = b.t
        if t == "paragraph":
            content = "".join(b.parts)
            has = False
            while content[:1] == "[":
                pos = parse_reference(content, self.refmap)
                if not pos:
                    break
                content = content[pos:]
                has = True
            if has and not content.strip(" \t\n\r\f\v"):
                b.unlink()
            else:
                b.parts = [content]
        elif t == "code_block":
            content = "".join(b.parts)
            if b.fenced:
                nl = content.find("\n")
                b.info = unescape_string(content[:nl].strip())
                b.literal = content[nl + 1:]
            else:
                b.literal = re.sub(r"(\n *)+\Z", "\n", content)
        elif t == "html_block":
            b.literal = re.sub(r"(\n *)+\Z", "", "".join(b.parts))
        elif t == "list":
            b.list_data.tight = True
            item = b.first
            while item:
                if ends_with_blank(item) and item.next:
                    b.list_data.tight = False
                    break
                sub = item.first
                while sub:
                    if ends_with_blank(sub) and (item.next or sub.next):
                        b.list_data.tight = False
                        break
                    sub = sub.next
                if not b.list_data.tight:
                    break
                item = item.next

    # -- continuation
    def cont(self, c):
        t = c.t
        if t == "block_quote":
            if not self.indented and self.peek(self.next_nonspace) == ">":
                self.advance_next_nonspace()
                self.advance_offset(1)
                if self.peek(self.offset) in (" ", "\t"):
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == "item":
            ld = c.list_data
            if self.blank:
                if c.first is None:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= ld.marker_offset + ld.padding:
                self.advance_offset(ld.marker_offset + ld.padding, True)
            else:
                return 1
            return 0
        if t in ("heading", "thematic_break"):
            return 1
        if t == "code_block":
            if c.fenced:
                if self.indent <= 3 and self.peek(self.next_nonspace) == c.fence_char:
                    m = RE_CLOSE_FENCE.match(self.line, self.next_nonspace)
                    if m and len(m.group(0)) >= c.fence_len:
                        self.finalize(c)
                        return 2
                i = c.fence_offset
                while i > 0 and self.peek(self.offset) in (" ", "\t"):
                    self.advance_offset(1, True)
                    i -= 1
            else:
                if self.indent >= 4:
                    self.advance_offset(4, True)
                elif self.blank:
                    self.advance_next_nonspace()
                else:
                    return 1
            return 0
        if t == "html_block":
            return 1 if (self.blank and c.html_type in (6, 7)) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 0

    # -- block starts
    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        rest = self.line[self.next_nonspace:]
        d = ListData()
        d.tight = True
        d.marker_offset = self.indent
        m = RE_BULLET.match(rest)
        if m:
            d.ordered = False
            d.bullet = m.group(0)
            d.start = None
            d.delim = None
        else:
            m = RE_ORDERED.match(rest)
            if m and (container.t != "paragraph" or m.group(1) == "1"):
                d.ordered = True
                d.start = int(m.group(1))
                d.delim = m.group(2)
                d.bullet = None
            else:
                return None
        ml = len(m.group(0))
        nc = self.peek(self.next_nonspace + ml)
        if not (nc == "" or nc in (" ", "\t")):
            return None
        if container.t == "paragraph" and not RE_NONSPACE.search(rest[ml:]):
            return None
        self.advance_next_nonspace()
        self.advance_offset(ml, True)
        sc = self.column
        so = self.offset
        while True:
            self.advance_offset(1, True)
            nc = self.peek(self.offset)
            if not (self.column - sc < 5 and nc in (" ", "\t")):
                break
        blank_item = self.peek(self.offset) == ""
        spaces = self.column - sc
        if spaces >= 5 or spaces < 1 or blank_item:
            d.padding = ml + 1
            self.column = sc
            self.offset = so
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
        else:
            d.padding = ml + spaces
        return d

    def block_starts(self, container):
        """Return 0 (no match), 1 (container matched), 2 (leaf matched)."""
        line = self.line
        ns = self.next_nonspace
        ind = self.indented
        if not ind and self.peek(ns) == ">":
            self.advance_next_nonspace()
            self.advance_offset(1)
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote", ns)
            return 1
        rest = line[ns:]
        if not ind:
            m = RE_ATX.match(rest)
            if m:
                self.advance_next_nonspace()
                self.advance_offset(len(m.group(0)))
                self.close_unmatched()
                c = self.add_child("heading", ns)
                c.level = len(m.group(0).strip())
                s = line[self.offset:]
                s = re.sub(r"^[ \t]*#+[ \t]*\Z", "", s)
                s = re.sub(r"[ \t]+#+[ \t]*\Z", "", s)
                c.parts = [s]
                self.advance_offset(len(line) - self.offset)
                return 2
            m = RE_FENCE.match(rest)
            if m:
                fl = len(m.group(0))
                self.close_unmatched()
                c = self.add_child("code_block", ns)
                c.fenced = True
                c.fence_len = fl
                c.fence_char = m.group(0)[0]
                c.fence_offset = self.indent
                self.advance_next_nonspace()
                self.advance_offset(fl)
                return 2
            if rest[:1] == "<":
                for bt in range(1, 8):
                    if HTML_OPEN[bt].match(rest) and (
                        bt < 7
                        or (
                            container.t != "paragraph"
                            and not (not self.all_closed and not self.blank and self.tip.t == "paragraph")
                        )
                    ):
                        self.close_unmatched()
                        c = self.add_child("html_block", self.offset)
                        c.html_type = bt
                        return 2
            if container.t == "paragraph":
                m = RE_SETEXT.match(rest)
                if m:
                    self.close_unmatched()
                    content = "".join(container.parts)
                    while content[:1] == "[":
                        pos = parse_reference(content, self.refmap)
                        if not pos:
                            break
                        content = content[pos:]
                    if content.strip(" \t\n\r\f\v"):
                        h = Node("heading")
                        h.line = container.line
                        h.level = 1 if rest[0] == "=" else 2
                        h.parts = [content]
                        container.insert_after(h)
                        container.unlink()
                        self.tip = h
                        self.advance_offset(len(line) - self.offset)
                        return 2
                    container.parts = [content]
                    return 0
            if RE_THEMATIC.match(rest):
                self.close_unmatched()
                self.add_child("thematic_break", ns)
                self.advance_offset(len(line) - self.offset)
                return 2
        if not ind or container.t == "list":
            d = self.parse_list_marker(container)
            if d is not None:
                self.close_unmatched()
                if self.tip.t != "list" or not lists_match(self.tip.list_data, d):
                    c = self.add_child("list", ns)
                    c.list_data = d
                c = self.add_child("item", ns)
                c.list_data = d
                return 1
        if ind and self.tip.t != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child("code_block", self.offset)
            return 2
        return 0

    def incorporate_line(self, ln):
        self.oldtip = self.tip
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partial_tab = False
        self.line_number += 1
        self.line = ln
        self.all_closed = True
        container = self.doc
        while container.last is not None and container.last.open:
            container = container.last
            self.find_next_nonspace()
            r = self.cont(container)
            if r == 0:
                continue
            if r == 1:
                container = container.parent
                break
            return
        self.all_closed = container is self.oldtip
        self.last_matched = container
        matched_leaf = container.t != "paragraph" and accepts_lines(container.t)
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not RE_MAYBE_SPECIAL.match(ln, self.next_nonspace):
                self.advance_next_nonspace()
                break
            r = self.block_starts(container)
            if r == 1:
                container = self.tip
            elif r == 2:
                container = self.tip
                matched_leaf = True
            else:
                self.advance_next_nonspace()
                break
        if not self.all_closed and not self.blank and self.tip.t == "paragraph":
            self.add_line()
        else:
            self.close_unmatched()
            if self.blank and container.last:
                container.last.last_line_blank = True
            t = container.t
            llb = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.fenced)
                or (t == "item" and container.first is None and container.line == self.line_number)
            )
            c = container
            while c:
                c.last_line_blank = llb
                c = c.parent
            if accepts_lines(t):
                self.add_line()
                if t == "html_block" and 1 <= container.html_type <= 5:
                    if HTML_CLOSE[container.html_type].search(ln, self.offset):
                        self.finalize(container)
            elif self.offset < len(ln) and not self.blank:
                container = self.add_child("paragraph", self.offset)
                self.advance_next_nonspace()
                self.add_line()

    def parse(self, text):
        text = text.replace("\x00", "\ufffd")
        lines = re.split(r"\r\n|\n|\r", text)
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip:
            self.finalize(self.tip)
        stack = [self.doc]
        while stack:
            n = stack.pop()
            if n.t in ("paragraph", "heading"):
                InlineParser("".join(n.parts).strip(" \t\n\r\f\v"), self.refmap).parse(n)
            else:
                stack.extend(n.children())
        return self.doc


def lists_match(a, b):
    return a is not None and a.ordered == b.ordered and a.delim == b.delim and a.bullet == b.bullet


def ends_with_blank(b):
    while b:
        if b.last_line_blank:
            return True
        if not b.checked and b.t in ("list", "item"):
            b.checked = True
            b = b.last
        else:
            b.checked = True
            break
    return False


# ---------------------------------------------------------------- inline parser

RE_TEXT = re.compile(r"[^\n`\[\]\\!<&*_]+")
RE_TICKS = re.compile(r"`+")
RE_ENTITY = re.compile(ENTITY_RE)
RE_URI = re.compile(r"<[A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*>")
RE_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>"
)


class Delim:
    __slots__ = ("cc", "num", "orig", "node", "prev", "next", "can_open", "can_close")


class Bracket:
    __slots__ = ("node", "prev", "prev_delim", "index", "image", "active", "bracket_after")


def text_node(s):
    n = Node("text")
    n.literal = s
    return n


class InlineParser:
    def __init__(self, subject, refmap):
        self.s = subject
        self.pos = 0
        self.refmap = refmap
        self.delims = None
        self.brackets = None
        self.block = None

    def add(self, n):
        self.block.append(n)

    def parse(self, block):
        self.block = block
        s = self.s
        n = len(s)
        while self.pos < n:
            if not self.parse_inline():
                self.add(text_node(s[self.pos]))
                self.pos += 1
        self.process_emphasis(None)

    def parse_inline(self):
        s = self.s
        c = s[self.pos]
        if c == "\n":
            self.parse_newline()
        elif c == "\\":
            self.parse_backslash()
        elif c == "`":
            self.parse_backticks()
        elif c == "*" or c == "_":
            self.handle_delim(c)
        elif c == "[":
            self.pos += 1
            node = text_node("[")
            self.add(node)
            self.add_bracket(node, self.pos - 1, False)
        elif c == "!":
            self.pos += 1
            if self.pos < len(s) and s[self.pos] == "[":
                self.pos += 1
                node = text_node("![")
                self.add(node)
                self.add_bracket(node, self.pos - 1, True)
            else:
                self.add(text_node("!"))
        elif c == "]":
            self.parse_close_bracket()
        elif c == "<":
            return self.parse_autolink() or self.parse_html_tag()
        elif c == "&":
            return self.parse_entity()
        else:
            m = RE_TEXT.match(s, self.pos)
            self.add(text_node(m.group(0)))
            self.pos = m.end()
        return True

    def parse_newline(self):
        self.pos += 1
        last = self.block.last
        t = "softbreak"
        if last is not None and last.t == "text" and last.literal.endswith(" "):
            if last.literal.endswith("  "):
                t = "hardbreak"
            last.literal = last.literal.rstrip(" ")
        self.add(Node(t))
        s = self.s
        while self.pos < len(s) and s[self.pos] == " ":
            self.pos += 1

    def parse_backslash(self):
        s = self.s
        self.pos += 1
        if self.pos < len(s) and s[self.pos] == "\n":
            self.add(Node("hardbreak"))
            self.pos += 1
        elif self.pos < len(s) and s[self.pos] in ESCAPABLE:
            self.add(text_node(s[self.pos]))
            self.pos += 1
        else:
            self.add(text_node("\\"))

    def parse_backticks(self):
        s = self.s
        m = RE_TICKS.match(s, self.pos)
        ticks = m.group(0)
        after = m.end()
        p = after
        while True:
            m2 = RE_TICKS.search(s, p)
            if not m2:
                break
            if m2.group(0) == ticks:
                content = s[after:m2.start()].replace("\n", " ")
                if (
                    len(content) >= 2
                    and content[0] == " "
                    and content[-1] == " "
                    and content.strip(" ")
                ):
                    content = content[1:-1]
                n = Node("code")
                n.literal = content
                self.add(n)
                self.pos = m2.end()
                return
            p = m2.end()
        self.add(text_node(ticks))
        self.pos = after

    def parse_entity(self):
        m = RE_ENTITY.match(self.s, self.pos)
        if not m:
            return False
        self.add(text_node(decode_entity(m.group(0))))
        self.pos = m.end()
        return True

    def parse_autolink(self):
        s = self.s
        m = RE_EMAIL.match(s, self.pos)
        if m:
            n = Node("link")
            n.dest = "mailto:" + m.group(1)
            n.append(text_node(m.group(1)))
            self.add(n)
            self.pos = m.end()
            return True
        m = RE_URI.match(s, self.pos)
        if m:
            d = m.group(0)[1:-1]
            n = Node("link")
            n.dest = d
            n.append(text_node(d))
            self.add(n)
            self.pos = m.end()
            return True
        return False

    def parse_html_tag(self):
        m = HTMLTAG_RE.match(self.s, self.pos)
        if not m:
            return False
        n = Node("html_inline")
        n.literal = m.group(0)
        self.add(n)
        self.pos = m.end()
        return True

    # -- delimiters
    def handle_delim(self, c):
        s = self.s
        start = self.pos
        n = len(s)
        i = start
        while i < n and s[i] == c:
            i += 1
        num = i - start
        before = s[start - 1] if start > 0 else "\n"
        after = s[i] if i < n else "\n"
        a_ws = is_uni_space(after)
        a_p = is_punct(after)
        b_ws = is_uni_space(before)
        b_p = is_punct(before)
        left = not a_ws and (not a_p or b_ws or b_p)
        right = not b_ws and (not b_p or a_ws or a_p)
        if c == "_":
            can_open = left and (not right or b_p)
            can_close = right and (not left or a_p)
        else:
            can_open, can_close = left, right
        self.pos = i
        node = text_node(s[start:i])
        self.add(node)
        d = Delim()
        d.cc = c
        d.num = d.orig = num
        d.node = node
        d.prev = self.delims
        d.next = None
        d.can_open = can_open
        d.can_close = can_close
        if d.prev:
            d.prev.next = d
        self.delims = d

    def remove_delim(self, d):
        if d.prev:
            d.prev.next = d.next
        if d.next:
            d.next.prev = d.prev
        else:
            self.delims = d.prev

    def process_emphasis(self, bottom):
        ob = {}
        closer = self.delims
        while closer and closer.prev is not bottom:
            closer = closer.prev
        while closer:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.cc, (3 if closer.can_open else 0) + closer.orig % 3)
            lim = ob.get(key, bottom)
            opener = closer.prev
            found = False
            while opener is not None and opener is not bottom and opener is not lim:
                odd = (
                    (closer.can_open or opener.can_close)
                    and closer.orig % 3 != 0
                    and (opener.orig + closer.orig) % 3 == 0
                )
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.prev
            old = closer
            if not found:
                closer = closer.next
                ob[key] = old.prev
                if not old.can_open:
                    self.remove_delim(old)
                continue
            use = 2 if (closer.num >= 2 and opener.num >= 2) else 1
            oi = opener.node
            ci = closer.node
            opener.num -= use
            closer.num -= use
            oi.literal = oi.literal[:-use]
            ci.literal = ci.literal[:-use]
            emph = Node("strong" if use == 2 else "emph")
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
                nxt = closer.next
                self.remove_delim(closer)
                closer = nxt
        while self.delims is not None and self.delims is not bottom:
            self.remove_delim(self.delims)

    # -- brackets
    def add_bracket(self, node, index, image):
        if self.brackets is not None:
            self.brackets.bracket_after = True
        b = Bracket()
        b.node = node
        b.prev = self.brackets
        b.prev_delim = self.delims
        b.index = index
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def spnl(self):
        self.pos = SPNL_RE.match(self.s, self.pos).end()

    def parse_close_bracket(self):
        s = self.s
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            self.add(text_node("]"))
            return
        if not opener.active:
            self.add(text_node("]"))
            self.brackets = opener.prev
            return
        is_image = opener.image
        savepos = self.pos
        matched = False
        dest = title = None
        if self.pos < len(s) and s[self.pos] == "(":
            self.pos += 1
            self.spnl()
            r = parse_destination(s, self.pos)
            if r is not None:
                dest, self.pos = r
                before = self.pos
                self.spnl()
                title = None
                if self.pos != before:
                    t = TITLE_RE.match(s, self.pos)
                    if t:
                        title = unescape_string(t.group(0)[1:-1])
                        self.pos = t.end()
                self.spnl()
                if self.pos < len(s) and s[self.pos] == ")":
                    self.pos += 1
                    matched = True
            if not matched:
                self.pos = savepos
                dest = title = None
        if not matched:
            m = LABEL_RE.match(s, self.pos)
            n = m.end() - self.pos if m else 0
            reflabel = None
            if n > 2:
                reflabel = s[self.pos:self.pos + n]
                self.pos += n
            elif not opener.bracket_after:
                reflabel = s[opener.index:startpos]
                if n == 2:
                    self.pos += n
            elif n == 2:
                self.pos += n
            if reflabel:
                link = self.refmap.get(normalize_label(reflabel[1:-1]))
                if link:
                    dest, title = link
                    matched = True
            if not matched:
                self.pos = savepos
        if matched:
            node = Node("image" if is_image else "link")
            node.dest = dest
            node.title = title
            tmp = opener.node.next
            while tmp is not None:
                nx = tmp.next
                node.append(tmp)
                tmp = nx
            opener.node.insert_after(node)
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
            self.add(text_node("]"))


# ---------------------------------------------------------------- renderer


def plain_text(n):
    out = []
    c = n.first
    while c:
        if c.t in ("text", "code"):
            out.append(c.literal)
        elif c.t in ("softbreak", "hardbreak"):
            out.append("\n")
        elif c.t == "html_inline":
            pass
        else:
            out.append(plain_text(c))
        c = c.next
    return "".join(out)


class Renderer:
    def __init__(self):
        self.out = []
        self.last = "\n"

    def lit(self, s):
        if s:
            self.out.append(s)
            self.last = s[-1]

    def cr(self):
        if self.last != "\n":
            self.lit("\n")

    def inlines(self, n):
        c = n.first
        while c:
            self.inline(c)
            c = c.next

    def inline(self, n):
        t = n.t
        if t == "text":
            self.lit(esc(n.literal))
        elif t == "softbreak":
            self.lit("\n")
        elif t == "hardbreak":
            self.lit("<br />\n")
        elif t == "code":
            self.lit("<code>" + esc(n.literal) + "</code>")
        elif t == "html_inline":
            self.lit(n.literal)
        elif t == "emph":
            self.lit("<em>")
            self.inlines(n)
            self.lit("</em>")
        elif t == "strong":
            self.lit("<strong>")
            self.inlines(n)
            self.lit("</strong>")
        elif t == "link":
            a = '<a href="' + esc(normalize_uri(n.dest)) + '"'
            if n.title is not None:
                a += ' title="' + esc(n.title) + '"'
            self.lit(a + ">")
            self.inlines(n)
            self.lit("</a>")
        elif t == "image":
            a = '<img src="' + esc(normalize_uri(n.dest)) + '" alt="' + esc(plain_text(n)) + '"'
            if n.title is not None:
                a += ' title="' + esc(n.title) + '"'
            self.lit(a + " />")

    def block(self, n, tight=False):
        t = n.t
        if t == "document":
            for c in n.children():
                self.block(c)
        elif t == "paragraph":
            if tight:
                self.inlines(n)
            else:
                self.cr()
                self.lit("<p>")
                self.inlines(n)
                self.lit("</p>\n")
        elif t == "heading":
            self.cr()
            self.lit("<h%d>" % n.level)
            self.inlines(n)
            self.lit("</h%d>\n" % n.level)
        elif t == "thematic_break":
            self.cr()
            self.lit("<hr />\n")
        elif t == "block_quote":
            self.cr()
            self.lit("<blockquote>\n")
            for c in n.children():
                self.block(c)
            self.cr()
            self.lit("</blockquote>\n")
        elif t == "list":
            ld = n.list_data
            self.cr()
            if ld.ordered:
                self.lit("<ol>\n" if ld.start == 1 else '<ol start="%d">\n' % ld.start)
            else:
                self.lit("<ul>\n")
            for c in n.children():
                self.block(c, ld.tight)
            self.cr()
            self.lit("</ol>\n" if ld.ordered else "</ul>\n")
        elif t == "item":
            self.cr()
            self.lit("<li>")
            for c in n.children():
                self.block(c, tight)
            self.lit("</li>\n")
        elif t == "code_block":
            self.cr()
            a = "<pre><code"
            words = n.info.split()
            if words:
                a += ' class="language-' + esc(words[0]) + '"'
            self.lit(a + ">" + esc(n.literal) + "</code></pre>\n")
        elif t == "html_block":
            self.cr()
            self.lit(n.literal + "\n")


def to_html(markdown):
    doc = BlockParser().parse(markdown)
    r = Renderer()
    r.block(doc)
    return "".join(r.out)
