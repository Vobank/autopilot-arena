"""Block-level parsing (line-by-line container/leaf algorithm of CommonMark)."""

import re

from .node import Node
from .inlines import InlineParser, unescape_string, OPEN_TAG, CLOSE_TAG

_MAYBE_SPECIAL = re.compile(r"[#`~*+_=<>0-9-]")
_THEMATIC = re.compile(r"(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$")
_ATX = re.compile(r"#{1,6}(?:[ \t]+|$)")
_FENCE = re.compile(r"`{3,}(?!.*`)|~{3,}")
_CLOSE_FENCE = re.compile(r"(?:`{3,}|~{3,})[ \t]*$")
_SETEXT = re.compile(r"(?:=+|-+)[ \t]*$")
_BULLET = re.compile(r"[*+-]")
_ORDERED = re.compile(r"(\d{1,9})([.)])")
_BLANK_REST = re.compile(r"[ \t]*$")
_ATX_TRAIL1 = re.compile(r"^[ \t]*#+[ \t]*$")
_ATX_TRAIL2 = re.compile(r"[ \t]+#+[ \t]*$")
_TRAIL_BLANK_LINES = re.compile(r"(\n *)+$")

_BLOCK_NAMES = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|"
    "footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|"
    "legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|"
    "param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
    "track|ul"
)
_HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:[ \t\n\r\f\v>]|$)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<\?"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _BLOCK_NAMES + r")(?:[ \t\n\r\f\v]|/?>|$)", re.I),
    re.compile(r"(?:" + OPEN_TAG + "|" + CLOSE_TAG + r")[ \t]*$"),
]
_HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]


def _is_space_or_tab(c):
    return c == " " or c == "\t"


class ListData:
    __slots__ = ("type", "tight", "bullet_char", "start", "delimiter",
                 "padding", "marker_offset")


def _accepts_lines(t):
    return t == "paragraph" or t == "code_block" or t == "html_block"


def _can_contain(parent, child):
    if parent in ("document", "block_quote", "item"):
        return child != "item"
    if parent == "list":
        return child == "item"
    return False


