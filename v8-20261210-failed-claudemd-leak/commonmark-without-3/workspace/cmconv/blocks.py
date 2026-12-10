"""Block structure parsing for cmconv (CommonMark 0.31.2)."""
import re

from .inlines import parse_reference, unescape_string, _TAGNAME, _ATTR, STRIP

RE_MAYBE_SPECIAL = "#`~*+_=<>0123456789-"
RE_ATX = re.compile(r"#{1,6}(?:[ \t]+|$)")
RE_FENCE = re.compile(r"`{3,}(?!.*`)|~{3,}")
RE_CLOSE_FENCE = re.compile(r"(?:`{3,}|~{3,})(?=[ \t]*$)")
RE_SETEXT = re.compile(r"(?:=+|-+)[ \t]*$")
RE_HR = re.compile(r"(?:\*[ \t]*){3,}$|_[ \t]*(?:_[ \t]*){2,}$|-[ \t]*(?:-[ \t]*){2,}$")
RE_BULLET = re.compile(r"[*+-]")
RE_ORDERED = re.compile(r"(\d{1,9})([.)])")

_BLOCK_NAMES = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|"
    "details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|"
    "h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|"
    "noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|"
    "thead|title|tr|track|ul")
_I = re.I
HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:\s|>|$)", _I),
    re.compile(r"<!--"),
    re.compile(r"<[?]"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _BLOCK_NAMES + r")(?:\s|/?>|$)", _I),
    re.compile(r"(?!</?(?:script|style|pre|textarea)[\s/>])(?:<" + _TAGNAME + _ATTR
               + r"*\s*/?>|</" + _TAGNAME + r"\s*>)\s*$", _I | re.A),
]
HTML_CLOSE = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", _I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]


class Block:
    def __init__(self, t, line_no):
        self.t = t
        self.parent = None
        self.children = []
        self.open = True
        self.lines = []
        self.content = ""
        self.last_line_blank = False
        self.last_line_checked = False
        self.start_line = line_no
        self.literal = ""
        self.info = ""
        self.level = 0
        self.tight = True
        self.ld = None  # list data


def _ends_with_blank(b):
    while b is not None:
        if b.last_line_blank:
            return True
        if not b.last_line_checked and b.t in ("list", "item"):
            b.last_line_checked = True
            b = b.children[-1] if b.children else None
        else:
            b.last_line_checked = True
            break
    return False


def _can_contain(parent, t):
    pt = parent.t
    if pt in ("document", "block_quote", "item"):
        return t != "item"
    if pt == "list":
        return t == "item"
    return False


