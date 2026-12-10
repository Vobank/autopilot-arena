"""Inline parser: code spans, emphasis, links, images, autolinks, raw HTML, breaks."""
import re
import unicodedata
from .node import Node
from .refs import LABEL_RE, parse_destination, parse_title, skip_spnl
from .utils import ASCII_PUNCT, ENTITY_PATTERN, decode_entity, normalize_label
from .blocks import OPEN_TAG, CLOSE_TAG

RE_TICKS = re.compile(r"`+")
RE_ENTITY = re.compile(ENTITY_PATTERN)
RE_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>")
RE_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9+.-]{1,31}:[^\x00-\x20<>]*)>")
RE_HTML = re.compile(
    "(?:" + OPEN_TAG + "|" + CLOSE_TAG + r"|<!-->|<!--->|<!--.*?-->|<\?.*?\?>|"
    r"<![A-Za-z][^>]*>|<!\[CDATA\[.*?\]\]>)", re.S)
RE_MAIN = re.compile(r"[^\n`\[\]\\!<&*_]+")
RE_SPACES_LEADING = re.compile(r"[ \t]*")


def _is_punct(c):
    if not c:
        return False
    if c in ASCII_PUNCT:
        return True
    cat = unicodedata.category(c)
    return cat[0] in "PS"


def _is_ws(c):
    return c in " \t\n\r\f\v" or unicodedata.category(c) == "Zs"


class Delim:
    __slots__ = ("cc", "num", "orig", "node", "prev", "next", "can_open", "can_close")


class Bracket:
    __slots__ = ("node", "prev", "prev_delim", "index", "image", "active")


def _text(s):
    n = Node("text")
    n.literal = s
    return n


