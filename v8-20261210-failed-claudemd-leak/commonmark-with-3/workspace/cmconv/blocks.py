"""Block structure parsing (line by line, container stack)."""

import re

from .inlines import CLOSE_TAG, OPEN_TAG, InlineParser
from .nodes import Node
from .util import unescape_string

_MAYBE_SPECIAL = re.compile(r"[#`~*+_=<>0-9-]")
_ATX = re.compile(r"#{1,6}(?:[ \t]+|$)")
_ATX_TRAIL1 = re.compile(r"^[ \t]*#+[ \t]*$")
_ATX_TRAIL2 = re.compile(r"[ \t]+#+[ \t]*$")
_FENCE = re.compile(r"`{3,}(?!.*`)|~{3,}")
_CLOSE_FENCE = re.compile(r"(?:`{3,}|~{3,})(?=[ \t]*$)")
_SETEXT = re.compile(r"(?:=+|-+)[ \t]*$")
_THEMATIC = re.compile(r"(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$")
_BULLET = re.compile(r"[*+-]")
_ORDERED = re.compile(r"(\d{1,9})([.)])")
_NONSPACE = re.compile(r"[^ \t\n]")

_BLOCK6 = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|"
    "dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|"
    "hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|"
    "search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul"
)
_HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:[ \t\n]|>|$)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<\?"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _BLOCK6 + r")(?:[ \t\n]|/?>|$)", re.I),
    re.compile(r"(?:" + OPEN_TAG + "|" + CLOSE_TAG + r")[ \t]*$", re.I),
]
_HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]


def _is_blank(s):
    return not s.strip(" \t\n")


def _can_contain(parent, child):
    if parent in ("document", "block_quote", "item"):
        return child != "item"
    if parent == "list":
        return child == "item"
    return False


def _accepts_lines(t):
    return t in ("paragraph", "code_block", "html_block")


class _ListData:
    __slots__ = ("type", "tight", "bullet_char", "start", "delimiter", "padding", "marker_offset")


