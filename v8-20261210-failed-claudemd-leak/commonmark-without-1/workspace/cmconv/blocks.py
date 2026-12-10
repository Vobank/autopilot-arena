"""Block structure parsing for cmconv (container/leaf algorithm)."""

import re

from .inlines import (Node, InlineParser, unescape_string, OPEN_TAG, CLOSE_TAG)

_ATX_RE = re.compile(r"#{1,6}(?:[ \t]+|$)")
_FENCE_RE = re.compile(r"`{3,}(?!.*`)|~{3,}")
_CLOSE_FENCE_RE = re.compile(r"(`{3,}|~{3,})[ \t]*$")
_SETEXT_RE = re.compile(r"(=+|-+)[ \t]*$")
_HR_RE = re.compile(r"(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$")
_BULLET_RE = re.compile(r"[*+-]")
_ORDERED_RE = re.compile(r"(\d{1,9})([.)])")

_BLOCK_TAGS = ("address|article|aside|base|basefont|blockquote|body|caption|"
               "center|col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|"
               "figcaption|figure|footer|form|frame|frameset|h1|h2|h3|h4|h5|"
               "h6|head|header|hr|html|iframe|legend|li|link|main|menu|"
               "menuitem|nav|noframes|ol|optgroup|option|p|param|search|"
               "section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
               "track|ul")
_I = re.I
_HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:[ \t\n\f\r>]|$)", _I),
    re.compile(r"<!--"),
    re.compile(r"<\?"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _BLOCK_TAGS + r")(?:[ \t\n\f\r]|/?>|$)", _I),
    re.compile(r"(?:" + OPEN_TAG + "|" + CLOSE_TAG + r")[ \t]*$", _I),
]
_HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", _I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]


def _is_blank(s):
    return s.strip(" \t\n") == ""


class Block(Node):
    def __init__(self, type):
        super().__init__(type)
        self.open = True
        self.last_line_blank = False
        self.last_line_checked = False
        self.content = ""
        self.list_data = None
        self.fenced = False
        self.fence_char = None
        self.fence_length = 0
        self.fence_offset = 0
        self.html_type = 0
        self.level = 0
        self.info = ""
        self.has_content_line = False


def _can_contain(parent, child):
    if parent in ("document", "block_quote", "item"):
        return child != "item"
    if parent == "list":
        return child == "item"
    return False


