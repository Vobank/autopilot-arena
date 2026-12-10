"""Block parser and HTML renderer."""

import re

from .inlines import (Node, InlineParser, parse_reference, unescape_string,
                      escape_html, OPENTAG, CLOSETAG)

_BLOCK6 = ("address|article|aside|base|basefont|blockquote|body|caption|center|col|"
           "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|"
           "form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|"
           "menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|"
           "table|tbody|td|tfoot|th|thead|title|tr|track|ul")

HTML_START = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:\s|>|$)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<\?"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _BLOCK6 + r")(?:\s|/?>|$)", re.I),
    re.compile(r"(?:" + OPENTAG + "|" + CLOSETAG + r")\s*$", re.I),
]
HTML_END = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]

RE_ATX = re.compile(r"#{1,6}(?:[ \t]+|$)")
RE_FENCE = re.compile(r"`{3,}(?!.*`)|~{3,}")
RE_CLOSE_FENCE = re.compile(r"(?:`{3,}|~{3,})[ \t]*$")
RE_SETEXT = re.compile(r"(?:=+|-+)[ \t]*$")
RE_THEMATIC = re.compile(r"(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$")
RE_BULLET = re.compile(r"[*+-]")
RE_ORDERED = re.compile(r"(\d{1,9})([.)])")


class Block(Node):
    def __init__(self, type, start_line=0):
        Node.__init__(self, type)
        self.open = True
        self.content = ""
        self.last_line_blank = False
        self.last_line_checked = False
        self.start_line = start_line
        self.list_data = None
        self.is_fenced = False
        self.fence_char = None
        self.fence_length = 0
        self.fence_offset = 0
        self.info = ""
        self.level = 0
        self.html_type = 0
        self.tight = True


def _can_contain(parent, child):
    if parent in ("document", "block_quote", "item"):
        return child != "item"
    if parent == "list":
        return child == "item"
    return False


def _ends_with_blank(block):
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