class BlockParser:
    def __init__(self):
        self.doc = Node("document", 1)
        self.tip = self.doc
        self.oldtip = self.doc
        self.last_matched = self.doc
        self.all_closed = True
        self.line = ""
        self.line_number = 0
        self.offset = 0
        self.column = 0
        self.next_nonspace = 0
        self.next_nonspace_column = 0
        self.indent = 0
        self.indented = False
        self.blank = False
        self.partial_tab = False
        self.refmap = {}
        self.inline = InlineParser(self.refmap)

    # -- cursor helpers ------------------------------------------------------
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

    def peek_char(self, i):
        return self.line[i] if i < len(self.line) else None

    # -- tree helpers --------------------------------------------------------
    def add_line(self):
        if self.partial_tab:
            self.offset += 1
            to_tab = 4 - (self.column % 4)
            self.tip.content += " " * to_tab
        self.tip.content += self.line[self.offset:] + "\n"

    def add_child(self, type_, offset=0):
        while not _can_contain(self.tip.type, type_):
            self.finalize(self.tip)
        node = Node(type_, self.line_number)
        self.tip.append_child(node)
        self.tip = node
        return node

    def close_unmatched(self):
        if not self.all_closed:
            while self.oldtip is not self.last_matched:
                parent = self.oldtip.parent
                self.finalize(self.oldtip)
                self.oldtip = parent
            self.all_closed = True

    def finalize(self, block):
        above = block.parent
        block.open = False
        t = block.type
        if t == "paragraph":
            content = block.content
            while content[:1] == "[":
                pos = self.inline.parse_reference(content, self.refmap)
                if not pos:
                    break
                content = content[pos:]
            block.content = content
            if not content.strip(" \t\n"):
                block.unlink()
        elif t == "code_block":
            if block.is_fenced:
                content = block.content
                nl = content.find("\n")
                first = content[:nl]
                block.info = unescape_string(first.strip(" \t"))
                block.literal = content[nl + 1:]
            else:
                block.literal = _TRAIL_BLANK_LINES.sub("\n", block.content)
            block.content = ""
        elif t == "html_block":
            block.literal = _TRAIL_BLANK_LINES.sub("", block.content)
            block.content = ""
        elif t == "list":
            block.tight = True
            item = block.first_child
            while item is not None:
                if self.ends_with_blank_line(item) and item.next is not None:
                    block.tight = False
                    break
                sub = item.first_child
                while sub is not None:
                    if self.ends_with_blank_line(sub) and (item.next is not None or sub.next is not None):
                        block.tight = False
                        break
                    sub = sub.next
                if not block.tight:
                    break
                item = item.next
        self.tip = above

    @staticmethod
    def ends_with_blank_line(block):
        while block is not None:
            if block.last_line_blank:
                return True
            if not block.checked and block.type in ("list", "item"):
                block.checked = True
                block = block.last_child
            else:
                block.checked = True
                break
        return False

    # -- block continuation (return 0 matched, 1 not matched, 2 line consumed) --
    def continue_block(self, c):
        t = c.type
        if t == "document" or t == "list":
            return 0
        if t == "block_quote":
            if not self.indented and self.peek_char(self.next_nonspace) == ">":
                self.advance_next_nonspace()
                self.advance_offset(1)
                if _is_space_or_tab(self.peek_char(self.offset)):
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == "item":
            ld = c.list_data
            if self.blank:
                if c.first_child is None:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= ld.marker_offset + ld.padding:
                self.advance_offset(ld.marker_offset + ld.padding, True)
            else:
                return 1
            return 0
        if t == "heading" or t == "thematic_break":
            return 1
        if t == "code_block":
            if c.is_fenced:
                m = None
                if self.indent <= 3 and self.peek_char(self.next_nonspace) == c.fence_char:
                    m = _CLOSE_FENCE.match(self.line, self.next_nonspace)
                if m and len(m.group(0).rstrip(" \t")) >= c.fence_len:
                    self.finalize(c)
                    return 2
                i = c.fence_offset
                while i > 0 and _is_space_or_tab(self.peek_char(self.offset)):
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

    # -- block starts (0 no, 1 container, 2 leaf) ----------------------------
    def start_block_quote(self, container):
        if not self.indented and self.peek_char(self.next_nonspace) == ">":
            self.advance_next_nonspace()
            self.advance_offset(1)
            if _is_space_or_tab(self.peek_char(self.offset)):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote", self.next_nonspace)
            return 1
        return 0

    def start_atx(self, container):
        if self.indented:
            return 0
        m = _ATX.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.advance_next_nonspace()
        self.advance_offset(len(m.group(0)))
        self.close_unmatched()
        h = self.add_child("heading", self.next_nonspace)
        h.level = len(m.group(0).strip())
        rest = self.line[self.offset:]
        rest = _ATX_TRAIL1.sub("", rest)
        rest = _ATX_TRAIL2.sub("", rest)
        h.content = rest.strip(" \t")
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_fence(self, container):
        if self.indented:
            return 0
        m = _FENCE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        flen = len(m.group(0))
        self.close_unmatched()
        c = self.add_child("code_block", self.next_nonspace)
        c.is_fenced = True
        c.fence_len = flen
        c.fence_char = m.group(0)[0]
        c.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(flen)
        return 2

    def start_html(self, container):
        if self.indented or self.peek_char(self.next_nonspace) != "<":
            return 0
        s = self.line[self.next_nonspace:]
        for t in range(1, 8):
            if _HTML_OPEN[t].match(s) and (
                t < 7 or (container.type != "paragraph"
                          and not (not self.all_closed and not self.blank
                                   and self.tip.type == "paragraph"))
            ):
                self.close_unmatched()
                b = self.add_child("html_block", self.offset)
                b.html_type = t
                return 2
        return 0

    def start_setext(self, container):
        if self.indented or container.type != "paragraph":
            return 0
        m = _SETEXT.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched()
        content = container.content
        while content[:1] == "[":
            pos = self.inline.parse_reference(content, self.refmap)
            if not pos:
                break
            content = content[pos:]
        container.content = content
        if content:
            h = Node("heading", container.start_line)
            h.level = 1 if m.group(0)[0] == "=" else 2
            h.content = content
            container.insert_after(h)
            container.unlink()
            self.tip = h
            self.advance_offset(len(self.line) - self.offset)
            return 2
        return 0

    def start_thematic(self, container):
        if self.indented or not _THEMATIC.match(self.line, self.next_nonspace):
            return 0
        self.close_unmatched()
        self.add_child("thematic_break", self.next_nonspace)
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        line = self.line
        ns = self.next_nonspace
        data = ListData()
        data.tight = True
        data.marker_offset = self.indent
        m = _BULLET.match(line, ns)
        if m:
            data.type = "bullet"
            data.bullet_char = m.group(0)
            data.start = 1
            data.delimiter = None
        else:
            m = _ORDERED.match(line, ns)
            if not m or (container.type == "paragraph" and m.group(1) != "1"):
                return None
            data.type = "ordered"
            data.start = int(m.group(1))
            data.delimiter = m.group(2)
            data.bullet_char = None
        mlen = len(m.group(0))
        nextc = self.peek_char(ns + mlen)
        if nextc is not None and not _is_space_or_tab(nextc):
            return None
        if container.type == "paragraph" and _BLANK_REST.match(line, ns + mlen):
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        start_col = self.column
        start_off = self.offset
        while True:
            self.advance_offset(1, True)
            nextc = self.peek_char(self.offset)
            if not (self.column - start_col < 5 and _is_space_or_tab(nextc)):
                break
        blank_item = self.peek_char(self.offset) is None
        after = self.column - start_col
        if after >= 5 or after < 1 or blank_item:
            data.padding = mlen + 1
            self.column = start_col
            self.offset = start_off
            if _is_space_or_tab(self.peek_char(self.offset)):
                self.advance_offset(1, True)
        else:
            data.padding = mlen + after
        return data

    def start_list_item(self, container):
        if self.indented and container.type != "list":
            return 0
        data = self.parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched()
        tip = self.tip
        if tip.type != "list" or not self.lists_match(tip.list_data, data):
            lst = self.add_child("list", self.next_nonspace)
            lst.list_data = data
        item = self.add_child("item", self.next_nonspace)
        item.list_data = data
        return 1

    @staticmethod
    def lists_match(a, b):
        return a.type == b.type and a.delimiter == b.delimiter and a.bullet_char == b.bullet_char

    def start_indented_code(self, container):
        if self.indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            c = self.add_child("code_block", self.offset)
            c.is_fenced = False
            return 2
        return 0

    # -- line processing -----------------------------------------------------
    def incorporate_line(self, ln):
        all_matched = True
        container = self.doc
        self.oldtip = self.tip
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partial_tab = False
        self.line_number += 1
        self.line = ln

        last = container.last_child
        while last is not None and last.open:
            container = last
            self.find_next_nonspace()
            r = self.continue_block(container)
            if r == 0:
                pass
            elif r == 1:
                all_matched = False
                container = container.parent
                break
            else:
                return
            last = container.last_child
        self.all_closed = container is self.oldtip
        self.last_matched = container

        matched_leaf = container.type != "paragraph" and _accepts_lines(container.type)
        starts = self.STARTS
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not _MAYBE_SPECIAL.match(self.line, self.next_nonspace):
                self.advance_next_nonspace()
                break
            for st in starts:
                res = st(self, container)
                if res == 1:
                    container = self.tip
                    break
                if res == 2:
                    container = self.tip
                    matched_leaf = True
                    break
            else:
                self.advance_next_nonspace()
                break

        if not self.all_closed and not self.blank and self.tip.type == "paragraph":
            self.add_line()
        else:
            self.close_unmatched()
            if self.blank and container.last_child is not None:
                container.last_child.last_line_blank = True
            t = container.type
            llb = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.is_fenced)
                or (t == "item" and container.first_child is None
                    and container.start_line == self.line_number)
            )
            cont = container
            while cont is not None:
                cont.last_line_blank = llb
                cont = cont.parent
            if _accepts_lines(t):
                self.add_line()
                if t == "html_block" and 1 <= container.html_type <= 5 and \
                        _HTML_CLOSE[container.html_type].search(self.line, self.offset):
                    self.finalize(container)
            elif self.offset < len(self.line) and not self.blank:
                container = self.add_child("paragraph", self.offset)
                self.advance_next_nonspace()
                self.add_line()

    STARTS = ()

    def parse(self, text):
        text = text.replace("\x00", "�")
        lines = re.split(r"\r\n|\n|\r", text)
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
        return self.doc


BlockParser.STARTS = (
    BlockParser.start_block_quote,
    BlockParser.start_atx,
    BlockParser.start_fence,
    BlockParser.start_html,
    BlockParser.start_setext,
    BlockParser.start_thematic,
    BlockParser.start_list_item,
    BlockParser.start_indented_code,
)
