"""Block structure parser (container/leaf algorithm of the CommonMark spec)."""
import re
from .node import Node
from .refs import parse_reference
from .utils import unescape_string

TAGS6 = ("address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|"
         "dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|"
         "head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|"
         "p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul")
_ATTR = r"""(?:\s+[a-zA-Z_:][a-zA-Z0-9:._-]*(?:\s*=\s*(?:[^"'=<>`\x00-\x20]+|'[^']*'|"[^"]*"))?)"""
OPEN_TAG = r"<[A-Za-z][A-Za-z0-9-]*" + _ATTR + r"*\s*/?>"
CLOSE_TAG = r"</[A-Za-z][A-Za-z0-9-]*\s*>"

HTML_START = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:\s|>|$)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<\?"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + TAGS6 + r")(?:\s|/?>|$)", re.I),
    re.compile(r"(?:" + OPEN_TAG + "|" + CLOSE_TAG + r")\s*$"),
]
HTML_END = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]

RE_MAYBE_SPECIAL = re.compile(r"[#`~*+_=<>0-9-]")
RE_ATX = re.compile(r"#{1,6}(?:[ \t]+|$)")
RE_FENCE = re.compile(r"`{3,}(?!.*`)|~{3,}")
RE_CLOSE_FENCE = re.compile(r"(?:`{3,}|~{3,})[ \t]*$")
RE_SETEXT = re.compile(r"(?:=+|-+)[ \t]*$")
RE_THEMATIC = re.compile(r"(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$")
RE_BULLET = re.compile(r"[*+-]")
RE_ORDERED = re.compile(r"(\d{1,9})([.)])")
RE_NONSPACE = re.compile(r"[^ \t\n]")
RE_ATX_TRAIL1 = re.compile(r"^[ \t]*#+[ \t]*$")
RE_ATX_TRAIL2 = re.compile(r"[ \t]+#+[ \t]*$")


def _lists_match(a, b):
    return a["type"] == b["type"] and a["delimiter"] == b["delimiter"] and a["bullet"] == b["bullet"]


def _can_contain(parent, child):
    if parent in ("document", "block_quote", "item"):
        return child != "item"
    if parent == "list":
        return child == "item"
    return False


