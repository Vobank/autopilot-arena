"""Block structure parsing (line-by-line, container stack)."""
import re

from .common import Node, unescape_string
from .inlines import InlineParser, OPENTAG, CLOSETAG

_TAGS6 = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|"
    "footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|"
    "legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|"
    "param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
    "track|ul"
)
HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|textarea|style)(?:[ \t\n\v\f\r>]|$)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<\?"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _TAGS6 + r")(?:[ \t\n\v\f\r]|/?>|$)", re.I),
    re.compile(r"(?:" + OPENTAG + "|" + CLOSETAG + r")[ \t\v\f]*$"),
]
HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|textarea|style)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]

RE_ATX = re.compile(r"#{1,6}(?:[ \t]+|$)")
RE_FENCE_OPEN = re.compile(r"`{3,}(?!.*`)|~{3,}")
RE_FENCE_CLOSE = re.compile(r"(?:`{3,}|~{3,})(?=[ \t]*$)")
RE_SETEXT = re.compile(r"(?:=+|-+)[ \t]*$")
RE_THEMATIC = re.compile(r"(?:(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}|(?:-[ \t]*){3,})$")
RE_BULLET = re.compile(r"[*+-]")
RE_ORDERED = re.compile(r"(\d{1,9})([.)])")
RE_ATX_TRAIL = re.compile(r"[ \t]+#+[ \t]*$")
RE_ATX_ONLY = re.compile(r"[ \t]*#+[ \t]*$")
RE_NONSPACE = re.compile(r"[^ \t\f\v\r\n]")
RE_TRAIL_BLANK = re.compile(r"(\n *)+$")


class ListData:
    __slots__ = ("type", "tight", "bullet_char", "start", "delimiter",
                 "padding", "marker_offset")


def _is_blank(s):
    return RE_NONSPACE.search(s) is None


