"""Block structure parsing (CommonMark 0.31.2 appendix algorithm)."""

import re

from .inlines import InlineParser, unescape_string
from .nodes import Node

_TAGS6 = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|"
    "footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|"
    "link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|"
    "section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul")
_ATTR = (r"(?:\s+[a-zA-Z_:][a-zA-Z0-9:._-]*"
         r"(?:\s*=\s*(?:[^\"'=<>`\x00-\x20]+|'[^']*'|\"[^\"]*\"))?)")
RE_HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:\s|>|$)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<[?]"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _TAGS6 + r")(?:\s|/?>|$)", re.I),
    re.compile(r"(?:<[A-Za-z][A-Za-z0-9-]*" + _ATTR + r"*\s*/?>|"
               r"</[A-Za-z][A-Za-z0-9-]*\s*>)\s*$"),
]
RE_HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]
RE_MAYBE_SPECIAL = re.compile(r"^[#`~*+_=<>0-9-]")
RE_THEMATIC = re.compile(
    r"^(?:\*[ \t]*){3,}$|^(?:_[ \t]*){3,}$|^(?:-[ \t]*){3,}$")
RE_ATX = re.compile(r"^#{1,6}(?:[ \t]+|$)")
RE_FENCE = re.compile(r"^`{3,}(?!.*`)|^~{3,}")
RE_CLOSE_FENCE = re.compile(r"^(?:`{3,}|~{3,})(?=[ \t]*$)")
RE_SETEXT = re.compile(r"^(?:=+|-+)[ \t]*$")
RE_BULLET = re.compile(r"^[*+-]")
RE_ORDERED = re.compile(r"^(\d{1,9})([.)])")
RE_BLANK = re.compile(r"^[ \t]*$")


def _ends_with_blank_line(block):
    while block is not None:
        if block.last_line_blank:
            return True
        if block.type in ("list", "item"):
            block = block.last_child
        else:
            break
    return False


def _can_contain(parent, child_type):
    t = parent.type
    if t in ("document", "block_quote", "item"):
        return child_type != "item"
    if t == "list":
        return child_type == "item"
    return False


