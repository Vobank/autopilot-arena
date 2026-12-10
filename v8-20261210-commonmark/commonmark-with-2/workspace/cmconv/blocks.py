"""Block structure parser (CommonMark 0.31.2, section 'Blocks and inlines')."""

import re

from .inlines import parse_reference
from .nodes import Node
from .util import unescape_string

_SPACES_RE = re.compile(r" *")
_MAYBE_SPECIAL = re.compile(r"[#`~*+_=<>0-9-]")
_ATX_RE = re.compile(r"#{1,6}(?:[ \t]+|$)")
_FENCE_RE = re.compile(r"`{3,}(?!.*`)|~{3,}")
_CLOSE_FENCE_RE = re.compile(r"(?:`{3,}|~{3,})(?=[ \t]*$)")
_SETEXT_RE = re.compile(r"(?:=+|-+)[ \t]*$")
_HRULE_RE = re.compile(r"(?:(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}|(?:-[ \t]*){3,})$")
_BULLET_RE = re.compile(r"[*+-]")
_ORDERED_RE = re.compile(r"(\d{1,9})([.)])")
_ATX_TRAIL1 = re.compile(r"^[ \t]*#+[ \t]*$")
_ATX_TRAIL2 = re.compile(r"[ \t]+#+[ \t]*$")
_TRAILING_BLANK = re.compile(r"(\n *)+$")

_BLOCK_NAMES = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|"
    "footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|"
    "legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|"
    "param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
    "track|ul"
)
_TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
_ATTR = r"""(?:\s+[a-zA-Z_:][a-zA-Z0-9:._-]*(?:\s*=\s*(?:[^\s"'=<>`]+|'[^']*'|"[^"]*"))?)"""
_OPENTAG = "<" + _TAGNAME + _ATTR + r"*\s*/?>"
_CLOSETAG = "</" + _TAGNAME + r"\s*>"

_HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:\s|>|$)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<[?]"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _BLOCK_NAMES + r")(?:\s|/?>|$)", re.I),
    re.compile(r"(?:" + _OPENTAG + "|" + _CLOSETAG + r")\s*$", re.I),
]
_HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]


def _can_contain(parent_type, child_type):
    if parent_type in ("document", "block_quote", "item"):
        return child_type != "item"
    if parent_type == "list":
        return child_type == "item"
    return False


def _ends_with_blank_line(block):
    while block is not None:
        if block.last_line_blank:
            return True
        if block.type in ("list", "item"):
            block = block.last_child
        else:
            break
    return False