class BlockParser:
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
        self.ref_parser = InlineParser(self.refmap)

    # ------------------------------------------------------------- helpers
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
        self.partially_consumed_tab = False

    def advance_offset(self, count, columns):
        line = self.line
        n = len(line)
        while count > 0 and self.offset < n:
            c = line[self.offset]
            if c == "\t":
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

    def add_line(self):
        if self.partially_consumed_tab:
            self.offset += 1
            chars_to_tab = 4 - (self.column % 4)
            self.tip.string_content += " " * chars_to_tab
        self.tip.string_content += self.line[self.offset:] + "\n"

    def add_child(self, type_, offset):
        while not self.can_contain(self.tip.type, type_):
            self.finalize(self.tip)
        node = Node(type_)
        node.start_line = self.line_number
        self.tip.append_child(node)
        self.tip = node
        return node

    @staticmethod
    def can_contain(parent, child):
        if parent in ("document", "block_quote", "item"):
            return child != "item"
        if parent == "list":
            return child == "item"
        return False

    def close_unmatched(self):
        if not self.all_closed:
            while self.oldtip is not self.last_matched:
                parent = self.oldtip.parent
                self.finalize(self.oldtip)
                self.oldtip = parent
            self.all_closed = True

    # ------------------------------------------------------------ finalize
    def finalize(self, block):
        above = block.parent
        block.open = False
        t = block.type
        if t == "paragraph":
            content = block.string_content
            had_ref = False
            while content[:1] == "[":
                pos = self.ref_parser.parse_reference(content)
                if not pos:
                    break
                content = content[pos:]
                had_ref = True
            block.string_content = content
            if had_ref and _is_blank(content):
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
                block.literal = RE_TRAIL_BLANK.sub("\n", block.string_content)
            block.string_content = ""
        elif t == "html_block":
            block.literal = RE_TRAIL_BLANK.sub("", block.string_content)
            block.string_content = ""
        elif t == "list":
            block.tight = True
            item = block.first_child
            while item is not None:
                if self.ends_with_blank(item) and item.next is not None:
                    block.tight = False
                    break
                sub = item.first_child
                while sub is not None:
                    if self.ends_with_blank(sub) and (item.next is not None or sub.next is not None):
                        block.tight = False
                        break
                    sub = sub.next
                if not block.tight:
                    break
                item = item.next
        self.tip = above

    @staticmethod
    def ends_with_blank(block):
        while block is not None:
            if block.last_line_blank:
                return True
            if block.type in ("list", "item"):
                block = block.last_child
            else:
                break
        return False

    # ------------------------------------------------------------ continue
    def continue_block(self, container):
        """0 = matched, 1 = not matched, 2 = line fully consumed."""
        t = container.type
        if t == "document" or t == "list":
            return 0
        if t == "block_quote":
            if (not self.indented and self.next_nonspace < len(self.line)
                    and self.line[self.next_nonspace] == ">"):
                self.advance_next_nonspace()
                self.advance_offset(1, False)
                if self.offset < len(self.line) and self.line[self.offset] in " \t":
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == "item":
            ld = container.list_data
            if self.blank:
                if container.first_child is None:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= ld.marker_offset + ld.padding:
                self.advance_offset(ld.marker_offset + ld.padding, True)
            else:
                return 1
            return 0
        if t == "code_block":
            if container.is_fenced:
                line = self.line
                ns = self.next_nonspace
                if (self.indent <= 3 and ns < len(line) and line[ns] == container.fence_char):
                    m = RE_FENCE_CLOSE.match(line, ns)
                    if m and len(m.group()) >= container.fence_length:
                        self.finalize(container)
                        return 2
                i = container.fence_offset
                while i > 0 and self.offset < len(line) and line[self.offset] in " \t":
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
            return 1 if (self.blank and container.html_block_type in (6, 7)) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 1  # heading, thematic_break

    # -------------------------------------------------------- block starts
    def start_block_quote(self, container):
        if not self.indented and self.next_nonspace < len(self.line) \
                and self.line[self.next_nonspace] == ">":
            self.advance_next_nonspace()
            self.advance_offset(1, False)
            if self.offset < len(self.line) and self.line[self.offset] in " \t":
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote", self.next_nonspace)
            return 1
        return 0

    def start_atx(self, container):
        if self.indented:
            return 0
        m = RE_ATX.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.advance_next_nonspace()
        self.advance_offset(len(m.group()), False)
        self.close_unmatched()
        node = self.add_child("heading", self.next_nonspace)
        node.level = len(m.group().strip(" \t"))
        content = self.line[self.offset:]
        content = RE_ATX_ONLY.sub("", content, count=1) if RE_ATX_ONLY.match(content) else content
        content = RE_ATX_TRAIL.sub("", content, count=1)
        node.string_content = content
        self.advance_offset(len(self.line) - self.offset, False)
        return 2

    def start_fenced(self, container):
        if self.indented:
            return 0
        m = RE_FENCE_OPEN.match(self.line, self.next_nonspace)
        if not m:
            return 0
        fl = len(m.group())
        self.close_unmatched()
        node = self.add_child("code_block", self.next_nonspace)
        node.is_fenced = True
        node.fence_length = fl
        node.fence_char = m.group()[0]
        node.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(fl, False)
        return 2

    def start_html(self, container):
        if self.indented or self.next_nonspace >= len(self.line) \
                or self.line[self.next_nonspace] != "<":
            return 0
        s = self.line[self.next_nonspace:]
        for bt in range(1, 8):
            if HTML_OPEN[bt].match(s) and (
                    bt < 7 or (container.type != "paragraph" and not (
                        not self.all_closed and not self.blank
                        and self.tip.type == "paragraph"))):
                self.close_unmatched()
                node = self.add_child("html_block", self.offset)
                node.html_block_type = bt
                return 2
        return 0

    def start_setext(self, container):
        if self.indented or container.type != "paragraph":
            return 0
        m = RE_SETEXT.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched()
        content = container.string_content
        while content[:1] == "[":
            pos = self.ref_parser.parse_reference(content)
            if not pos:
                break
            content = content[pos:]
        if content:
            heading = Node("heading")
            heading.level = 1 if m.group()[0] == "=" else 2
            heading.string_content = content
            heading.start_line = container.start_line
            container.insert_after(heading)
            container.unlink()
            self.tip = heading
            self.advance_offset(len(self.line) - self.offset, False)
            return 2
        container.string_content = content
        return 0

    def start_thematic(self, container):
        if self.indented:
            return 0
        if not RE_THEMATIC.match(self.line, self.next_nonspace):
            return 0
        self.close_unmatched()
        self.add_child("thematic_break", self.next_nonspace)
        self.advance_offset(len(self.line) - self.offset, False)
        return 2

    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        line = self.line
        ns = self.next_nonspace
        data = ListData()
        data.tight = True
        data.marker_offset = self.indent
        data.bullet_char = None
        data.start = None
        data.delimiter = None
        m = RE_BULLET.match(line, ns)
        if m:
            data.type = "bullet"
            data.bullet_char = m.group()
            mlen = 1
        else:
            m = RE_ORDERED.match(line, ns)
            if m and (container.type != "paragraph" or m.group(1) == "1"):
                data.type = "ordered"
                data.start = int(m.group(1))
                data.delimiter = m.group(2)
                mlen = len(m.group())
            else:
                return None
        after = ns + mlen
        if after < len(line) and line[after] not in " \t":
            return None
        if container.type == "paragraph" and _is_blank(line[after:]):
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        spaces_start_col = self.column
        spaces_start_offset = self.offset
        while True:
            self.advance_offset(1, True)
            c = line[self.offset] if self.offset < len(line) else None
            if not (self.column - spaces_start_col < 5 and c is not None and c in " \t"):
                break
        blank_item = self.offset >= len(line)
        spaces_after = self.column - spaces_start_col
        if spaces_after >= 5 or spaces_after < 1 or blank_item:
            data.padding = mlen + 1
            self.column = spaces_start_col
            self.offset = spaces_start_offset
            if self.offset < len(line) and line[self.offset] in " \t":
                self.advance_offset(1, True)
        else:
            data.padding = mlen + spaces_after
        return data

    def start_list_item(self, container):
        if self.indented and container.type != "list":
            return 0
        data = self.parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched()
        if self.tip.type != "list" or not self.lists_match(container.list_data, data):
            lst = self.add_child("list", self.next_nonspace)
            lst.list_data = data
        item = self.add_child("item", self.next_nonspace)
        item.list_data = data
        return 1

    @staticmethod
    def lists_match(a, b):
        return (a is not None and a.type == b.type and a.delimiter == b.delimiter
                and a.bullet_char == b.bullet_char)

    def start_indented_code(self, container):
        if self.indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child("code_block", self.offset)
            return 2
        return 0

    # ------------------------------------------------------------ main loop
    def incorporate_line(self, ln):
        self.oldtip = self.tip
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partially_consumed_tab = False
        self.line_number += 1
        self.line = ln
        container = self.doc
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
                break
            return  # 2: line consumed
        self.all_closed = container is self.oldtip
        self.last_matched = container
        matched_leaf = container.type != "paragraph" and container.type in ("code_block", "html_block")
        starts = self.STARTS
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented:
                ns = self.next_nonspace
                ch = ln[ns] if ns < len(ln) else ""
                if ch not in ">#`~<=-+*_0123456789" or ch == "":
                    self.advance_next_nonspace()
                    break
            for start in starts:
                res = start(self, container)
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
                    and container.start_line == self.line_number))
            c = container
            while c is not None:
                c.last_line_blank = last_blank
                c = c.parent
            if t in ("code_block", "html_block", "paragraph"):
                self.add_line()
                if t == "html_block" and 1 <= container.html_block_type <= 5 \
                        and HTML_CLOSE[container.html_block_type].search(self.line[self.offset:]):
                    self.finalize(container)
            elif self.offset < len(ln) and not self.blank:
                container = self.add_child("paragraph", self.offset)
                self.advance_next_nonspace()
                self.add_line()

    STARTS = [
        start_block_quote, start_atx, start_fenced, start_html, start_setext,
        start_thematic, start_list_item, start_indented_code,
    ]

    def parse(self, text):
        text = text.replace("\0", "\ufffd")
        lines = re.split(r"\r\n|\n|\r", text)
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
        self.parse_inlines(self.doc)
        return self.doc

    def parse_inlines(self, doc):
        ip = InlineParser(self.refmap)
        stack = [doc]
        while stack:
            node = stack.pop()
            if node.type in ("paragraph", "heading"):
                ip.parse(node)
            else:
                c = node.first_child
                while c is not None:
                    stack.append(c)
                    c = c.next