class Parser:
    def __init__(self):
        self.doc = Block("document", 1)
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

    # --- line helpers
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

    def peek(self, i):
        return self.line[i] if 0 <= i < len(self.line) else None

    # --- tree helpers
    def add_line(self):
        if self.partially_consumed_tab:
            self.offset += 1
            to_tab = 4 - (self.column % 4)
            self.tip.content += " " * to_tab
        self.tip.content += self.line[self.offset:] + "\n"

    def add_child(self, type, offset=0):
        while not _can_contain(self.tip.type, type):
            self.finalize(self.tip)
        b = Block(type, self.line_number)
        self.tip.append_child(b)
        self.tip = b
        return b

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
            c = block.content
            while c.startswith("["):
                p = parse_reference(c, self.refmap)
                if not p:
                    break
                c = c[p:]
            block.content = c
            if not c.strip(" \t\n"):
                block.unlink()
        elif t == "code_block":
            if block.is_fenced:
                nl = block.content.find("\n")
                first = block.content[:nl]
                block.info = unescape_string(first.strip())
                block.literal = block.content[nl + 1:]
            else:
                block.literal = re.sub(r"(\n *)+$", "\n", block.content)
        elif t == "html_block":
            block.literal = re.sub(r"(\n *)+$", "", block.content)
        elif t == "list":
            block.tight = True
            item = block.first_child
            while item is not None:
                if _ends_with_blank(item) and item.next is not None:
                    block.tight = False
                    break
                sub = item.first_child
                stop = False
                while sub is not None:
                    if _ends_with_blank(sub) and (item.next is not None or sub.next is not None):
                        block.tight = False
                        stop = True
                        break
                    sub = sub.next
                if stop:
                    break
                item = item.next
        self.tip = above

    # --- continuation
    def cont(self, b):
        t = b.type
        if t == "block_quote":
            if not self.indented and self.peek(self.next_nonspace) == ">":
                self.advance_next_nonspace()
                self.advance_offset(1)
                if self.peek(self.offset) in (" ", "\t"):
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == "item":
            d = b.list_data
            if self.blank:
                if b.first_child is None:
                    return 1
                self.advance_next_nonspace()
                return 0
            if self.indent >= d["marker_offset"] + d["padding"]:
                self.advance_offset(d["marker_offset"] + d["padding"], True)
                return 0
            return 1
        if t in ("heading", "thematic_break"):
            return 1
        if t == "code_block":
            if b.is_fenced:
                if (self.indent <= 3 and self.peek(self.next_nonspace) == b.fence_char):
                    m = RE_CLOSE_FENCE.match(self.line, self.next_nonspace)
                    if m and len(m.group(0).rstrip(" \t")) >= b.fence_length:
                        self.finalize(b)
                        return 2
                i = b.fence_offset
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
            return 1 if (self.blank and b.html_type in (6, 7)) else 0
        if t == "paragraph":
            return 1 if self.blank else 0
        return 0

    # --- block starts
    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        rest = self.line[self.next_nonspace:]
        data = {"type": None, "tight": True, "bullet_char": None, "start": None,
                "delimiter": None, "padding": 0, "marker_offset": self.indent}
        m = RE_BULLET.match(rest)
        if m:
            data["type"] = "bullet"
            data["bullet_char"] = m.group(0)
        else:
            m = RE_ORDERED.match(rest)
            if m and (container.type != "paragraph" or m.group(1) == "1"):
                data["type"] = "ordered"
                data["start"] = int(m.group(1))
                data["delimiter"] = m.group(2)
            else:
                return None
        mlen = len(m.group(0))
        nextc = self.peek(self.next_nonspace + mlen)
        if nextc is not None and nextc not in (" ", "\t"):
            return None
        if container.type == "paragraph" and not self.line[self.next_nonspace + mlen:].strip(" \t"):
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

    def try_starts(self, container):
        """Return 0 (no), 1 (container, non-leaf), 2 (leaf)."""
        ln = self.line
        ns = self.next_nonspace
        c = ln[ns] if ns < len(ln) else ""
        ind = self.indented
        # block quote
        if not ind and c == ">":
            self.advance_next_nonspace()
            self.advance_offset(1)
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote", ns)
            return 1
        # ATX
        if not ind and c == "#":
            m = RE_ATX.match(ln, ns)
            if m:
                self.advance_next_nonspace()
                self.advance_offset(len(m.group(0)))
                self.close_unmatched()
                b = self.add_child("heading", ns)
                b.level = len(m.group(0).strip())
                content = ln[self.offset:]
                content = re.sub(r"^[ \t]*#+[ \t]*$", "", content)
                content = re.sub(r"[ \t]+#+[ \t]*$", "", content)
                b.content = content
                self.advance_offset(len(ln) - self.offset)
                return 2
        # fenced code
        if not ind and (c == "`" or c == "~"):
            m = RE_FENCE.match(ln, ns)
            if m:
                self.close_unmatched()
                b = self.add_child("code_block", ns)
                b.is_fenced = True
                b.fence_length = len(m.group(0))
                b.fence_char = m.group(0)[0]
                b.fence_offset = self.indent
                self.advance_next_nonspace()
                self.advance_offset(b.fence_length)
                return 2
        # html block
        if not ind and c == "<":
            s = ln[ns:]
            for bt in range(1, 8):
                if HTML_START[bt].match(s):
                    if bt < 7 or (container.type != "paragraph" and not (
                            not self.all_closed and not self.blank and self.tip.type == "paragraph")):
                        self.close_unmatched()
                        b = self.add_child("html_block", self.offset)
                        b.html_type = bt
                        return 2
        # setext
        if not ind and container.type == "paragraph" and c in ("=", "-"):
            m = RE_SETEXT.match(ln, ns)
            if m:
                self.close_unmatched()
                cnt = container.content
                while cnt.startswith("["):
                    p = parse_reference(cnt, self.refmap)
                    if not p:
                        break
                    cnt = cnt[p:]
                container.content = cnt
                if cnt:
                    h = Block("heading", container.start_line)
                    h.level = 1 if c == "=" else 2
                    h.content = cnt
                    container.insert_after(h)
                    container.unlink()
                    self.tip = h
                    self.advance_offset(len(ln) - self.offset)
                    return 2
                return 0
        # thematic break
        if not ind and c in ("*", "_", "-") and RE_THEMATIC.match(ln, ns):
            self.close_unmatched()
            self.add_child("thematic_break", ns)
            self.advance_offset(len(ln) - self.offset)
            return 2
        # list item
        if (not ind or container.type == "list") and c:
            data = self.parse_list_marker(container)
            if data is not None:
                self.close_unmatched()
                if self.tip.type != "list" or not self._lists_match(self.tip.list_data, data):
                    lst = self.add_child("list", ns)
                    lst.list_data = data
                it = self.add_child("item", ns)
                it.list_data = data
                return 1
        # indented code
        if ind and self.tip.type != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child("code_block", self.offset)
            return 2
        return 0

    @staticmethod
    def _lists_match(a, b):
        return (a["type"] == b["type"] and a["delimiter"] == b["delimiter"]
                and a["bullet_char"] == b["bullet_char"])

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
            r = self.cont(container)
            if r == 0:
                continue
            if r == 1:
                container = container.parent
                break
            return
        self.all_closed = container is self.oldtip
        self.last_matched = container
        matched_leaf = container.type != "paragraph" and container.type in (
            "code_block", "html_block")
        while not matched_leaf:
            self.find_next_nonspace()
            r = self.try_starts(container)
            if r == 0:
                self.advance_next_nonspace()
                break
            container = self.tip
            if r == 2:
                matched_leaf = True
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
                if t == "html_block" and 1 <= container.html_type <= 5:
                    if HTML_END[container.html_type].search(self.line[self.offset:]):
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
        while self.tip is not None:
            self.finalize(self.tip)
        ip = InlineParser(self.refmap)
        self._inlines(self.doc, ip)
        return self.doc

    def _inlines(self, node, ip):
        c = node.first_child
        while c is not None:
            if c.type in ("paragraph", "heading"):
                ip.parse(c)
            elif c.type in ("document", "block_quote", "list", "item"):
                self._inlines(c, ip)
            c = c.next


