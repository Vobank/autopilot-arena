import re

from .node import Node
from .inlines import InlineParser, unescape_string

RE_MAYBE_SPECIAL = re.compile(r"[#`~*+_=<>0-9-]")
RE_ATX = re.compile(r"#{1,6}(?:[ \t]+|$)")
RE_FENCE = re.compile(r"`{3,}(?!.*`)|~{3,}")
RE_CLOSE_FENCE = re.compile(r"(?:`{3,}|~{3,})[ \t]*$")
RE_SETEXT = re.compile(r"(?:=+|-+)[ \t]*$")
RE_THEMATIC = re.compile(r"(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$")
RE_BULLET = re.compile(r"[*+-]")
RE_ORDERED = re.compile(r"(\d{1,9})([.)])")

_WS = r"[ \t\n\x0b\x0c\r]"
_tag = r"[A-Za-z][A-Za-z0-9-]*"
_attr = (_WS + r"+[a-zA-Z_:][a-zA-Z0-9:._-]*(?:" + _WS + "*=" + _WS +
         r"*(?:[^\"'=<>`\x00-\x20]+|'[^']*'|\"[^\"]*\"))?")
_open = "<" + _tag + "(?:" + _attr + ")*" + _WS + r"*/?>"
_close = "</" + _tag + _WS + "*>"
BLOCK_TAGS = ("address|article|aside|base|basefont|blockquote|body|caption|center|col|"
              "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|"
              "form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|legend|li|"
              "link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|"
              "section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul")
I = re.I
HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:[ \t\n\x0b\x0c\r>]|$)", I),
    re.compile(r"<!--"),
    re.compile(r"<[?]"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + BLOCK_TAGS + r")(?:[ \t\n\x0b\x0c\r]|/?>|$)", I),
    re.compile(r"(?:" + _open + "|" + _close + ")" + _WS + "*$", I),
]
HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]

ACCEPTS_LINES = ("paragraph", "code_block", "html_block")


def can_contain(parent, child):
    if parent in ("document", "block_quote", "item"):
        return child != "item"
    if parent == "list":
        return child == "item"
    return False


def lists_match(a, b):
    return (a["type"] == b["type"] and a["delimiter"] == b["delimiter"]
            and a["bullet"] == b["bullet"])