class Parser:
    def __init__(self):
        self.doc = Block("document", 1)
        self.tip = self.doc
        self.oldtip = self.doc
        self.line = ""
        self.line_number = 0
        self.offset = self.column = 0
        self.next_nonspace = self.next_nonspace_column = 0
        self.indent = 0
        self.indented = False
        self.blank = False
        self.partial_tab = False
        self.all_closed = True
        self.last_matched = self.doc
        self.refmap = {}

    # ---- helpers
    def peek(self, i):
        return self.line[i] if i < len(self.line) else ""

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
                    adv = count if to_tab > count else to_tab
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
            chars = 4 - (self.column % 4)
            self.tip.lines.append(" " * chars + self.line[self.offset:])
        else:
            self.tip.lines.append(self.line[self.offset:])

    def add_child(self, t, offset=0):
        while not _can_contain(self.tip, t):
            self.finalize(self.tip)
        b = Block(t, self.line_number)
        b.parent = self.tip
        self.tip.children.append(b)
        self.tip = b
        return b

    def close_unmatched(self):
        if not self.all_closed:
            while self.oldtip is not self.last_matched:
                parent = self.oldtip.parent
                self.finalize(self.oldtip)
                self.oldtip = parent
            self.all_closed = True

    def strip_refs(self, content):
        while content[:1] == "[":
            n = parse_reference(content, self.refmap)
            if not n:
                break
            content = content[n:]
        return content

    def finalize(self, b):
        parent = b.parent
        b.open = False
        t = b.t
        if t == "paragraph":
            content = self.strip_refs("\n".join(b.lines))
            if content.strip(STRIP) == "":
                parent.children.remove(b)
            b.content = content
        elif t == "heading":
            b.content = "\n".join(b.lines)
        elif t == "code_block":
            if b.fenced:
                b.info = unescape_string(b.lines[0].strip(STRIP)) if b.lines else ""
                rest = b.lines[1:]
                b.literal = "\n".join(rest) + "\n" if rest else ""
            else:
                lines = b.lines
                while lines and lines[-1].strip(" \t") == "":
                    lines.pop()
                b.literal = "\n".join(lines) + "\n"
        elif t == "html_block":
            lines = b.lines
            while lines and lines[-1].strip(" ") == "":
                lines.pop()
            b.literal = "\n".join(lines)
        elif t == "list":
            b.tight = True
            items = b.children
            for i, item in enumerate(items):
                has_next = i + 1 < len(items)
                if _ends_with_blank(item) and has_next:
                    b.tight = False
                    break
                subs = item.children
                for j, sub in enumerate(subs):
                    if _ends_with_blank(sub) and (has_next or j + 1 < len(subs)):
                        b.tight = False
                        break
                if not b.tight:
                    break
        self.tip = parent

    # ---- continuation
    def cont(self, b):
        t = b.t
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
                if not b.children:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= b.ld["marker_offset"] + b.ld["padding"]:
                self.advance_offset(b.ld["marker_offset"] + b.ld["padding"], True)
            else:
                return 1
            return 0
        if t in ("heading", "thematic_break"):
            return 1
        if t == "code_block":
            if b.fenced:
                if (self.indent <= 3 and self.peek(self.next_nonspace) == b.fence_char):
                    m = RE_CLOSE_FENCE.match(self.line, self.next_nonspace)
                    if m and len(m.group(0)) >= b.fence_len:
                        self.finalize(b)
                        return 2
                i = b.fence_offset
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
            return 1 if (self.blank and b.html_type in (6, 7)) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 0

    # ---- starts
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
        self.advance_offset(len(m.group(0)))
        self.close_unmatched()
        h = self.add_child("heading")
        h.level = len(m.group(0).strip(" \t"))
        rest = self.line[self.offset:]
        rest = re.sub(r"^[ \t]*#+[ \t]*$", "", rest)
        rest = re.sub(r"[ \t]+#+[ \t]*$", "", rest)
        h.lines = [rest]
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_fence(self, container):
        if self.indented:
            return 0
        m = RE_FENCE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        n = len(m.group(0))
        self.close_unmatched()
        b = self.add_child("code_block")
        b.fenced = True
        b.fence_char = m.group(0)[0]
        b.fence_len = n
        b.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(n)
        return 2

    def start_html(self, container):
        if self.indented or self.peek(self.next_nonspace) != "<":
            return 0
        s = self.line[self.next_nonspace:]
        for t in range(1, 8):
            if HTML_OPEN[t].match(s) and (
                    t < 7 or (container.t != "paragraph"
                              and not (not self.all_closed and not self.blank
                                       and self.tip.t == "paragraph"))):
                self.close_unmatched()
                b = self.add_child("html_block")
                b.html_type = t
                return 2
        return 0

    def start_setext(self, container):
        if self.indented or container.t != "paragraph":
            return 0
        m = RE_SETEXT.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched()
        content = self.strip_refs("\n".join(container.lines))
        if content.strip(STRIP) == "":
            return 0
        h = Block("heading", container.start_line)
        h.level = 1 if m.group(0)[0] == "=" else 2
        h.lines = [content]
        h.parent = container.parent
        idx = h.parent.children.index(container)
        h.parent.children[idx] = h
        container.open = False
        self.tip = h
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_hr(self, container):
        if self.indented or not RE_HR.match(self.line, self.next_nonspace):
            return 0
        self.close_unmatched()
        self.add_child("thematic_break")
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        rest = self.line[self.next_nonspace:]
        m = RE_BULLET.match(rest)
        if m:
            data = {"type": "bullet", "char": m.group(0)}
        else:
            m = RE_ORDERED.match(rest)
            if m and (container.t != "paragraph" or m.group(1) == "1"):
                data = {"type": "ordered", "start": int(m.group(1)), "delim": m.group(2)}
            else:
                return None
        mlen = len(m.group(0))
        nextc = self.peek(self.next_nonspace + mlen)
        if nextc not in ("", " ", "\t"):
            return None
        if container.t == "paragraph" and rest[mlen:].strip(" \t\r\n\f\v") == "":
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        sp_col = self.column
        sp_off = self.offset
        while True:
            self.advance_offset(1, True)
            nextc = self.peek(self.offset)
            if not (self.column - sp_col < 5 and nextc in (" ", "\t")):
                break
        blank_item = self.peek(self.offset) == ""
        after = self.column - sp_col
        if after >= 5 or after < 1 or blank_item:
            data["padding"] = mlen + 1
            self.column = sp_col
            self.offset = sp_off
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
        else:
            data["padding"] = mlen + after
        data["marker_offset"] = self.indent
        return data

    def start_item(self, container):
        if self.indented and container.t != "list":
            return 0
        data = self.parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched()
        tip = self.tip
        if tip.t != "list" or not (
                tip.ld["type"] == data["type"]
                and tip.ld.get("delim") == data.get("delim")
                and tip.ld.get("char") == data.get("char")):
            lst = self.add_child("list")
            lst.ld = data
        item = self.add_child("item")
        item.ld = data
        return 1

    def start_indented_code(self, container):
        if self.indented and self.tip.t != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            b = self.add_child("code_block")
            b.fenced = False
            return 2
        return 0

    def starts(self):
        return (self.start_block_quote, self.start_atx, self.start_fence, self.start_html,
                self.start_setext, self.start_hr, self.start_item, self.start_indented_code)

    # ---- line
    def incorporate_line(self, ln):
        all_matched = True
        container = self.doc
        self.oldtip = self.tip
        self.offset = self.column = 0
        self.blank = False
        self.partial_tab = False
        self.line_number += 1
        self.line = ln

        while container.children and container.children[-1].open:
            container = container.children[-1]
            self.find_next_nonspace()
            r = self.cont(container)
            if r == 1:
                container = container.parent
                all_matched = False
                break
            if r == 2:
                return
        self.all_closed = container is self.oldtip
        self.last_matched = container

        matched_leaf = container.t in ("code_block", "html_block")
        starts = self.starts()
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and self.peek(self.next_nonspace) not in RE_MAYBE_SPECIAL:
                self.advance_next_nonspace()
                break
            if not self.indented and self.next_nonspace >= len(self.line):
                self.advance_next_nonspace()
                break
            for st in starts:
                r = st(container)
                if r == 1:
                    container = self.tip
                    break
                if r == 2:
                    container = self.tip
                    matched_leaf = True
                    break
            else:
                self.advance_next_nonspace()
                break

        if not self.all_closed and not self.blank and self.tip.t == "paragraph":
            self.add_line()
        else:
            self.close_unmatched()
            if self.blank and container.children:
                container.children[-1].last_line_blank = True
            t = container.t
            llb = self.blank and not (
                t == "block_quote"
                or (t == "code_block" and container.fenced)
                or (t == "item" and not container.children
                    and container.start_line == self.line_number))
            c = container
            while c is not None:
                c.last_line_blank = llb
                c = c.parent
            if t in ("paragraph", "code_block", "html_block"):
                self.add_line()
                if (t == "html_block" and 1 <= container.html_type <= 5
                        and HTML_CLOSE[container.html_type].search(self.line[self.offset:])):
                    self.finalize(container)
            elif self.offset < len(self.line) and not self.blank:
                container = self.add_child("paragraph")
                self.advance_next_nonspace()
                self.add_line()

    def parse(self, text):
        text = text.replace("\x00", "\ufffd")
        lines = re.split(r"\r\n|\n|\r", text)
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None and self.tip is not self.doc:
            self.finalize(self.tip)
        self.doc.open = False
        return self.doc