class InlineParser:
    def __init__(self, refmap):
        self.refmap = refmap

    def parse(self, block):
        self.subject = block.string_content.strip(" \t\n")
        self.pos = 0
        self.delims = None
        self.brackets = None
        self.parent = block
        block.string_content = ""
        while self.parse_one():
            pass
        self.process_emphasis(None)

    def peek(self):
        return self.subject[self.pos] if self.pos < len(self.subject) else None

    def parse_one(self):
        s = self.subject
        if self.pos >= len(s):
            return False
        c = s[self.pos]
        if c == "\n":
            self.parse_newline()
        elif c == "\\":
            self.parse_backslash()
        elif c == "`":
            self.parse_backticks()
        elif c in "*_":
            self.handle_delim(c)
        elif c == "[":
            self.pos += 1
            node = _text("[")
            self.parent.append_child(node)
            self.add_bracket(node, self.pos - 1, False)
        elif c == "!":
            self.pos += 1
            if self.peek() == "[":
                self.pos += 1
                node = _text("![")
                self.parent.append_child(node)
                self.add_bracket(node, self.pos - 2, True)
            else:
                self.parent.append_child(_text("!"))
        elif c == "]":
            self.parse_close_bracket()
        elif c == "<":
            if not (self.parse_autolink() or self.parse_html()):
                self.pos += 1
                self.parent.append_child(_text("<"))
        elif c == "&":
            m = RE_ENTITY.match(s, self.pos)
            if m:
                self.pos = m.end()
                self.parent.append_child(_text(decode_entity(m.group())))
            else:
                self.pos += 1
                self.parent.append_child(_text("&"))
        else:
            m = RE_MAIN.match(s, self.pos)
            self.pos = m.end()
            self.parent.append_child(_text(m.group()))
        return True

    def parse_newline(self):
        self.pos += 1
        last = self.parent.last_child
        hard = False
        if last is not None and last.type == "text" and last.literal.endswith(" "):
            hard = last.literal.endswith("  ")
            last.literal = last.literal.rstrip(" ")
        self.parent.append_child(Node("linebreak" if hard else "softbreak"))
        m = RE_SPACES_LEADING.match(self.subject, self.pos)
        self.pos = m.end()

    def parse_backslash(self):
        s = self.subject
        self.pos += 1
        nc = self.peek()
        if nc == "\n":
            self.pos += 1
            self.parent.append_child(Node("linebreak"))
            m = RE_SPACES_LEADING.match(s, self.pos)
            self.pos = m.end()
        elif nc is not None and nc in ASCII_PUNCT:
            self.pos += 1
            self.parent.append_child(_text(nc))
        else:
            self.parent.append_child(_text("\\"))

    def parse_backticks(self):
        s = self.subject
        m = RE_TICKS.match(s, self.pos)
        ticks = m.group()
        start = m.end()
        p = start
        while True:
            m2 = RE_TICKS.search(s, p)
            if not m2:
                self.pos = start
                self.parent.append_child(_text(ticks))
                return
            if len(m2.group()) == len(ticks):
                content = s[start:m2.start()].replace("\n", " ")
                if len(content) > 2 and content[0] == " " and content[-1] == " " and content.strip(" "):
                    content = content[1:-1]
                node = Node("code")
                node.literal = content
                self.parent.append_child(node)
                self.pos = m2.end()
                return
            p = m2.end()

    def parse_autolink(self):
        s = self.subject
        m = RE_EMAIL.match(s, self.pos)
        if m:
            node = Node("link")
            node.destination = "mailto:" + m.group(1)
            node.append_child(_text(m.group(1)))
            self.parent.append_child(node)
            self.pos = m.end()
            return True
        m = RE_AUTOLINK.match(s, self.pos)
        if m:
            node = Node("link")
            node.destination = m.group(1)
            node.append_child(_text(m.group(1)))
            self.parent.append_child(node)
            self.pos = m.end()
            return True
        return False

    def parse_html(self):
        m = RE_HTML.match(self.subject, self.pos)
        if not m:
            return False
        node = Node("html_inline")
        node.literal = m.group()
        self.parent.append_child(node)
        self.pos = m.end()
        return True

    # ---- emphasis
    def scan_delims(self, cc):
        s = self.subject
        start = self.pos
        n = 0
        while self.pos < len(s) and s[self.pos] == cc:
            n += 1
            self.pos += 1
        before = s[start - 1] if start > 0 else "\n"
        after = s[self.pos] if self.pos < len(s) else "\n"
        a_ws, b_ws = _is_ws(after), _is_ws(before)
        a_p, b_p = _is_punct(after), _is_punct(before)
        left = not a_ws and (not a_p or b_ws or b_p)
        right = not b_ws and (not b_p or a_ws or a_p)
        if cc == "_":
            co = left and (not right or b_p)
            cl = right and (not left or a_p)
        else:
            co, cl = left, right
        return n, co, cl

    def handle_delim(self, cc):
        n, co, cl = self.scan_delims(cc)
        node = _text(cc * n)
        self.parent.append_child(node)
        if co or cl:
            d = Delim()
            d.cc = cc
            d.num = d.orig = n
            d.node = node
            d.can_open = co
            d.can_close = cl
            d.prev = self.delims
            d.next = None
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
        openers_bottom = {}
        closer = self.delims
        while closer is not None and closer.prev is not bottom:
            closer = closer.prev
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.cc, closer.can_open, closer.orig % 3)
            stop = openers_bottom.get(key, bottom)
            opener = closer.prev
            found = False
            while opener is not None and opener is not bottom and opener is not stop:
                odd = ((closer.can_open or opener.can_close) and closer.orig % 3 != 0
                       and (opener.orig + closer.orig) % 3 == 0)
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.prev
            old = closer
            if found:
                use = 2 if (closer.num >= 2 and opener.num >= 2) else 1
                oi, ci = opener.node, closer.node
                opener.num -= use
                closer.num -= use
                oi.literal = oi.literal[:-use]
                ci.literal = ci.literal[:-use]
                emph = Node("strong" if use == 2 else "emph")
                tmp = oi.next
                while tmp is not None and tmp is not ci:
                    nxt = tmp.next
                    emph.append_child(tmp)
                    tmp = nxt
                oi.insert_after(emph)
                d = closer.prev
                while d is not None and d is not opener:
                    prev = d.prev
                    self.remove_delim(d)
                    d = prev
                if opener.num == 0:
                    oi.unlink()
                    self.remove_delim(opener)
                if closer.num == 0:
                    ci.unlink()
                    nxt = closer.next
                    self.remove_delim(closer)
                    closer = nxt
            else:
                openers_bottom[key] = old.prev
                nxt = old.next
                if not old.can_open:
                    self.remove_delim(old)
                closer = nxt
        while self.delims is not None and self.delims is not bottom:
            self.remove_delim(self.delims)

    # ---- links
    def add_bracket(self, node, index, image):
        b = Bracket()
        b.node = node
        b.prev = self.brackets
        b.prev_delim = self.delims
        b.index = index
        b.image = image
        b.active = True
        self.brackets = b

    def parse_close_bracket(self):
        s = self.subject
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            self.parent.append_child(_text("]"))
            return
        if not opener.active:
            self.parent.append_child(_text("]"))
            self.brackets = opener.prev
            return
        is_image = opener.image
        dest = title = None
        matched = False
        # inline link
        if self.peek() == "(":
            p = skip_spnl(s, self.pos + 1)
            d, p2 = parse_destination(s, p)
            if d is not None:
                p3 = skip_spnl(s, p2)
                t = None
                ok = True
                if p3 > p2:
                    t, p4 = parse_title(s, p3)
                    if t is not None:
                        p3 = skip_spnl(s, p4)
                if p3 < len(s) and s[p3] == ")" and ok:
                    dest, title = d, t
                    self.pos = p3 + 1
                    matched = True
        if not matched:
            reflabel = None
            m = LABEL_RE.match(s, self.pos)
            if m and len(m.group()) > 2:
                reflabel = m.group()[1:-1]
                after = m.end()
            else:
                reflabel = s[opener.index + (2 if is_image else 1):startpos - 1]
                after = m.end() if m else self.pos
            if reflabel is not None and len(reflabel) <= 999 and reflabel.strip(" \t\n"):
                ref = self.refmap.get(normalize_label(reflabel))
                if ref:
                    dest, title = ref
                    matched = True
                    self.pos = after
        if not matched:
            self.brackets = opener.prev
            self.pos = startpos
            self.parent.append_child(_text("]"))
            return
        node = Node("image" if is_image else "link")
        node.destination = dest
        node.title = title or ""
        tmp = opener.node.next
        while tmp is not None:
            nxt = tmp.next
            node.append_child(tmp)
            tmp = nxt
        self.parent.append_child(node)
        self.process_emphasis(opener.prev_delim)
        opener.node.unlink()
        self.brackets = opener.prev
        if not is_image:
            b = self.brackets
            while b is not None:
                if not b.image:
                    b.active = False
                b = b.prev


def parse_inlines(doc, refmap):
    ip = InlineParser(refmap)
    stack = [doc]
    while stack:
        n = stack.pop()
        if n.type in ("paragraph", "heading"):
            ip.parse(n)
        else:
            c = n.first_child
            while c:
                stack.append(c)
                c = c.next