class BlockParser:
    def __init__(self):
        self.doc = Block("document")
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

    # -- low-level helpers -------------------------------------------------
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
        if self.partially_consumed_tab:
            self.offset += 1
            to_tab = 4 - (self.column % 4)
            self.tip.content += " " * to_tab
        self.tip.content += self.line[self.offset:] + "\n"

    def add_child(self, type):
        while not _can_contain(self.tip.type, type):
            self.finalize(self.tip)
        node = Block(type)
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
            content = block.content
            ip = InlineParser(self.refmap)
            had = False
            while content[:1] == "[":
                n = ip.parse_reference(content)
                if n == 0:
                    break
                content = content[n:]
                had = True
            block.content = content
            if had and _is_blank(content):
                block.unlink()
        elif t == "code_block":
            if block.fenced:
                nl = block.content.find("\n")
                first = block.content[:nl] if nl >= 0 else block.content
                block.info = unescape_string(first.strip(" \t"))
                block.literal = block.content[nl + 1:] if nl >= 0 else ""
            else:
                block.literal = re.sub(r"(\n *)+$", "\n", block.content)
        elif t == "html_block":
            block.literal = re.sub(r"(\n *)+$", "", block.content)
        elif t == "list":
            tight = True
            item = block.first_child
            while item is not None:
                if self.ends_with_blank(item) and item.next is not None:
                    tight = False
                    break
                sub = item.first_child
                while sub is not None:
                    if self.ends_with_blank(sub) and (item.next is not None or sub.next is not None):
                        tight = False
                        break
                    sub = sub.next
                if not tight:
                    break
                item = item.next
            block.list_data["tight"] = tight
        self.tip = above

    def ends_with_blank(self, block):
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

    # -- block starts ------------------------------------------------------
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
        m = _ATX_RE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.advance_next_nonspace()
        self.advance_offset(len(m.group()))
        self.close_unmatched()
        node = self.add_child("heading")
        node.level = len(m.group().strip())
        content = self.line[self.offset:]
        content = re.sub(r"^[ \t]*#+[ \t]*$", "", content)
        content = re.sub(r"[ \t]+#+[ \t]*$", "", content)
        node.content = content
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_fence(self, container):
        if self.indented:
            return 0
        m = _FENCE_RE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched()
        node = self.add_child("code_block")
        node.fenced = True
        node.fence_length = len(m.group())
        node.fence_char = m.group()[0]
        node.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(node.fence_length)
        return 2

    def start_html(self, container):
        if self.indented or self.peek(self.next_nonspace) != "<":
            return 0
        s = self.line[self.next_nonspace:]
        for t in range(1, 8):
            if _HTML_OPEN[t].match(s):
                if t < 7 or (container.type != "paragraph" and not (
                        not self.all_closed and not self.blank
                        and self.tip.type == "paragraph")):
                    self.close_unmatched()
                    node = self.add_child("html_block")
                    node.html_type = t
                    return 2
        return 0

    def start_setext(self, container):
        if self.indented or container.type != "paragraph":
            return 0
        m = _SETEXT_RE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched()
        content = container.content
        ip = InlineParser(self.refmap)
        while content[:1] == "[":
            n = ip.parse_reference(content)
            if n == 0:
                break
            content = content[n:]
        if _is_blank(content):
            container.content = content
            return 0
        heading = Block("heading")
        heading.level = 1 if m.group(1)[0] == "=" else 2
        heading.content = content
        container.insert_after(heading)
        container.unlink()
        self.tip = heading
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_hr(self, container):
        if self.indented or not _HR_RE.match(self.line, self.next_nonspace):
            return 0
        self.close_unmatched()
        self.add_child("thematic_break")
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        rest = self.line[self.next_nonspace:]
        data = {"tight": True, "bullet_char": None, "start": None,
                "delimiter": None, "padding": 0,
                "marker_offset": self.indent}
        m = _BULLET_RE.match(rest)
        if m:
            data["type"] = "bullet"
            data["bullet_char"] = m.group()
        else:
            m = _ORDERED_RE.match(rest)
            if not m or (container.type == "paragraph" and m.group(1) != "1"):
                return None
            data["type"] = "ordered"
            data["start"] = int(m.group(1))
            data["delimiter"] = m.group(2)
        mlen = len(m.group())
        nextc = self.peek(self.next_nonspace + mlen)
        if nextc is not None and nextc not in (" ", "\t"):
            return None
        if container.type == "paragraph" and _is_blank(rest[mlen:]):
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
        data = self.parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched()
        if (container.type != "list"
                or not self.lists_match(container.list_data, data)):
            lst = self.add_child("list")
            lst.list_data = data
        item = self.add_child("item")
        item.list_data = data
        return 1

    @staticmethod
    def lists_match(a, b):
        return (a["type"] == b["type"] and a["delimiter"] == b["delimiter"]
                and a["bullet_char"] == b["bullet_char"])

    def start_indented_code(self, container):
        if self.indented and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child("code_block")
            return 2
        return 0

    # -- continuation ------------------------------------------------------
    def continue_block(self, c):
        t = c.type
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
            if c.fenced:
                m = None
                if self.indent <= 3 and self.peek(self.next_nonspace) == c.fence_char:
                    m = _CLOSE_FENCE_RE.match(self.line, self.next_nonspace)
                if m and len(m.group(1)) >= c.fence_length and m.group(1)[0] == c.fence_char:
                    self.finalize(c)
                    return 2
                i = c.fence_offset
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
            return 1 if (self.blank and c.html_type in (6, 7)) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 0  # document, list

    # -- line handling -----------------------------------------------------
    def incorporate_line(self, ln):
        self.all_closed = True
        container = self.doc
        self.oldtip = self.tip
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partially_consumed_tab = False
        self.line_number += 1
        self.line = ln.replace("\x00", "�")

        lc = container.last_child
        while lc is not None and lc.open:
            container = lc
            self.find_next_nonspace()
            r = self.continue_block(container)
            if r == 0:
                pass
            elif r == 1:
                container = container.parent
                break
            else:
                return
            lc = container.last_child

        self.all_closed = container is self.oldtip
        self.last_matched = container

        matched_leaf = (container.type != "paragraph"
                        and container.type in ("code_block", "html_block"))
        starts = (self.start_block_quote, self.start_atx, self.start_fence,
                  self.start_html, self.start_setext, self.start_hr,
                  self.start_list_item, self.start_indented_code)
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not re.match(r"[#`~*+_=<>0-9-]", self.line[self.next_nonspace:self.next_nonspace + 1] or " "):
                self.advance_next_nonspace()
                break
            hit = False
            for st in starts:
                r = st(container)
                if r == 1:
                    container = self.tip
                    hit = True
                    break
                if r == 2:
                    container = self.tip
                    matched_leaf = True
                    hit = True
                    break
            if not hit:
                self.advance_next_nonspace()
                break

        if (not self.all_closed and not self.blank
                and self.tip.type == "paragraph"):
            self.add_line()
        else:
            self.close_unmatched()
            if self.blank and container.last_child is not None:
                container.last_child.last_line_blank = True
            t = container.type
            llb = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.fenced)
                or (t == "item" and container.first_child is None
                    and container.start_line == self.line_number))
            cont = container
            while cont is not None:
                cont.last_line_blank = llb
                cont = cont.parent
            if t in ("code_block", "html_block", "paragraph"):
                self.add_line()
                if (t == "html_block" and 1 <= container.html_type <= 5
                        and _HTML_CLOSE[container.html_type].search(self.line[self.offset:])):
                    self.finalize(container)
            elif self.offset < len(self.line) and not self.blank:
                container = self.add_child("paragraph")
                self.advance_next_nonspace()
                self.add_line()

    def parse(self, text):
        lines = re.split(r"\r\n|\r|\n", text)
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
        self.tip = None
        return self.doc


def parse_inlines(doc, refmap):
    ip = InlineParser(refmap)
    stack = [doc]
    while stack:
        node = stack.pop()
        if node.type in ("paragraph", "heading"):
            ip.parse(node, node.content)
        else:
            c = node.first_child
            while c is not None:
                stack.append(c)
                c = c.next