def _ends_with_blank(block):
    while block:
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
        self.refmap = {}

    # ---- helpers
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
        self.partially_consumed_tab = False

    def advance_offset(self, count, columns=False):
        line = self.line
        n = len(line)
        while count > 0 and self.offset < n:
            c = line[self.offset]
            if c == "\t":
                to_tab = 4 - (self.column % 4)
                if columns:
                    self.partially_consumed_tab = to_tab > count
                    adv = count if to_tab > count else to_tab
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
        if self.partially_consumed_tab:
            self.offset += 1
            to_tab = 4 - (self.column % 4)
            self.tip.string_content += " " * to_tab
        self.tip.string_content += self.line[self.offset:] + "\n"

    def add_child(self, type_, offset=0):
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

    # ---- finalization
    def finalize(self, block):
        above = block.parent
        block.open = False
        t = block.type
        if t == "paragraph":
            content = block.string_content
            while content[:1] == "[":
                n = parse_reference(content, self.refmap)
                if not n:
                    break
                content = content[n:]
            block.string_content = content
            if not content.strip(" \t\n"):
                block.unlink()
        elif t == "code_block":
            if block.is_fenced:
                first, _, rest = block.string_content.partition("\n")
                block.info = unescape_string(first.strip())
                block.literal = rest
            else:
                lines = block.string_content.split("\n")
                while lines and not lines[-1].strip(" \t"):
                    lines.pop()
                block.literal = "\n".join(lines) + "\n" if lines else ""
            block.string_content = ""
        elif t == "html_block":
            block.literal = block.string_content.rstrip("\n")
            block.string_content = ""
        elif t == "list":
            block.tight = True
            item = block.first_child
            while item:
                if _ends_with_blank(item) and item.next:
                    block.tight = False
                    break
                sub = item.first_child
                while sub:
                    if _ends_with_blank(sub) and (item.next or sub.next):
                        block.tight = False
                        break
                    sub = sub.next
                if not block.tight:
                    break
                item = item.next
        self.tip = above

    # ---- continuation: 0 matched, 1 not matched, 2 line fully consumed
    def continue_block(self, c):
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
            if self.blank:
                if c.first_child is None:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= c.list_data["marker_offset"] + c.list_data["padding"]:
                self.advance_offset(c.list_data["marker_offset"] + c.list_data["padding"], True)
            else:
                return 1
            return 0
        if t in ("heading", "thematic_break"):
            return 1
        if t == "code_block":
            if c.is_fenced:
                if (self.indent <= 3 and self.peek(self.next_nonspace) == c.fence_char):
                    m = RE_CLOSE_FENCE.match(self.line, self.next_nonspace)
                    if m and len(m.group().rstrip(" \t")) >= c.fence_length:
                        self.last_line_length = len(self.line)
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

    # ---- block starts: 0 no, 1 container, 2 leaf
    def start_block_quote(self, container):
        if not self.indented and self.peek(self.next_nonspace) == ">":
            self.advance_next_nonspace()
            self.advance_offset(1)
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote")
            return 1
        return 0

    def start_atx(self, container):
        if self.indented:
            return 0
        m = RE_ATX.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.advance_next_nonspace()
        self.advance_offset(len(m.group()))
        self.close_unmatched()
        h = self.add_child("heading")
        h.level = len(m.group().strip())
        content = self.line[self.offset:]
        content = RE_ATX_TRAIL1.sub("", content)
        content = RE_ATX_TRAIL2.sub("", content)
        h.string_content = content
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_fenced(self, container):
        if self.indented:
            return 0
        m = RE_FENCE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        fl = len(m.group())
        self.close_unmatched()
        b = self.add_child("code_block")
        b.is_fenced = True
        b.fence_length = fl
        b.fence_char = m.group()[0]
        b.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(fl)
        return 2

    def start_html(self, container):
        if self.indented or self.peek(self.next_nonspace) != "<":
            return 0
        s = self.line[self.next_nonspace:]
        for bt in range(1, 8):
            if HTML_START[bt].match(s):
                if bt == 7 and (container.type == "paragraph" or
                                (not self.all_closed and not self.blank and self.tip.type == "paragraph")):
                    continue
                self.close_unmatched()
                b = self.add_child("html_block")
                b.html_block_type = bt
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
            n = parse_reference(content, self.refmap)
            if not n:
                break
            content = content[n:]
        if content.strip(" \t\n"):
            h = Node("heading")
            h.level = 1 if m.group()[0] == "=" else 2
            h.string_content = content
            container.insert_after(h)
            container.unlink()
            self.tip = h
            self.advance_offset(len(self.line) - self.offset)
            return 2
        container.string_content = content
        return 0

    def start_thematic(self, container):
        if self.indented or not RE_THEMATIC.match(self.line, self.next_nonspace):
            return 0
        self.close_unmatched()
        self.add_child("thematic_break")
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        rest = self.line[self.next_nonspace:]
        data = {"tight": True, "bullet": None, "start": None, "delimiter": None,
                "padding": 0, "marker_offset": self.indent}
        m = RE_BULLET.match(rest)
        if m:
            data["type"] = "bullet"
            data["bullet"] = m.group()
        else:
            m = RE_ORDERED.match(rest)
            if not m or (container.type == "paragraph" and m.group(1) != "1"):
                return None
            data["type"] = "ordered"
            data["start"] = int(m.group(1))
            data["delimiter"] = m.group(2)
        mlen = len(m.group())
        nc = rest[mlen:mlen + 1]
        if nc not in ("", " ", "\t"):
            return None
        if container.type == "paragraph" and not RE_NONSPACE.search(rest[mlen:]):
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        sc = self.column
        so = self.offset
        while True:
            self.advance_offset(1, True)
            nextc = self.peek(self.offset)
            if not (self.column - sc < 5 and nextc in (" ", "\t")):
                break
        blank_item = self.peek(self.offset) is None
        spaces = self.column - sc
        if spaces >= 5 or spaces < 1 or blank_item:
            data["padding"] = mlen + 1
            self.column = sc
            self.offset = so
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
        else:
            data["padding"] = mlen + spaces
        return data

    def start_list_item(self, container):
        if self.indented and container.type != "list":
            return 0
        data = self.parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched()
        if self.tip.type != "list" or not _lists_match(container.list_data or {"type": 0, "delimiter": 0, "bullet": 0}, data):
            lst = self.add_child("list")
            lst.list_data = data
        item = self.add_child("item")
        item.list_data = data
        return 1

    def start_indented_code(self, container):
        if self.indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child("code_block")
            return 2
        return 0

    # ---- main line processing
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

        last = container.last_child
        while last is not None and last.open:
            container = last
            self.find_next_nonspace()
            r = self.continue_block(container)
            if r == 0:
                pass
            elif r == 1:
                container = container.parent
                all_matched = False
                break
            else:
                return
            last = container.last_child

        self.all_closed = container is self.oldtip
        self.last_matched = container

        matched_leaf = container.type == "code_block" or container.type == "html_block"
        starts = (self.start_block_quote, self.start_atx, self.start_fenced, self.start_html,
                  self.start_setext, self.start_thematic, self.start_list_item,
                  self.start_indented_code)
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not RE_MAYBE_SPECIAL.match(self.line, self.next_nonspace):
                self.advance_next_nonspace()
                break
            found = False
            for st in starts:
                r = st(container)
                if r == 1:
                    container = self.tip
                    found = True
                    break
                if r == 2:
                    container = self.tip
                    matched_leaf = True
                    found = True
                    break
            if not found:
                self.advance_next_nonspace()
                break

        if not self.all_closed and not self.blank and self.tip.type == "paragraph":
            self.add_line()
        else:
            self.close_unmatched()
            if self.blank and container.last_child:
                container.last_child.last_line_blank = True
            t = container.type
            llb = self.blank and not (
                t == "block_quote" or (t == "code_block" and container.is_fenced) or
                (t == "item" and container.first_child is None and container.start_line == self.line_number))
            c = container
            while c:
                c.last_line_blank = llb
                c = c.parent
            if t in ("code_block", "html_block", "paragraph"):
                self.add_line()
                if t == "html_block" and 1 <= container.html_block_type <= 5 and \
                        HTML_END[container.html_block_type].search(self.line[self.offset:]):
                    self.finalize(container)
            elif self.offset < len(self.line) and not self.blank:
                container = self.add_child("paragraph", self.offset)
                self.advance_next_nonspace()
                self.add_line()

    def parse(self, text):
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "\ufffd")
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip:
            self.finalize(self.tip)
        return self.doc
