"""Block-structure parser (CommonMark 0.31.2 appendix algorithm)."""

import re

from .inlines import InlineParser, OPENTAG, CLOSETAG
from .node import Node, walk
from .utils import unescape_string

_BLOCK_NAMES = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|"
    "footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|"
    "link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|"
    "section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul"
)
_HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|textarea|style)(?:[ \t\r\n\f]|>|$)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<[?]"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"<[/]?(?:" + _BLOCK_NAMES + r")(?:[ \t\r\n\f]|[/]?>|$)", re.I),
    re.compile(r"(?:" + OPENTAG + "|" + CLOSETAG + r")[ \t]*$", re.I),
]
_HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]
_MAYBE_SPECIAL = re.compile(r"[#`~*+_=<>0-9\-]")
_ATX_RE = re.compile(r"#{1,6}(?:[ \t]+|$)")
_FENCE_RE = re.compile(r"`{3,}(?![^\n]*`)|~{3,}")
_CLOSE_FENCE_RE = re.compile(r"(?:`{3,}|~{3,})(?=[ \t]*$)")
_SETEXT_RE = re.compile(r"(?:=+|-+)[ \t]*$")
_THEMATIC_RE = re.compile(r"(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$")
_BULLET_RE = re.compile(r"[*+-]")
_ORDERED_RE = re.compile(r"(\d{1,9})([.)])")
_NONSPACE_RE = re.compile(r"[^ \t\r\n]")
_ATX_CLOSE1 = re.compile(r"^[ \t]*#+[ \t]*$")
_ATX_CLOSE2 = re.compile(r"[ \t]+#+[ \t]*$")
_TRAILING_BLANKS = re.compile(r"(\n[ ]*)+$")


def _can_contain(parent, child):
    if parent in ("document", "block_quote", "item"):
        return child != "item"
    if parent == "list":
        return child == "item"
    return False


def _accepts_lines(t):
    return t in ("paragraph", "code_block", "html_block")


def _ends_with_blank_line(block):
    while block is not None:
        if block.last_line_blank:
            return True
        if not block.last_line_checked and block.type in ("list", "item"):
            block.last_line_checked = True
            block = block.last_child
        else:
            block.last_line_checked = True
            break
    return False