class Parser:
    """Parses a document into a block tree and then resolves inlines."""

    def __init__(self):
        self.doc = Node("document", 1)
        self.tip = self.doc
        self.oldtip = self.doc
        self.line = ""
        self.line_number = 0
        self.offset = 0
        self.column = 0
        self.next_nonspace = 0
        self.next_nonspace_column = 0
        self.indent = 0
        self.indented = False
        self.blank = False
        self.partially_consumed_tab = False
        self.all_closed = True
        self.last_matched_container = self.doc
        self.refmap = {}

    # ---- driver --------------------------------------------------------
    def parse(self, text):
        text = text.replace("\x00", "\ufffd")
        lines = re.split(r"\r\n|\n|\r", text)
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
        self.process_inlines()
        return self.doc

    def process_inlines(self):
        ip = InlineParser(self.refmap)
        stack = [self.doc]
        while stack:
            node = stack.pop()
            if node.type in ("paragraph", "heading"):
                ip.parse(node)
            else:
                c = node.first_child
                while c is not None:
                    stack.append(c)
                    c = c.next

    # ---- line state ----------------------------------------------------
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
        self.blank = i == n
        self.next_nonspace = i
        self.next_nonspace_column = cols
        self.indent = cols - self.column
        self.indented = self.indent >= 4

    def advance_next_nonspace(self):
        self.offset = self.next_nonspace
        self.column = self.next_nonspace_column
        self.partially_consumed_tab = False

    def advance_offset(self, count, columns):
        line = self.line
        n = len(line)
        while count > 0 and self.offset < n:
            if line[self.offset] == "\t":
                to_tab = 4 - (self.column % 4)
                if columns:
                    self.partially_consumed_tab = to_tab > count
                    adv = min(count, to_tab)
                    self.column += adv
                    if not self.partially_consumed_tab:
                        self.offset += 1
                    count -= adv
                else:
                    self.partially_consumed_tab = False
                    self.column += to_tab
                    self.offset += 1
                    count -= 1
            else:
                self.partially_consumed_tab = False
                self.offset += 1
                self.column += 1
                count -= 1

    def add_line(self):
        tip = self.tip
        if self.partially_consumed_tab:
            self.offset += 1
            tip.content += " " * (4 - (self.column % 4))
        tip.content += self.line[self.offset:] + "\n"

    def add_child(self, type_, offset):
        while not _can_contain(self.tip.type, type_):
            self.finalize(self.tip)
        node = Node(type_, self.line_number)
        self.tip.append_child(node)
        self.tip = node
        return node

    def close_unmatched_blocks(self):
        if not self.all_closed:
            while self.oldtip is not self.last_matched_container:
                parent = self.oldtip.parent
                self.finalize(self.oldtip)
                self.oldtip = parent
            self.all_closed = True

    # ---- continuation --------------------------------------------------
    def continue_block(self, c):
        t = c.type
        if t == "document":
            return 0
        if t == "block_quote":
            if not self.indented and self.next_nonspace < len(self.line) and self.line[self.next_nonspace] == ">":
                self.advance_next_nonspace()
                self.advance_offset(1, False)
                if self.offset < len(self.line) and self.line[self.offset] in " \t":
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == "list":
            return 0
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
        if t in ("heading", "thematic_break"):
            return 1
        if t == "code_block":
            line = self.line
            if c.is_fenced:
                nns = self.next_nonspace
                if self.indent <= 3 and nns < len(line) and line[nns] == c.fence_char:
                    m = _CLOSE_FENCE.match(line, nns)
                    if m and len(m.group(0)) >= c.fence_length:
                        self.finalize(c)
                        return 2
                i = c.fence_offset
                while i > 0 and self.offset < len(line) and line[self.offset] in " \t":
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
            return 1 if self.blank and c.html_block_type in (6, 7) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 1

    # ---- finalization --------------------------------------------------
    def finalize(self, block):
        above = block.parent
        block.open = False
        t = block.type
        if t == "paragraph":
            self.finalize_paragraph(block)
        elif t == "code_block":
            if block.is_fenced:
                content = block.content
                nl = content.find("\n")
                first = content[:nl]
                block.info = unescape_string(first.strip(" \t"))
                block.literal = content[nl + 1:]
            else:
                block.literal = re.sub(r"(\n *)+$", "\n", block.content)
            block.content = ""
        elif t == "html_block":
            block.literal = re.sub(r"(\n *)+$", "", block.content)
            block.content = ""
        elif t == "list":
            self.finalize_list(block)
        self.tip = above

    def finalize_paragraph(self, block):
        ip = InlineParser(self.refmap)
        content = block.content
        has_defs = False
        while content[:1] == "[":
            pos = ip.parse_reference(content, self.refmap)
            if not pos:
                break
            content = content[pos:]
            has_defs = True
        block.content = content
        if has_defs and _is_blank(content):
            block.unlink()

    def finalize_list(self, block):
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

    @staticmethod
    def ends_with_blank_line(block):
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

    # ---- block starts --------------------------------------------------
    def parse_list_marker(self, container):
        line = self.line
        nns = self.next_nonspace
        rest = line[nns:]
        if self.indent >= 4:
            return None
        data = _ListData()
        data.tight = True
        data.marker_offset = self.indent
        m = _BULLET.match(rest)
        if m:
            data.type = "bullet"
            data.bullet_char = m.group(0)
            data.start = None
            data.delimiter = None
        else:
            m = _ORDERED.match(rest)
            if m and (container.type != "paragraph" or m.group(1) == "1"):
                data.type = "ordered"
                data.start = int(m.group(1))
                data.delimiter = m.group(2)
                data.bullet_char = None
            else:
                return None
        mlen = len(m.group(0))
        if len(rest) > mlen and rest[mlen] not in " \t":
            return None
        if container.type == "paragraph" and not _NONSPACE.search(rest, mlen):
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        spaces_start_col = self.column
        spaces_start_offset = self.offset
        while True:
            self.advance_offset(1, True)
            nextc = line[self.offset] if self.offset < len(line) else ""
            if not (self.column - spaces_start_col < 5 and nextc in (" ", "\t")):
                break
        blank_item = self.offset >= len(line)
        after = self.column - spaces_start_col
        if after >= 5 or after < 1 or blank_item:
            data.padding = mlen + 1
            self.column = spaces_start_col
            self.offset = spaces_start_offset
            if self.offset < len(line) and line[self.offset] in " \t":
                self.advance_offset(1, True)
        else:
            data.padding = mlen + after
        return data

    def try_block_starts(self, container):
        """Try each block start; return (container, result) where result 0 none, 1 container, 2 leaf."""
        line = self.line
        nns = self.next_nonspace
        n = len(line)
        c = line[nns] if nns < n else ""
        indented = self.indented

        # block quote
        if not indented and c == ">":
            self.advance_next_nonspace()
            self.advance_offset(1, False)
            if self.offset < n and line[self.offset] in " \t":
                self.advance_offset(1, True)
            self.close_unmatched_blocks()
            self.add_child("block_quote", nns)
            return 1
        # ATX heading
        if not indented and c == "#":
            m = _ATX.match(line, nns)
            if m:
                self.advance_next_nonspace()
                self.advance_offset(len(m.group(0)), False)
                self.close_unmatched_blocks()
                h = self.add_child("heading", nns)
                h.level = len(m.group(0).strip())
                rest = line[self.offset:]
                rest = _ATX_TRAIL1.sub("", rest)
                rest = _ATX_TRAIL2.sub("", rest)
                h.content = rest
                self.advance_offset(n - self.offset, False)
                return 2
        # fenced code
        if not indented and (c == "`" or c == "~"):
            m = _FENCE.match(line, nns)
            if m:
                flen = len(m.group(0))
                self.close_unmatched_blocks()
                cb = self.add_child("code_block", nns)
                cb.is_fenced = True
                cb.fence_length = flen
                cb.fence_char = m.group(0)[0]
                cb.fence_offset = self.indent
                self.advance_next_nonspace()
                self.advance_offset(flen, False)
                return 2
        # HTML block
        if not indented and c == "<":
            for bt in range(1, 8):
                if _HTML_OPEN[bt].match(line, nns) and (
                    bt < 7
                    or (
                        container.type != "paragraph"
                        and not (not self.all_closed and not self.blank and self.tip.type == "paragraph")
                    )
                ):
                    self.close_unmatched_blocks()
                    b = self.add_child("html_block", self.offset)
                    b.html_block_type = bt
                    return 2
        # setext heading
        if not indented and container.type == "paragraph" and c in ("=", "-"):
            m = _SETEXT.match(line, nns)
            if m:
                self.close_unmatched_blocks()
                ip = InlineParser(self.refmap)
                content = container.content
                while content[:1] == "[":
                    pos = ip.parse_reference(content, self.refmap)
                    if not pos:
                        break
                    content = content[pos:]
                container.content = content
                if len(content) > 0:
                    h = Node("heading", self.line_number)
                    h.level = 1 if c == "=" else 2
                    h.content = content
                    container.insert_after(h)
                    container.unlink()
                    self.tip = h
                    self.advance_offset(n - self.offset, False)
                    return 2
                return self._after_failed_setext(container)
        # thematic break
        if not indented and c in ("*", "_", "-") and _THEMATIC.match(line, nns):
            self.close_unmatched_blocks()
            self.add_child("thematic_break", nns)
            self.advance_offset(n - self.offset, False)
            return 2
        # list item
        if (not indented or container.type == "list") and c and c in "*+-0123456789":
            data = self.parse_list_marker(container)
            if data is not None:
                self.close_unmatched_blocks()
                if self.tip.type != "list" or not self._lists_match(self.tip.list_data, data):
                    lst = self.add_child("list", nns)
                    lst.list_data = data
                it = self.add_child("item", nns)
                it.list_data = data
                return 1
        # indented code
        if indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched_blocks()
            self.add_child("code_block", self.offset)
            return 2
        return 0

    def _after_failed_setext(self, container):
        # The paragraph consisted only of reference definitions; keep trying later starts.
        n = len(self.line)
        nns = self.next_nonspace
        c = self.line[nns] if nns < n else ""
        if c == "-" and _THEMATIC.match(self.line, nns):
            self.close_unmatched_blocks()
            self.add_child("thematic_break", nns)
            self.advance_offset(n - self.offset, False)
            return 2
        if c == "-":
            data = self.parse_list_marker(container)
            if data is not None:
                self.close_unmatched_blocks()
                lst = self.add_child("list", nns)
                lst.list_data = data
                it = self.add_child("item", nns)
                it.list_data = data
                return 1
        return 0

    @staticmethod
    def _lists_match(a, b):
        return a.type == b.type and a.delimiter == b.delimiter and a.bullet_char == b.bullet_char

    # ---- line incorporation -------------------------------------------
    def incorporate_line(self, ln):
        all_matched = True
        container = self.doc
        self.oldtip = self.tip
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partially_consumed_tab = False
        self.line_number += 1
        self.line = ln

        while True:
            last = container.last_child
            if last is None or not last.open:
                break
            container = last
            self.find_next_nonspace()
            r = self.continue_block(container)
            if r == 0:
                continue
            if r == 1:
                container = container.parent
                all_matched = False
                break
            return  # 2: line fully consumed (closing fence)
        self.all_closed = container is self.oldtip
        self.last_matched_container = container

        matched_leaf = container.type != "paragraph" and _accepts_lines(container.type)
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not _MAYBE_SPECIAL.match(ln, self.next_nonspace):
                self.advance_next_nonspace()
                break
            res = self.try_block_starts(container)
            if res == 1:
                container = self.tip
            elif res == 2:
                container = self.tip
                matched_leaf = True
            else:
                self.advance_next_nonspace()
                break

        if not self.all_closed and not self.blank and self.tip.type == "paragraph":
            self.add_line()
        else:
            self.close_unmatched_blocks()
            if self.blank and container.last_child is not None:
                container.last_child.last_line_blank = True
            t = container.type
            last_blank = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.is_fenced)
                or (t == "item" and container.first_child is None and container.start_line == self.line_number)
            )
            cont = container
            while cont is not None:
                cont.last_line_blank = last_blank
                cont = cont.parent
            if _accepts_lines(t):
                self.add_line()
                if t == "html_block" and 1 <= container.html_block_type <= 5 and _HTML_CLOSE[
                    container.html_block_type
                ].search(ln, self.offset):
                    self.finalize(container)
            elif self.offset < len(ln) and not self.blank:
                container = self.add_child("paragraph", self.offset)
                self.advance_next_nonspace()
                self.add_line()
