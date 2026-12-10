"""Block-structure parser (line-by-line, open-container-stack algorithm)."""

import re

from .inlines import CLOSETAG, OPENTAG, InlineParser
from .node import Node
from .util import unescape_string

CODE_INDENT = 4

_HTML_BLOCK_NAMES = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|"
    "footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|"
    "legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|"
    "param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
    "track|ul"
)
_I = re.I
HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:[ \t]|>|$)", _I),
    re.compile(r"<!--"),
    re.compile(r"<\?"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _HTML_BLOCK_NAMES + r")(?:[ \t]|/?>|$)", _I),
    re.compile(r"(?:" + OPENTAG + "|" + CLOSETAG + r")[ \t]*$", _I),
]
HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", _I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]
THEMATIC_RE = re.compile(
    r"(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$")
ATX_RE = re.compile(r"#{1,6}(?:[ \t]+|$)")
FENCE_RE = re.compile(r"`{3,}(?!.*`)|~{3,}")
CLOSING_FENCE_RE = re.compile(r"(?:`{3,}|~{3,})[ \t]*$")
SETEXT_RE = re.compile(r"(?:=+|-+)[ \t]*$")
BULLET_RE = re.compile(r"[*+-]")
ORDERED_RE = re.compile(r"(\d{1,9})([.)])")
ATX_TRAIL1 = re.compile(r"^[ \t]*#+[ \t]*$")
ATX_TRAIL2 = re.compile(r"[ \t]+#+[ \t]*$")
TRAILING_BLANK_LINES = re.compile(r"(?:\n *)+$")
LINE_SPLIT = re.compile(r"\r\n|\n|\r")
MAYBE_SPECIAL = frozenset("#`~*+_=<>-0123456789")


def _is_space_or_tab(c):
    return c == " " or c == "\t"


def _lists_match(a, b):
    return (a["type"] == b["type"] and a["delimiter"] == b["delimiter"]
            and a["bullet_char"] == b["bullet_char"])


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


def _can_contain(parent_type, child_type):
    if parent_type in ("document", "block_quote", "item"):
        return child_type != "item"
    if parent_type == "list":
        return child_type == "item"
    return False