class Parser:
    def __init__(self):
        self.doc = Node("document")
        self.tip = self.doc
        self.oldtip = self.doc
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
        self.last_matched = self.doc
        self.line_number = 0
        self.inline = InlineParser(self.refmap)

    # ---- line helpers
    def peek(self, i):
        return self.line[i] if i < len(self.line) else None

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

    def advance_offset(self, count, columns):
        line = self.line
        while count > 0 and self.offset < len(line):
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
            self.tip.content += " " * to_tab
        self.tip.content += self.line[self.offset:] + "\n"

    def add_child(self, type, offset=0):
        while not can_contain(self.tip.type, type):
            self.finalize(self.tip)
        n = Node(type)
        n.start_line = self.line_number
        self.tip.append_child(n)
        self.tip = n
        return n

    def close_unmatched(self):
        if not self.all_closed:
            while self.oldtip is not self.last_matched:
                parent = self.oldtip.parent
                self.finalize(self.oldtip)
                self.oldtip = parent
            self.all_closed = True

    # ---- finalize
    def finalize(self, b):
        above = b.parent
        b.open = False
        t = b.type
        if t == "paragraph":
            c = b.content
            while c.startswith("["):
                p = self.inline.parse_reference(c, self.refmap)
                if not p:
                    break
                c = c[p:]
            b.content = c
            if not c.strip(" \t\n"):
                b.unlink()
        elif t == "code_block":
            if b.fenced:
                first, _, rest = b.content.partition("\n")
                b.info = unescape_string(first.strip())
                b.literal = rest
            else:
                b.literal = re.sub(r"(\n *)+$", "\n", b.content)
            b.content = ""
        elif t == "html_block":
            b.literal = re.sub(r"(\n *)+$", "", b.content)
            b.content = ""
        elif t == "list":
            b.tight = True
            item = b.first_child
            while item:
                if self.ends_blank(item) and item.next:
                    b.tight = False
                    break
                sub = item.first_child
                while sub:
                    if self.ends_blank(sub) and (item.next or sub.next):
                        b.tight = False
                        break
                    sub = sub.next
                if not b.tight:
                    break
                item = item.next
        self.tip = above

    def ends_blank(self, b):
        while b:
            if b.last_line_blank:
                return True
            if b.type in ("list", "item"):
                b = b.last_child
            else:
                break
        return False

    # ---- continuation
    def cont(self, c):
        t = c.type
        if t == "block_quote":
            if not self.indented and self.peek(self.next_nonspace) == ">":
                self.advance_next_nonspace()
                self.advance_offset(1, False)
                if self.peek(self.offset) in (" ", "\t"):
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == "item":
            d = c.list_data
            if self.blank:
                if c.first_child is None:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= d["marker_offset"] + d["padding"]:
                self.advance_offset(d["marker_offset"] + d["padding"], True)
            else:
                return 1
            return 0
        if t in ("heading", "thematic_break"):
            return 1
        if t == "code_block":
            if c.fenced:
                if (self.indent <= 3 and self.peek(self.next_nonspace) == c.fence_char):
                    m = RE_CLOSE_FENCE.match(self.line, self.next_nonspace)
                    if m:
                        txt = m.group(0).rstrip(" \t")
                        if txt[0] == c.fence_char and set(txt) == {c.fence_char} \
                                and len(txt) >= c.fence_length:
                            self.finalize(c)
                            return 2
                i = c.fence_offset
                while i > 0 and self.peek(self.offset) in (" ", "\t"):
                    self.advance_offset(1, True)
                    i -= 1
                return 0
            if self.indent >= 4:
                self.advance_offset(4, True)
            elif self.blank:
                self.advance_next_nonspace()
            else:
                return 1
            return 0
        if t == "html_block":
            return 1 if self.blank and c.html_type in (6, 7) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 0

    # ---- block starts
    def parse_list_marker(self, container):
        rest = self.line[self.next_nonspace:]
        if self.indent >= 4:
            return None
        data = {"type": None, "tight": True, "bullet": None, "start": None,
                "delimiter": None, "padding": 0, "marker_offset": self.indent}
        m = RE_BULLET.match(rest)
        if m:
            data["type"] = "bullet"
            data["bullet"] = m.group(0)
        else:
            m = RE_ORDERED.match(rest)
            if m and (container.type != "paragraph" or m.group(1) == "1"):
                data["type"] = "ordered"
                data["start"] = int(m.group(1))
                data["delimiter"] = m.group(2)
            else:
                return None
        mlen = len(m.group(0))
        nextc = self.peek(self.next_nonspace + mlen)
        if nextc is not None and nextc not in (" ", "\t"):
            return None
        if container.type == "paragraph" and not re.match(
                r"[ \t]*[^ \t]", self.line[self.next_nonspace + mlen:]):
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        start_col = self.column
        start_off = self.offset
        while True:
            self.advance_offset(1, True)
            nextc = self.peek(self.offset)
            if not (self.column - start_col < 5 and nextc in (" ", "\t")):
                break
        blank_item = self.peek(self.offset) is None
        spaces = self.column - start_col
        if spaces >= 5 or spaces < 1 or blank_item:
            data["padding"] = mlen + 1
            self.column = start_col
            self.offset = start_off
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
        else:
            data["padding"] = mlen + spaces
        return data

    def start_block(self, container):
        line = self.line
        ns = self.next_nonspace
        # block quote
        if not self.indented and self.peek(ns) == ">":
            self.advance_next_nonspace()
            self.advance_offset(1, False)
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote", ns)
            return 1
        # ATX heading
        if not self.indented:
            m = RE_ATX.match(line, ns)
            if m:
                self.advance_next_nonspace()
                self.advance_offset(len(m.group(0)), False)
                self.close_unmatched()
                h = self.add_child("heading", ns)
                h.level = len(m.group(0).strip())
                c = line[self.offset:]
                c = re.sub(r"^[ \t]*#+[ \t]*$", "", c)
                c = re.sub(r"[ \t]+#+[ \t]*$", "", c)
                h.content = c
                self.advance_offset(len(line) - self.offset, False)
                return 2
            # fenced code
            m = RE_FENCE.match(line, ns)
            if m:
                flen = len(m.group(0))
                self.close_unmatched()
                b = self.add_child("code_block", ns)
                b.fenced = True
                b.fence_length = flen
                b.fence_char = m.group(0)[0]
                b.fence_offset = self.indent
                self.advance_next_nonspace()
                self.advance_offset(flen, False)
                return 2
            # HTML block
            if self.peek(ns) == "<":
                s = line[ns:]
                for t in range(1, 8):
                    if HTML_OPEN[t].match(s) and (
                            t < 7 or (container.type != "paragraph" and not (
                                not self.all_closed and not self.blank
                                and self.tip.type == "paragraph"))):
                        self.close_unmatched()
                        b = self.add_child("html_block", self.offset)
                        b.html_type = t
                        return 2
            # setext heading
            if container.type == "paragraph":
                m = RE_SETEXT.match(line, ns)
                if m:
                    self.close_unmatched()
                    c = container.content
                    while c.startswith("["):
                        p = self.inline.parse_reference(c, self.refmap)
                        if not p:
                            break
                        c = c[p:]
                    container.content = c
                    if c.strip(" \t\n"):
                        h = Node("heading")
                        h.level = 1 if m.group(0)[0] == "=" else 2
                        h.content = c
                        h.start_line = container.start_line
                        container.insert_after(h)
                        container.unlink()
                        self.tip = h
                        self.advance_offset(len(line) - self.offset, False)
                        return 2
                    return 0
            # thematic break
            if RE_THEMATIC.match(line, ns):
                self.close_unmatched()
                self.add_child("thematic_break", ns)
                self.advance_offset(len(line) - self.offset, False)
                return 2
        # list item
        if not self.indented or container.type == "list":
            data = self.parse_list_marker(container)
            if data:
                self.close_unmatched()
                if container.type != "list" or not lists_match(container.list_data, data):
                    container = self.add_child("list", ns)
                    container.list_data = data
                it = self.add_child("item", ns)
                it.list_data = data
                return 1
        # indented code
        if self.indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child("code_block", self.offset)
            return 2
        return 0

    # ---- line
    def incorporate_line(self, ln):
        self.oldtip = self.tip
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partial_tab = False
        self.line_number += 1
        self.line = ln
        container = self.doc
        while container.last_child and container.last_child.open:
            container = container.last_child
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
        matched_leaf = container.type != "paragraph" and container.type in ACCEPTS_LINES
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not RE_MAYBE_SPECIAL.match(ln, self.next_nonspace):
                self.advance_next_nonspace()
                break
            r = self.start_block(container)
            if r == 0:
                self.advance_next_nonspace()
                break
            container = self.tip
            if r == 2:
                matched_leaf = True
        if not self.all_closed and not self.blank and self.tip.type == "paragraph":
            self.add_line()
        else:
            self.close_unmatched()
            if self.blank and container.last_child:
                container.last_child.last_line_blank = True
            t = container.type
            llb = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.fenced)
                or (t == "item" and container.first_child is None
                    and container.start_line == self.line_number))
            c = container
            while c:
                c.last_line_blank = llb
                c = c.parent
            if t in ACCEPTS_LINES:
                self.add_line()
                if t == "html_block" and 1 <= container.html_type <= 5 and \
                        HTML_CLOSE[container.html_type].search(ln[self.offset:]):
                    self.finalize(container)
            elif self.offset < len(ln) and not self.blank:
                container = self.add_child("paragraph", self.offset)
                self.advance_next_nonspace()
                self.add_line()

    def process_inlines(self, node):
        for c in list(node.children()):
            if c.type in ("paragraph", "heading"):
                self.inline.parse(c)
            else:
                self.process_inlines(c)


def parse(text):
    text = text.replace("\x00", "\ufffd")
    lines = re.split(r"\r\n|\n|\r", text)
    if len(lines) > 1 and lines[-1] == "":
        lines.pop()
    p = Parser()
    for ln in lines:
        p.incorporate_line(ln)
    while p.tip is not p.doc:
        p.finalize(p.tip)
    p.process_inlines(p.doc)
    return p.doc