class BlockParser:
    def __init__(self):
        self.doc = Node("document")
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

    # -- cursor helpers ---------------------------------------------------------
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

    def advance_offset(self, count, columns=False):
        line = self.line
        n = len(line)
        while count > 0 and self.offset < n:
            if line[self.offset] == "\t":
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
            self.tip.lines.append(" " * to_tab)
        self.tip.lines.append(self.line[self.offset:] + "\n")

    def add_child(self, type_, offset):
        while not _can_contain(self.tip.type, type_):
            self.finalize(self.tip)
        node = Node(type_)
        node.start_line = self.line_number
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

    # -- finalize ----------------------------------------------------------------
    def finalize(self, block):
        above = block.parent
        block.open = False
        t = block.type
        if block.lines:
            block.string_content = "".join(block.lines)
            block.lines = []
        if t == "paragraph":
            content = block.string_content
            consumed = False
            while content.startswith("["):
                pos = self.inline.parse_reference(content, self.refmap)
                if not pos:
                    break
                content = content[pos:]
                consumed = True
            if consumed:
                block.string_content = content
                if _NONSPACE_RE.search(content) is None:
                    block.unlink()
        elif t == "code_block":
            if block.is_fenced:
                content = block.string_content
                nl = content.find("\n")
                first = content[:nl] if nl >= 0 else content
                rest = content[nl + 1:] if nl >= 0 else ""
                block.info = unescape_string(first.strip(" \t"))
                block.literal = rest
            else:
                block.literal = _TRAILING_BLANKS.sub("\n", block.string_content)
            block.string_content = ""
        elif t == "html_block":
            block.literal = _TRAILING_BLANKS.sub("", block.string_content)
            block.string_content = ""
        elif t == "list":
            block.tight = True
            item = block.first_child
            while item is not None:
                if _ends_with_blank_line(item) and item.next is not None:
                    block.tight = False
                    break
                sub = item.first_child
                while sub is not None:
                    if _ends_with_blank_line(sub) and (item.next is not None or sub.next is not None):
                        block.tight = False
                        break
                    sub = sub.next
                if not block.tight:
                    break
                item = item.next
        self.tip = above

    # -- continuation ---------------------------------------------------------------
    def _continue(self, c):
        """0 = matched, 1 = not matched, 2 = line consumed."""
        t = c.type
        if t in ("document", "list"):
            return 0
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
                if c.first_child is None:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= ld["marker_offset"] + ld["padding"]:
                self.advance_offset(ld["marker_offset"] + ld["padding"], True)
            else:
                return 1
            return 0
        if t in ("heading", "thematic_break"):
            return 1
        if t == "code_block":
            if c.is_fenced:
                m = None
                if self.indent <= 3 and self.peek(self.next_nonspace) == c.fence_char:
                    m = _CLOSE_FENCE_RE.match(self.line, self.next_nonspace)
                if m is not None and len(m.group(0)) >= c.fence_length:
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
            return 1 if (self.blank and c.html_block_type in (6, 7)) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 1

    # -- block starts ------------------------------------------------------------------
    def _start_block_quote(self, container):
        if not self.indented and self.peek(self.next_nonspace) == ">":
            self.advance_next_nonspace()
            self.advance_offset(1)
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote", self.next_nonspace)
            return 1
        return 0

    def _start_atx(self, container):
        if self.indented:
            return 0
        m = _ATX_RE.match(self.line, self.next_nonspace)
        if m is None:
            return 0
        self.advance_next_nonspace()
        self.advance_offset(len(m.group(0)))
        self.close_unmatched()
        h = self.add_child("heading", self.next_nonspace)
        h.level = len(m.group(0).strip())
        content = self.line[self.offset:]
        content = _ATX_CLOSE1.sub("", content)
        content = _ATX_CLOSE2.sub("", content)
        h.string_content = content.strip(" \t")
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def _start_fence(self, container):
        if self.indented:
            return 0
        m = _FENCE_RE.match(self.line, self.next_nonspace)
        if m is None:
            return 0
        flen = len(m.group(0))
        self.close_unmatched()
        c = self.add_child("code_block", self.next_nonspace)
        c.is_fenced = True
        c.fence_length = flen
        c.fence_char = m.group(0)[0]
        c.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(flen)
        return 2

    def _start_html(self, container):
        if self.indented or self.peek(self.next_nonspace) != "<":
            return 0
        s = self.line[self.next_nonspace:]
        for bt in range(1, 8):
            if _HTML_OPEN[bt].match(s) and (
                bt < 7
                or (container.type != "paragraph"
                    and not (not self.all_closed and not self.blank
                             and self.tip.type == "paragraph"))
            ):
                self.close_unmatched()
                b = self.add_child("html_block", self.offset)
                b.html_block_type = bt
                return 2
        return 0

    def _start_setext(self, container):
        if self.indented or container.type != "paragraph":
            return 0
        if _SETEXT_RE.match(self.line, self.next_nonspace) is None:
            return 0
        self.close_unmatched()
        content = "".join(container.lines)
        while content.startswith("["):
            pos = self.inline.parse_reference(content, self.refmap)
            if not pos:
                break
            content = content[pos:]
        if _NONSPACE_RE.search(content) is None:
            container.lines = [content]
            return 0
        h = Node("heading")
        h.level = 1 if self.line[self.next_nonspace] == "=" else 2
        h.string_content = content
        h.start_line = container.start_line
        container.insert_after(h)
        container.unlink()
        self.tip = h
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def _start_thematic(self, container):
        if self.indented:
            return 0
        if _THEMATIC_RE.match(self.line, self.next_nonspace) is None:
            return 0
        self.close_unmatched()
        self.add_child("thematic_break", self.next_nonspace)
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def _parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        line = self.line
        ns = self.next_nonspace
        data = {"type": None, "tight": True, "bullet_char": None, "start": None,
                "delimiter": None, "padding": 0, "marker_offset": self.indent}
        m = _BULLET_RE.match(line, ns)
        if m is not None:
            data["type"] = "bullet"
            data["bullet_char"] = m.group(0)
        else:
            m = _ORDERED_RE.match(line, ns)
            if m is None or (container.type == "paragraph" and m.group(1) != "1"):
                return None
            data["type"] = "ordered"
            data["start"] = int(m.group(1))
            data["delimiter"] = m.group(2)
        mlen = m.end() - m.start()
        nextc = self.peek(ns + mlen)
        if nextc is not None and nextc not in (" ", "\t"):
            return None
        if container.type == "paragraph" and _NONSPACE_RE.search(line, ns + mlen) is None:
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        spaces_start_col = self.column
        spaces_start_offset = self.offset
        while True:
            self.advance_offset(1, True)
            nextc = self.peek(self.offset)
            if not (self.column - spaces_start_col < 5 and nextc in (" ", "\t")):
                break
        blank_item = self.peek(self.offset) is None
        spaces_after = self.column - spaces_start_col
        if spaces_after >= 5 or spaces_after < 1 or blank_item:
            data["padding"] = mlen + 1
            self.column = spaces_start_col
            self.offset = spaces_start_offset
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
        else:
            data["padding"] = mlen + spaces_after
        return data

    def _start_list_item(self, container):
        if self.indented and container.type != "list":
            return 0
        data = self._parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched()
        tip = self.tip
        if tip.type != "list" or not self._lists_match(container.list_data, data):
            lst = self.add_child("list", self.next_nonspace)
            lst.list_data = data
        item = self.add_child("item", self.next_nonspace)
        item.list_data = data
        return 1

    @staticmethod
    def _lists_match(a, b):
        return (a is not None and a["type"] == b["type"]
                and a["delimiter"] == b["delimiter"]
                and a["bullet_char"] == b["bullet_char"])

    def _start_indented_code(self, container):
        if self.indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child("code_block", self.offset)
            return 2
        return 0

    def _starts(self):
        return (self._start_block_quote, self._start_atx, self._start_fence,
                self._start_html, self._start_setext, self._start_thematic,
                self._start_list_item, self._start_indented_code)

    # -- line processing ------------------------------------------------------------------
    def incorporate_line(self, ln):
        self.oldtip = self.tip
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partial_tab = False
        self.line_number += 1
        self.line = ln
        container = self.doc
        all_matched = True
        while True:
            last = container.last_child
            if last is None or not last.open:
                break
            container = last
            self.find_next_nonspace()
            r = self._continue(container)
            if r == 1:
                all_matched = False
            elif r == 2:
                return
            if not all_matched:
                container = container.parent
                break
        self.all_closed = container is self.oldtip
        self.last_matched = container
        matched_leaf = container.type != "paragraph" and _accepts_lines(container.type)
        starts = self._starts()
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and _MAYBE_SPECIAL.match(ln, self.next_nonspace) is None:
                self.advance_next_nonspace()
                break
            for start in starts:
                res = start(container)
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
            last_blank = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.is_fenced)
                or (t == "item" and container.first_child is None
                    and container.start_line == self.line_number)
            )
            cont = container
            while cont is not None:
                cont.last_line_blank = last_blank
                cont = cont.parent
            if _accepts_lines(t):
                self.add_line()
                if (t == "html_block" and 1 <= container.html_block_type <= 5
                        and _HTML_CLOSE[container.html_block_type].search(ln, self.offset)):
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
        while self.tip is not None:
            self.finalize(self.tip)
        for node, entering in walk(self.doc):
            if entering and node.type in ("paragraph", "heading"):
                self.inline.parse(node)
        return self.doc