class Parser:
    """Parses a whole document into a tree of `Node`s."""

    def __init__(self):
        self.doc = Node("document", 1)
        self.tip = self.doc
        self.refmap = {}
        self.inline = InlineParser(self.refmap)
        self.line_number = 0
        self.line = ""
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
        self.old_tip = self.doc

    # -- low-level line helpers -------------------------------------------
    def peek(self, i):
        return self.line[i] if i < len(self.line) else ""

    def find_next_nonspace(self):
        ln = self.line
        i = self.offset
        cols = self.column
        n = len(ln)
        while i < n:
            c = ln[i]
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
        self.indented = self.indent >= CODE_INDENT

    def advance_next_nonspace(self):
        self.offset = self.next_nonspace
        self.column = self.next_nonspace_column
        self.partially_consumed_tab = False

    def advance_offset(self, count, columns):
        ln = self.line
        n = len(ln)
        while count > 0 and self.offset < n:
            c = ln[self.offset]
            if c == "\t":
                chars_to_tab = 4 - (self.column % 4)
                if columns:
                    self.partially_consumed_tab = chars_to_tab > count
                    adv = min(count, chars_to_tab)
                    self.column += adv
                    self.offset += 0 if self.partially_consumed_tab else 1
                    count -= adv
                else:
                    self.partially_consumed_tab = False
                    self.column += chars_to_tab
                    self.offset += 1
                    count -= 1
            else:
                self.partially_consumed_tab = False
                self.offset += 1
                self.column += 1
                count -= 1

    def add_line(self):
        if self.partially_consumed_tab:
            self.offset += 1
            chars_to_tab = 4 - (self.column % 4)
            self.tip.string_content += " " * chars_to_tab
        self.tip.string_content += self.line[self.offset:] + "\n"

    def add_child(self, type_, offset):
        while not _can_contain(self.tip.type, type_):
            self.finalize(self.tip, self.line_number - 1)
        node = Node(type_, self.line_number)
        self.tip.append_child(node)
        self.tip = node
        return node

    def close_unmatched_blocks(self):
        if not self.all_closed:
            while self.old_tip is not self.last_matched_container:
                parent = self.old_tip.parent
                self.finalize(self.old_tip, self.line_number - 1)
                self.old_tip = parent
            self.all_closed = True

    # -- finalisation ------------------------------------------------------
    def finalize(self, block, line_number):
        above = block.parent
        block.open = False
        t = block.type
        if t == "paragraph":
            has_defs = False
            content = block.string_content
            while content[:1] == "[":
                pos = self.inline.parse_reference(content)
                if not pos:
                    break
                content = content[pos:]
                has_defs = True
            block.string_content = content
            if has_defs and content.strip(" \t\n") == "":
                block.unlink()
        elif t == "code_block":
            if block.is_fenced:
                content = block.string_content
                nl = content.find("\n")
                first = content[:nl]
                rest = content[nl + 1:]
                block.info = unescape_string(first.strip(" \t"))
                block.literal = rest
            else:
                block.literal = TRAILING_BLANK_LINES.sub("\n", block.string_content)
            block.string_content = ""
        elif t == "html_block":
            block.literal = re.sub(r"(\n *)+$", "", block.string_content)
            block.string_content = ""
        elif t == "list":
            tight = True
            item = block.first_child
            while item is not None:
                if _ends_with_blank_line(item) and item.next is not None:
                    tight = False
                    break
                sub = item.first_child
                while sub is not None:
                    if _ends_with_blank_line(sub) and (item.next is not None or sub.next is not None):
                        tight = False
                        break
                    sub = sub.next
                if not tight:
                    break
                item = item.next
            block.list_data["tight"] = tight
        self.tip = above

    # -- continuation ------------------------------------------------------
    def _continue(self, container):
        """0 = matched, 1 = not matched, 2 = line fully handled."""
        t = container.type
        if t in ("document", "list"):
            return 0
        if t == "block_quote":
            if not self.indented and self.peek(self.next_nonspace) == ">":
                self.advance_next_nonspace()
                self.advance_offset(1, False)
                if _is_space_or_tab(self.peek(self.offset)):
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == "item":
            ld = container.list_data
            if self.blank:
                if container.first_child is None:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= ld["marker_offset"] + ld["padding"]:
                self.advance_offset(ld["marker_offset"] + ld["padding"], True)
            else:
                return 1
            return 0
        if t == "code_block":
            if container.is_fenced:
                ln = self.line
                if (self.indent <= 3 and self.peek(self.next_nonspace) == container.fence_char):
                    m = CLOSING_FENCE_RE.match(ln, self.next_nonspace)
                    if m and (m.end() - self.next_nonspace) and \
                            len(m.group(0).rstrip(" \t")) >= container.fence_length:
                        self.finalize(container, self.line_number)
                        return 2
                i = container.fence_offset
                while i > 0 and _is_space_or_tab(self.peek(self.offset)):
                    self.advance_offset(1, True)
                    i -= 1
            else:
                if self.indent >= CODE_INDENT:
                    self.advance_offset(CODE_INDENT, True)
                elif self.blank:
                    self.advance_next_nonspace()
                else:
                    return 1
            return 0
        if t == "html_block":
            return 1 if (self.blank and container.html_block_type in (6, 7)) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 1  # heading, thematic_break

    # -- block starts ------------------------------------------------------
    def _start_block_quote(self, container):
        if not self.indented and self.peek(self.next_nonspace) == ">":
            self.advance_next_nonspace()
            self.advance_offset(1, False)
            if _is_space_or_tab(self.peek(self.offset)):
                self.advance_offset(1, True)
            self.close_unmatched_blocks()
            self.add_child("block_quote", self.next_nonspace)
            return 1
        return 0

    def _start_atx(self, container):
        if self.indented:
            return 0
        m = ATX_RE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.advance_next_nonspace()
        self.advance_offset(len(m.group(0)), False)
        self.close_unmatched_blocks()
        node = self.add_child("heading", self.next_nonspace)
        node.level = len(m.group(0).strip(" \t"))
        rest = self.line[self.offset:]
        rest = ATX_TRAIL1.sub("", rest)
        rest = ATX_TRAIL2.sub("", rest)
        node.string_content = rest
        self.advance_offset(len(self.line) - self.offset, False)
        return 2

    def _start_fence(self, container):
        if self.indented:
            return 0
        m = FENCE_RE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        fence_length = len(m.group(0))
        self.close_unmatched_blocks()
        node = self.add_child("code_block", self.next_nonspace)
        node.is_fenced = True
        node.fence_length = fence_length
        node.fence_char = m.group(0)[0]
        node.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(fence_length, False)
        return 2

    def _start_html(self, container):
        if self.indented or self.peek(self.next_nonspace) != "<":
            return 0
        s = self.line[self.next_nonspace:]
        for bt in range(1, 8):
            if HTML_OPEN[bt].match(s) and (
                    bt < 7 or (container.type != "paragraph"
                               and not (not self.all_closed and not self.blank
                                        and self.tip.type == "paragraph"))):
                self.close_unmatched_blocks()
                b = self.add_child("html_block", self.offset)
                b.html_block_type = bt
                return 2
        return 0

    def _start_setext(self, container):
        if self.indented or container.type != "paragraph":
            return 0
        m = SETEXT_RE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched_blocks()
        content = container.string_content
        while content[:1] == "[":
            pos = self.inline.parse_reference(content)
            if not pos:
                break
            content = content[pos:]
        container.string_content = content
        if len(content) > 0:
            heading = Node("heading", container.start_line)
            heading.level = 1 if m.group(0)[0] == "=" else 2
            heading.string_content = content
            container.insert_after(heading)
            container.unlink()
            self.tip = heading
            self.advance_offset(len(self.line) - self.offset, False)
            return 2
        return 0

    def _start_thematic(self, container):
        if self.indented or not THEMATIC_RE.match(self.line, self.next_nonspace):
            return 0
        self.close_unmatched_blocks()
        self.add_child("thematic_break", self.next_nonspace)
        self.advance_offset(len(self.line) - self.offset, False)
        return 2

    def _start_list_item(self, container):
        if self.indented and container.type != "list":
            return 0
        data = self._parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched_blocks()
        if self.tip.type != "list" or not _lists_match(container.list_data, data):
            container = self.add_child("list", self.next_nonspace)
            container.list_data = data
        item = self.add_child("item", self.next_nonspace)
        item.list_data = data
        return 1

    def _start_indented_code(self, container):
        if self.indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(CODE_INDENT, True)
            self.close_unmatched_blocks()
            self.add_child("code_block", self.offset)
            return 2
        return 0

    def _parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        ln = self.line
        data = {"type": None, "tight": True, "bullet_char": None, "start": None,
                "delimiter": None, "padding": 0, "marker_offset": self.indent}
        m = BULLET_RE.match(ln, self.next_nonspace)
        if m:
            data["type"] = "bullet"
            data["bullet_char"] = m.group(0)
        else:
            m = ORDERED_RE.match(ln, self.next_nonspace)
            if m and (container.type != "paragraph" or m.group(1) == "1"):
                data["type"] = "ordered"
                data["start"] = int(m.group(1))
                data["delimiter"] = m.group(2)
            else:
                return None
        mlen = m.end() - m.start()
        nextc = self.peek(self.next_nonspace + mlen)
        if not (nextc == "" or nextc == " " or nextc == "\t"):
            return None
        if container.type == "paragraph" and ln[self.next_nonspace + mlen:].strip(" \t") == "":
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        spaces_start_col = self.column
        spaces_start_offset = self.offset
        while True:
            self.advance_offset(1, True)
            nextc = self.peek(self.offset)
            if not (self.column - spaces_start_col < 5 and _is_space_or_tab(nextc)):
                break
        blank_item = self.peek(self.offset) == ""
        spaces_after = self.column - spaces_start_col
        if spaces_after >= 5 or spaces_after < 1 or blank_item:
            data["padding"] = mlen + 1
            self.column = spaces_start_col
            self.offset = spaces_start_offset
            if _is_space_or_tab(self.peek(self.offset)):
                self.advance_offset(1, True)
        else:
            data["padding"] = mlen + spaces_after
        return data

    # -- per-line driver ---------------------------------------------------
    def incorporate_line(self, ln):
        all_matched = True
        container = self.doc
        self.old_tip = self.tip
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partially_consumed_tab = False
        self.line_number += 1
        ln = ln.replace("\x00", "�")
        self.line = ln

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

        self.all_closed = container is self.old_tip
        self.last_matched_container = container

        matched_leaf = container.type != "paragraph" and container.type in (
            "code_block", "html_block")
        starts = self._starts
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and self.peek(self.next_nonspace) not in MAYBE_SPECIAL:
                self.advance_next_nonspace()
                break
            if not self.indented and self.next_nonspace >= len(ln):
                self.advance_next_nonspace()
                break
            i = 0
            while i < len(starts):
                res = starts[i](self, container)
                if res == 1:
                    container = self.tip
                    break
                if res == 2:
                    container = self.tip
                    matched_leaf = True
                    break
                i += 1
            if i == len(starts):
                self.advance_next_nonspace()
                break

        if not self.all_closed and not self.blank and self.tip.type == "paragraph":
            self.add_line()
        else:
            self.close_unmatched_blocks()
            if self.blank and container.last_child is not None:
                container.last_child.last_line_blank = True
            t = container.type
            last_line_blank = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.is_fenced)
                or (t == "item" and container.first_child is None
                    and container.start_line == self.line_number))
            cont = container
            while cont is not None:
                cont.last_line_blank = last_line_blank
                cont = cont.parent
            if t in ("paragraph", "code_block", "html_block"):
                self.add_line()
                if t == "html_block" and 1 <= container.html_block_type <= 5 and \
                        HTML_CLOSE[container.html_block_type].search(ln, self.offset):
                    self.finalize(container, self.line_number)
            elif self.offset < len(ln) and not self.blank:
                container = self.add_child("paragraph", self.offset)
                self.advance_next_nonspace()
                self.add_line()

    def parse(self, text):
        lines = LINE_SPLIT.split(text)
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip, len(lines))
        self._process_inlines(self.doc)
        return self.doc

    def _process_inlines(self, root):
        stack = [root]
        while stack:
            node = stack.pop()
            if node.type in ("paragraph", "heading"):
                self.inline.parse(node)
            else:
                child = node.first_child
                while child is not None:
                    stack.append(child)
                    child = child.next


Parser._starts = [
    Parser._start_block_quote, Parser._start_atx, Parser._start_fence,
    Parser._start_html, Parser._start_setext, Parser._start_thematic,
    Parser._start_list_item, Parser._start_indented_code,
]