class BlockParser:
    """Builds the block tree line by line, then parses inlines."""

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

    # -- offset helpers --------------------------------------------------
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

    # -- tree helpers ----------------------------------------------------
    def add_line(self):
        if self.partial_tab:
            self.offset += 1
            to_tab = 4 - (self.column % 4)
            self.tip.string_content += " " * to_tab
        self.tip.string_content += self.line[self.offset:] + "\n"

    def add_child(self, type_):
        while not _can_contain(self.tip, type_):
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

    def finalize(self, block):
        above = block.parent
        block.open = False
        t = block.type
        if t == "paragraph":
            has_ref = False
            content = block.string_content
            while content[:1] == "[":
                pos = self.inline.parse_reference(content)
                if not pos:
                    break
                content = content[pos:]
                has_ref = True
            block.string_content = content
            if has_ref and RE_BLANK.match(content.replace("\n", " ")):
                block.unlink()
        elif t == "code_block":
            if block.is_fenced:
                content = block.string_content
                nl = content.find("\n")
                first = content[:nl]
                block.info = unescape_string(first.strip())
                block.literal = content[nl + 1:]
            else:
                lines = block.string_content.split("\n")
                while lines and RE_BLANK.match(lines[-1]):
                    lines.pop()
                block.literal = "\n".join(lines) + "\n"
            block.string_content = ""
        elif t == "html_block":
            block.literal = re.sub(r"(\n *)+$", "", block.string_content)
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
                    if _ends_with_blank_line(sub) and (
                            item.next is not None or sub.next is not None):
                        block.tight = False
                        break
                    sub = sub.next
                if not block.tight:
                    break
                item = item.next
        self.tip = above

    # -- continuation ----------------------------------------------------
    def continue_block(self, c):
        """Return 0 matched, 1 not matched, 2 line fully consumed."""
        t = c.type
        if t == "document" or t == "list":
            return 0
        if t == "block_quote":
            if not self.indented and self.line[self.next_nonspace:self.next_nonspace + 1] == ">":
                self.advance_next_nonspace()
                self.advance_offset(1, False)
                if self.line[self.offset:self.offset + 1] in (" ", "\t"):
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
        if t == "code_block":
            if c.is_fenced:
                m = None
                if self.indent <= 3 and \
                        self.line[self.next_nonspace:self.next_nonspace + 1] == c.fence_char:
                    m = RE_CLOSE_FENCE.match(self.line[self.next_nonspace:])
                if m and len(m.group()) >= c.fence_length:
                    self.finalize(c)
                    return 2
                i = c.fence_offset
                while i > 0 and self.line[self.offset:self.offset + 1] in (" ", "\t"):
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
        return 1  # heading, thematic_break

    # -- block starts ----------------------------------------------------
    def parse_list_marker(self, container):
        line = self.line
        rest = line[self.next_nonspace:]
        if self.indent >= 4:
            return None
        data = {"tight": True, "marker_offset": self.indent}
        m = RE_BULLET.match(rest)
        if m:
            data["type"] = "bullet"
            data["bullet_char"] = m.group()
        else:
            m = RE_ORDERED.match(rest)
            if m and (container.type != "paragraph" or m.group(1) == "1"):
                data["type"] = "ordered"
                data["start"] = int(m.group(1))
                data["delimiter"] = m.group(2)
            else:
                return None
        mlen = len(m.group())
        after = rest[mlen:mlen + 1]
        if after not in ("", " ", "\t"):
            return None
        if container.type == "paragraph" and RE_BLANK.match(rest[mlen:]):
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        start_col = self.column
        start_off = self.offset
        while True:
            self.advance_offset(1, True)
            nc = line[self.offset:self.offset + 1]
            if not (self.column - start_col < 5 and nc in (" ", "\t")):
                break
        blank_item = self.offset >= len(line)
        spaces = self.column - start_col
        if spaces >= 5 or spaces < 1 or blank_item:
            data["padding"] = mlen + 1
            self.column = start_col
            self.offset = start_off
            if line[self.offset:self.offset + 1] in (" ", "\t"):
                self.advance_offset(1, True)
        else:
            data["padding"] = mlen + spaces
        return data

    @staticmethod
    def _lists_match(a, b):
        return (a["type"] == b["type"] and a.get("delimiter") == b.get("delimiter")
                and a.get("bullet_char") == b.get("bullet_char"))

    def try_starts(self, container):
        """Try each block start; return (result, container)."""
        line = self.line
        ns = self.next_nonspace
        rest = line[ns:]
        first = rest[:1]
        indented = self.indented
        # block quote
        if not indented and first == ">":
            self.advance_next_nonspace()
            self.advance_offset(1, False)
            if line[self.offset:self.offset + 1] in (" ", "\t"):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote")
            return 1
        # ATX heading
        if not indented and first == "#":
            m = RE_ATX.match(rest)
            if m:
                self.advance_next_nonspace()
                self.advance_offset(len(m.group()), False)
                self.close_unmatched()
                h = self.add_child("heading")
                h.level = len(m.group().strip())
                content = line[self.offset:]
                content = re.sub(r"^[ \t]*#+[ \t]*$", "", content)
                content = re.sub(r"[ \t]+#+[ \t]*$", "", content)
                h.string_content = content
                self.advance_offset(len(line) - self.offset, False)
                return 2
        # fenced code
        if not indented and (first == "`" or first == "~"):
            m = RE_FENCE.match(rest)
            if m:
                flen = len(m.group())
                self.close_unmatched()
                cb = self.add_child("code_block")
                cb.is_fenced = True
                cb.fence_length = flen
                cb.fence_char = m.group()[0]
                cb.fence_offset = self.indent
                self.advance_next_nonspace()
                self.advance_offset(flen, False)
                return 2
        # HTML block
        if not indented and first == "<":
            for bt in range(1, 8):
                if RE_HTML_OPEN[bt].match(rest) and (
                        bt < 7 or (container.type != "paragraph" and not (
                            not self.all_closed and not self.blank
                            and self.tip.type == "paragraph"))):
                    self.close_unmatched()
                    b = self.add_child("html_block")
                    b.html_block_type = bt
                    return 2
        # setext heading
        if not indented and container.type == "paragraph" and first in ("=", "-"):
            m = RE_SETEXT.match(rest)
            if m:
                self.close_unmatched()
                content = container.string_content
                while content[:1] == "[":
                    pos = self.inline.parse_reference(content)
                    if not pos:
                        break
                    content = content[pos:]
                container.string_content = content
                if content:
                    h = Node("heading")
                    h.level = 1 if m.group()[0] == "=" else 2
                    h.string_content = content
                    h.start_line = container.start_line
                    container.insert_after(h)
                    container.unlink()
                    self.tip = h
                    self.advance_offset(len(line) - self.offset, False)
                    return 2
                # paragraph consisted only of definitions: fall through
        # thematic break
        if not indented and first in ("*", "_", "-") and RE_THEMATIC.match(rest):
            self.close_unmatched()
            self.add_child("thematic_break")
            self.advance_offset(len(line) - self.offset, False)
            return 2
        # list item
        if not indented or container.type == "list":
            data = self.parse_list_marker(container)
            if data is not None:
                self.close_unmatched()
                if self.tip.type != "list" or not self._lists_match(
                        self.tip.list_data, data):
                    lst = self.add_child("list")
                    lst.list_data = data
                item = self.add_child("item")
                item.list_data = data
                return 1
        # indented code
        if indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child("code_block")
            return 2
        return 0

    # -- main ------------------------------------------------------------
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
        matched_leaf = container.type in ("code_block", "html_block")
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not RE_MAYBE_SPECIAL.match(ln[self.next_nonspace:self.next_nonspace + 1] or " "):
                self.advance_next_nonspace()
                break
            res = self.try_starts(container)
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
            self.close_unmatched()
            if self.blank and container.last_child is not None:
                container.last_child.last_line_blank = True
            t = container.type
            llb = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.is_fenced)
                or (t == "item" and container.first_child is None
                    and container.start_line == self.line_number))
            c = container
            while c is not None:
                c.last_line_blank = llb
                c = c.parent
            if t in ("code_block", "html_block", "paragraph"):
                self.add_line()
                if t == "html_block" and 1 <= container.html_block_type <= 5 and \
                        RE_HTML_CLOSE[container.html_block_type].search(
                            self.line[self.offset:]):
                    self.finalize(container)
            elif self.offset < len(ln) and not self.blank:
                container = self.add_child("paragraph")
                self.advance_next_nonspace()
                self.add_line()

    def parse(self, text):
        text = text.replace("\0", "\ufffd")
        lines = re.split(r"\r\n|\n|\r", text)
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
        for node, entering in self.doc.walk():
            if entering and node.type in ("paragraph", "heading"):
                self.inline.parse_inlines(node)
        return self.doc