class BlockParser:
    """Parses a document line by line into a tree of block nodes."""

    def __init__(self):
        self.doc = Node("document")
        self.tip = self.doc
        self.oldtip = self.doc
        self.refmap = {}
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
        self.last_matched = self.doc

    def parse(self, text):
        """Parse ``text`` and return the document node."""
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "�")
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
        return self.doc

    # -- line scanning helpers ------------------------------------------

    def find_next_nonspace(self):
        line = self.line
        i = self.offset
        cols = self.column
        n = len(line)
        while i < n:
            c = line[i]
            if c == " ":
                j = _SPACES_RE.match(line, i).end()
                cols += j - i
                i = j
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
        self.partially_consumed_tab = False

    def advance_offset(self, count, columns=False):
        line = self.line
        n = len(line)
        if count > 4:
            end = min(n, self.offset + count)
            if "\t" not in line[self.offset:end]:
                self.partially_consumed_tab = False
                self.column += end - self.offset
                count -= end - self.offset
                self.offset = end
        while count > 0 and self.offset < n:
            if line[self.offset] == "\t":
                chars_to_tab = 4 - (self.column % 4)
                if columns:
                    self.partially_consumed_tab = chars_to_tab > count
                    adv = min(count, chars_to_tab)
                    self.column += adv
                    if not self.partially_consumed_tab:
                        self.offset += 1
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

    def peek(self, i):
        return self.line[i] if i < len(self.line) else None

    # -- tree helpers ---------------------------------------------------

    def add_line(self):
        if self.partially_consumed_tab:
            self.offset += 1
            chars_to_tab = 4 - (self.column % 4)
            self.tip.string_content += " " * chars_to_tab
        self.tip.string_content += self.line[self.offset:] + "\n"

    def add_child(self, type):
        while not _can_contain(self.tip.type, type):
            self.finalize(self.tip)
        node = Node(type)
        node.start_line = self.line_number
        self.tip.append_child(node)
        self.tip = node
        return node

    def close_unmatched_blocks(self):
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
            content = block.string_content
            while content.startswith("["):
                pos = parse_reference(content, self.refmap)
                if not pos:
                    break
                content = content[pos:]
            block.string_content = content
            if content.strip(" \t\n") == "":
                block.unlink()
        elif t == "code_block":
            content = block.string_content
            if block.fenced:
                nl = content.find("\n")
                first = content[:nl] if nl >= 0 else content
                block.info = unescape_string(first.strip())
                block.literal = content[nl + 1:] if nl >= 0 else ""
            else:
                block.literal = _TRAILING_BLANK.sub("\n", content)
            block.string_content = ""
        elif t == "html_block":
            block.literal = _TRAILING_BLANK.sub("", block.string_content)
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

    # -- continuation ---------------------------------------------------

    def continue_block(self, container):
        """Return 0 (matched), 1 (not matched) or 2 (line consumed)."""
        t = container.type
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
            if self.blank:
                if container.first_child is None:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= container.marker_offset + container.padding:
                self.advance_offset(container.marker_offset + container.padding, True)
            else:
                return 1
            return 0
        if t == "code_block":
            if container.fenced:
                if self.indent <= 3 and self.peek(self.next_nonspace) == container.fence_char:
                    m = _CLOSE_FENCE_RE.match(self.line, self.next_nonspace)
                    if m and len(m.group(0)) >= container.fence_length:
                        self.last_line_length = len(self.line)
                        self.finalize(container)
                        return 2
                i = container.fence_offset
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
            return 1 if self.blank and container.html_type in (6, 7) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 1  # heading, thematic_break

    # -- block starts ---------------------------------------------------

    def start_block_quote(self, container):
        if not self.indented and self.peek(self.next_nonspace) == ">":
            self.advance_next_nonspace()
            self.advance_offset(1)
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
            self.close_unmatched_blocks()
            self.add_child("block_quote")
            return 1
        return 0

    def start_atx(self, container):
        if self.indented:
            return 0
        m = _ATX_RE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.advance_next_nonspace()
        self.advance_offset(len(m.group(0)))
        self.close_unmatched_blocks()
        h = self.add_child("heading")
        h.level = len(m.group(0).strip())
        content = self.line[self.offset:]
        content = _ATX_TRAIL1.sub("", content)
        content = _ATX_TRAIL2.sub("", content)
        h.string_content = content
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_fenced(self, container):
        if self.indented:
            return 0
        m = _FENCE_RE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        fence_len = len(m.group(0))
        self.close_unmatched_blocks()
        b = self.add_child("code_block")
        b.fenced = True
        b.fence_length = fence_len
        b.fence_char = m.group(0)[0]
        b.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(fence_len)
        return 2

    def start_html(self, container):
        if self.indented or self.peek(self.next_nonspace) != "<":
            return 0
        s = self.line[self.next_nonspace:]
        for bt in range(1, 8):
            if _HTML_OPEN[bt].match(s):
                if bt < 7 or (
                    container.type != "paragraph"
                    and not (not self.all_closed and not self.blank and self.tip.type == "paragraph")
                ):
                    self.close_unmatched_blocks()
                    b = self.add_child("html_block")
                    b.html_type = bt
                    return 2
        return 0

    def start_setext(self, container):
        if self.indented or container.type != "paragraph":
            return 0
        m = _SETEXT_RE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched_blocks()
        content = container.string_content
        while content.startswith("["):
            pos = parse_reference(content, self.refmap)
            if not pos:
                break
            content = content[pos:]
        container.string_content = content
        if content.strip(" \t\n") == "":
            return 0
        h = Node("heading")
        h.level = 1 if m.group(0)[0] == "=" else 2
        h.string_content = content
        h.start_line = container.start_line
        container.insert_after(h)
        container.unlink()
        self.tip = h
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_thematic(self, container):
        if self.indented or not _HRULE_RE.match(self.line, self.next_nonspace):
            return 0
        self.close_unmatched_blocks()
        self.add_child("thematic_break")
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        rest = self.line[self.next_nonspace:]
        m = _BULLET_RE.match(rest)
        data = {}
        if m:
            data["type"] = "bullet"
            data["bullet_char"] = m.group(0)
            data["delimiter"] = None
            data["start"] = 1
        else:
            m = _ORDERED_RE.match(rest)
            if not m or (container.type == "paragraph" and m.group(1) != "1"):
                return None
            data["type"] = "ordered"
            data["start"] = int(m.group(1))
            data["delimiter"] = m.group(2)
            data["bullet_char"] = None
        mlen = len(m.group(0))
        nextc = self.peek(self.next_nonspace + mlen)
        if nextc is not None and nextc not in (" ", "\t"):
            return None
        if container.type == "paragraph" and not rest[mlen:].strip(" \t"):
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

    def start_list_item(self, container):
        if self.indented and container.type != "list":
            return 0
        saved = (self.offset, self.column, self.partially_consumed_tab)
        data = self.parse_list_marker(container)
        if data is None:
            self.offset, self.column, self.partially_consumed_tab = saved
            return 0
        data["marker_offset"] = self.indent
        self.close_unmatched_blocks()
        if self.tip.type != "list" or not (
            self.tip.list_type == data["type"]
            and self.tip.delimiter == data["delimiter"]
            and self.tip.bullet_char == data["bullet_char"]
        ):
            lst = self.add_child("list")
            lst.list_type = data["type"]
            lst.delimiter = data["delimiter"]
            lst.bullet_char = data["bullet_char"]
            lst.start = data["start"]
        item = self.add_child("item")
        item.marker_offset = data["marker_offset"]
        item.padding = data["padding"]
        return 1

    def start_indented_code(self, container):
        if self.indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched_blocks()
            self.add_child("code_block")
            return 2
        return 0

    # -- main per-line routine ------------------------------------------

    def incorporate_line(self, ln):
        self.oldtip = self.tip
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partially_consumed_tab = False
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
            r = self.continue_block(container)
            if r == 1:
                all_matched = False
            elif r == 2:
                return
            if not all_matched:
                container = container.parent
                break

        self.all_closed = container is self.oldtip
        self.last_matched = container
        matched_leaf = container.type != "paragraph" and container.type in (
            "code_block", "html_block")

        starts = (
            self.start_block_quote, self.start_atx, self.start_fenced,
            self.start_html, self.start_setext, self.start_thematic,
            self.start_list_item, self.start_indented_code,
        )
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not _MAYBE_SPECIAL.match(self.line, self.next_nonspace):
                self.advance_next_nonspace()
                break
            for st in starts:
                res = st(container)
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
            self.close_unmatched_blocks()
            if self.blank and container.last_child is not None:
                container.last_child.last_line_blank = True
            t = container.type
            last_blank = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.fenced)
                or (t == "item" and container.first_child is None
                    and container.start_line == self.line_number)
            )
            cont = container
            while cont is not None:
                cont.last_line_blank = last_blank
                cont = cont.parent
            if t in ("paragraph", "code_block", "html_block"):
                self.add_line()
                if t == "html_block" and 1 <= container.html_type <= 5 and \
                        _HTML_CLOSE[container.html_type].search(self.line, self.offset):
                    self.finalize(container)
            elif self.offset < len(self.line) and not self.blank:
                container = self.add_child("paragraph")
                self.advance_next_nonspace()
                self.add_line()