# ---------------------------------------------------------------- rendering

def _plain(node, out):
    c = node.first_child
    while c is not None:
        t = c.type
        if t in ("text", "code"):
            out.append(c.literal)
        elif t in ("softbreak", "linebreak"):
            out.append("\n")
        elif t == "html_inline":
            pass
        else:
            _plain(c, out)
        c = c.next


def render_inlines(node, out):
    c = node.first_child
    while c is not None:
        t = c.type
        if t == "text":
            out.append(escape_html(c.literal))
        elif t == "softbreak":
            out.append("\n")
        elif t == "linebreak":
            out.append("<br />\n")
        elif t == "code":
            out.append("<code>" + escape_html(c.literal) + "</code>")
        elif t == "html_inline":
            out.append(c.literal)
        elif t == "emph":
            out.append("<em>")
            render_inlines(c, out)
            out.append("</em>")
        elif t == "strong":
            out.append("<strong>")
            render_inlines(c, out)
            out.append("</strong>")
        elif t == "link":
            out.append('<a href="' + escape_html(c.dest) + '"')
            if c.title:
                out.append(' title="' + escape_html(c.title) + '"')
            out.append(">")
            render_inlines(c, out)
            out.append("</a>")
        elif t == "image":
            alt = []
            _plain(c, alt)
            out.append('<img src="' + escape_html(c.dest) + '" alt="'
                       + escape_html("".join(alt)) + '"')
            if c.title:
                out.append(' title="' + escape_html(c.title) + '"')
            out.append(" />")
        c = c.next


class _Out:
    def __init__(self):
        self.parts = []
        self.last = "\n"

    def lit(self, s):
        if s:
            self.parts.append(s)
            self.last = s[-1]

    def cr(self):
        if self.last != "\n":
            self.lit("\n")


def render_blocks(node, o, tight=False):
    c = node.first_child
    while c is not None:
        t = c.type
        if t == "paragraph":
            if tight:
                buf = []
                render_inlines(c, buf)
                o.lit("".join(buf))
            else:
                o.cr()
                buf = []
                render_inlines(c, buf)
                o.lit("<p>" + "".join(buf) + "</p>\n")
        elif t == "heading":
            o.cr()
            buf = []
            render_inlines(c, buf)
            o.lit("<h%d>%s</h%d>\n" % (c.level, "".join(buf), c.level))
        elif t == "block_quote":
            o.cr()
            o.lit("<blockquote>\n")
            render_blocks(c, o)
            o.cr()
            o.lit("</blockquote>\n")
        elif t == "list":
            o.cr()
            d = c.list_data
            if d["type"] == "bullet":
                o.lit("<ul>\n")
            elif d["start"] != 1:
                o.lit('<ol start="%d">\n' % d["start"])
            else:
                o.lit("<ol>\n")
            render_blocks(c, o, c.tight)
            o.cr()
            o.lit("</ul>\n" if d["type"] == "bullet" else "</ol>\n")
        elif t == "item":
            o.cr()
            o.lit("<li>")
            render_blocks(c, o, tight)
            o.lit("</li>\n")
        elif t == "code_block":
            o.cr()
            cls = ""
            if c.is_fenced and c.info:
                lang = re.split(r"[ \t\n]", c.info)[0]
                if lang:
                    cls = ' class="language-' + escape_html(lang) + '"'
            o.lit("<pre><code" + cls + ">" + escape_html(c.literal) + "</code></pre>\n")
        elif t == "html_block":
            o.cr()
            o.lit(c.literal + "\n")
        elif t == "thematic_break":
            o.cr()
            o.lit("<hr />\n")
        c = c.next


def to_html(markdown):
    import sys
    if sys.getrecursionlimit() < 30000:
        sys.setrecursionlimit(30000)
    doc = Parser().parse(markdown)
    o = _Out()
    render_blocks(doc, o)
    return "".join(o.parts)
