"""Block structure parsing and HTML rendering."""
import re

from .inlines import (OPEN_TAG, CLOSE_TAG, escape_html, normalize_label, parse_dest,
                      parse_label, parse_title, render_inlines, unescape_string)


class Block:
    __slots__ = ("t", "children", "parent", "open", "content", "last_line_blank",
                 "last_line_checked", "start_line", "list_data", "info", "fenced",
                 "fence_char", "fence_len", "fence_offset", "level", "html_type",
                 "tight", "literal")

    def __init__(self, t, start_line=0):
        self.t = t
        self.children = []
        self.parent = None
        self.open = True
        self.content = ""
        self.last_line_blank = False
        self.last_line_checked = False
        self.start_line = start_line
        self.list_data = None
        self.info = None
        self.fenced = False
        self.fence_char = None
        self.fence_len = 0
        self.fence_offset = 0
        self.level = 0
        self.html_type = 0
        self.tight = True
        self.literal = ""


_BLOCK6 = ("address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|"
           "details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|"
           "h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|"
           "noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|"
           "thead|title|tr|track|ul")
HTML_OPEN = [
    None,
    re.compile(r"<(?:script|pre|style|textarea)(?:\s|>|$)", re.I),
    re.compile(r"<!--"),
    re.compile(r"<\?"),
    re.compile(r"<![A-Za-z]"),
    re.compile(r"<!\[CDATA\["),
    re.compile(r"</?(?:" + _BLOCK6 + r")(?:\s|/?>|$)", re.I),
    re.compile(r"(?!</?(?:script|style|pre|textarea)[\s>/])(?:" + OPEN_TAG + "|" + CLOSE_TAG + r")\s*$", re.I),
]
HTML_END = [
    None,
    re.compile(r"</(?:script|pre|style|textarea)>", re.I),
    re.compile(r"-->"),
    re.compile(r"\?>"),
    re.compile(r">"),
    re.compile(r"\]\]>"),
]

RE_THEMATIC = re.compile(r"(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$")
RE_ATX = re.compile(r"#{1,6}(?:[ \t]+|$)")
RE_FENCE = re.compile(r"`{3,}(?!.*`)|~{3,}")
RE_CLOSE_FENCE = re.compile(r"(?:`{3,}|~{3,})(?=[ \t]*$)")
RE_SETEXT = re.compile(r"(?:=+|-+)[ \t]*$")
RE_BULLET = re.compile(r"[*+-]")
RE_ORDERED = re.compile(r"(\d{1,9})([.)])")
RE_SPECIAL = re.compile(r"[#`~*+_=<>0-9-]")
RE_BLANK = re.compile(r"[ \t]*$")


def parse_refdefs(content, refmap):
    """Consume link reference definitions at start of content; return the rest."""
    pos = 0
    n = len(content)
    while pos < n and content[pos] == "[":
        end = parse_label(content, pos)
        if end is None or end >= n or content[end] != ":":
            break
        label = normalize_label(content[pos + 1:end - 1])
        p = end + 1
        m = re.compile(r"[ \t]*(?:\n[ \t]*)?").match(content, p)
        p = m.end()
        r = parse_dest(content, p)
        if r is None or r[1] == p:
            break
        dest, p2 = r
        eol = re.compile(r"[ \t]*(?:\n|$)")
        title = None
        newpos = None
        m = re.compile(r"[ \t]*(?:\n[ \t]*)?").match(content, p2)
        if m.end() > p2:
            rt = parse_title(content, m.end())
            if rt is not None:
                m2 = eol.match(content, rt[1])
                if m2:
                    title = rt[0]
                    newpos = m2.end()
        if newpos is None:
            m2 = eol.match(content, p2)
            if not m2:
                break
            newpos = m2.end()
        if label and label not in refmap:
            refmap[label] = (dest, title)
        pos = newpos
    return content[pos:]


class Parser:
    def __init__(self):
        self.doc = Block("document", 0)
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
        return self.line[i] if i < len(self.line) else None

    def add_line(self):
        tip = self.tip
        if self.partially_consumed_tab:
            self.offset += 1
            to_tab = 4 - (self.column % 4)
            tip.content += " " * to_tab + self.line[self.offset:] + "\n"
        else:
            tip.content += self.line[self.offset:] + "\n"

    def add_child(self, t, offset=None):
        while not can_contain(self.tip.t, t):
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

    def finalize(self, b):
        above = b.parent
        b.open = False
        t = b.t
        if t == "paragraph":
            b.content = parse_refdefs(b.content, self.refmap)
            if not b.content.strip(" \t\r\n"):
                if above is not None and b in above.children:
                    above.children.remove(b)
        elif t == "code_block":
            if b.fenced:
                first, _, rest = b.content.partition("\n")
                b.info = unescape_string(first.strip())
                b.literal = rest
            else:
                b.literal = re.sub(r"(?:\n *)+$", "\n", b.content)
        elif t == "html_block":
            b.literal = re.sub(r"(?:\n *)+$", "", b.content)
        elif t == "list":
            b.tight = True
            items = b.children
            for idx, item in enumerate(items):
                last_item = idx == len(items) - 1
                if ends_with_blank_line(item) and not last_item:
                    b.tight = False
                    break
                subs = item.children
                for j, sub in enumerate(subs):
                    if ends_with_blank_line(sub) and (not last_item or j < len(subs) - 1):
                        b.tight = False
                        break
                if not b.tight:
                    break
        self.tip = above

    # ---- block continuation
    def cont(self, b):
        t = b.t
        if t == "document" or t == "list":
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
            ld = b.list_data
            if self.blank:
                if not b.children:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= ld["marker_offset"] + ld["padding"]:
                self.advance_offset(ld["marker_offset"] + ld["padding"], True)
            else:
                return 1
            return 0
        if t == "heading" or t == "thematic_break":
            return 1
        if t == "code_block":
            if b.fenced:
                line = self.line
                if (self.indent <= 3 and self.peek(self.next_nonspace) == b.fence_char):
                    m = RE_CLOSE_FENCE.match(line, self.next_nonspace)
                    if m and len(m.group()) >= b.fence_len:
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

    # ---- block starts
    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        rest = self.line[self.next_nonspace:]
        data = {"tight": True, "marker_offset": self.indent}
        m = RE_BULLET.match(rest)
        if m:
            data["type"] = "bullet"
            data["bullet_char"] = m.group()
        else:
            m = RE_ORDERED.match(rest)
            if m and (container.t != "paragraph" or m.group(1) == "1"):
                data["type"] = "ordered"
                data["start"] = int(m.group(1))
                data["delimiter"] = m.group(2)
            else:
                return None
        mlen = len(m.group())
        nextc = self.peek(self.next_nonspace + mlen)
        if nextc is not None and nextc not in (" ", "\t"):
            return None
        if container.t == "paragraph" and RE_BLANK.match(self.line, self.next_nonspace + mlen):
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
        after = self.column - spaces_start_col
        if after >= 5 or after < 1 or blank_item:
            data["padding"] = mlen + 1
            self.column = spaces_start_col
            self.offset = spaces_start_offset
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
        else:
            data["padding"] = mlen + after
        return data

    def try_starts(self, container):
        """Returns 0 no match, 1 container, 2 leaf."""
        line = self.line
        ns = self.next_nonspace
        c = line[ns] if ns < len(line) else ""
        # block quote
        if not self.indented and c == ">":
            self.advance_next_nonspace()
            self.advance_offset(1)
            if self.peek(self.offset) in (" ", "\t"):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child("block_quote")
            return 1
        # ATX heading
        if not self.indented and c == "#":
            m = RE_ATX.match(line, ns)
            if m:
                self.advance_next_nonspace()
                self.advance_offset(len(m.group()))
                self.close_unmatched()
                h = self.add_child("heading")
                h.level = len(m.group().strip())
                s = line[self.offset:]
                s = re.sub(r"^[ \t]*#+[ \t]*$", "", s)
                s = re.sub(r"[ \t]+#+[ \t]*$", "", s)
                h.content = s
                self.advance_offset(len(line) - self.offset)
                return 2
        # fenced code
        if not self.indented and (c == "`" or c == "~"):
            m = RE_FENCE.match(line, ns)
            if m:
                flen = len(m.group())
                self.close_unmatched()
                b = self.add_child("code_block")
                b.fenced = True
                b.fence_len = flen
                b.fence_char = m.group()[0]
                b.fence_offset = self.indent
                self.advance_next_nonspace()
                self.advance_offset(flen)
                return 2
        # HTML block
        if not self.indented and c == "<":
            for bt in range(1, 8):
                if HTML_OPEN[bt].match(line, ns):
                    if bt < 7 or (container.t != "paragraph" and not (
                            not self.all_closed and not self.blank and self.tip.t == "paragraph")):
                        self.close_unmatched()
                        b = self.add_child("html_block")
                        b.html_type = bt
                        return 2
        # setext heading
        if not self.indented and container.t == "paragraph" and (c == "=" or c == "-"):
            m = RE_SETEXT.match(line, ns)
            if m:
                self.close_unmatched()
                container.content = parse_refdefs(container.content, self.refmap)
                if container.content.strip(" \t\r\n"):
                    container.t = "heading"
                    container.level = 1 if c == "=" else 2
                    self.advance_offset(len(line) - self.offset)
                    return 2
                # paragraph consisted only of ref defs: drop it and fall through
                return 0
        # thematic break
        if not self.indented and c in ("*", "_", "-") and RE_THEMATIC.match(line, ns):
            self.close_unmatched()
            self.add_child("thematic_break")
            self.advance_offset(len(line) - self.offset)
            return 2
        # list item
        if not self.indented or container.t == "list":
            data = self.parse_list_marker(container)
            if data is not None:
                self.close_unmatched()
                if self.tip.t != "list" or not lists_match(container.list_data, data):
                    lst = self.add_child("list")
                    lst.list_data = data
                item = self.add_child("item")
                item.list_data = data
                return 1
        # indented code
        if self.indented and self.tip.t != "paragraph" and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child("code_block")
            return 2
        return 0

    def incorporate_line(self, line):
        self.line_number += 1
        self.line = line
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partially_consumed_tab = False
        all_matched = True
        container = self.doc
        self.oldtip = self.tip
        while container.children and container.children[-1].open:
            container = container.children[-1]
            self.find_next_nonspace()
            r = self.cont(container)
            if r == 0:
                continue
            if r == 1:
                all_matched = False
                break
            return  # 2: line consumed
        if not all_matched:
            container = container.parent
        self.all_closed = container is self.oldtip
        self.last_matched = container
        matched_leaf = container.t != "paragraph" and accepts_lines(container.t)
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not (self.next_nonspace < len(line)
                                          and RE_SPECIAL.match(line[self.next_nonspace])):
                self.advance_next_nonspace()
                break
            r = self.try_starts(container)
            if r == 1:
                container = self.tip
            elif r == 2:
                container = self.tip
                matched_leaf = True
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
                t == "block_quote" or (t == "code_block" and container.fenced)
                or (t == "item" and not container.children and container.start_line == self.line_number))
            cont = container
            while cont is not None:
                cont.last_line_blank = llb
                cont = cont.parent
            if accepts_lines(t):
                self.add_line()
                if t == "html_block" and 1 <= container.html_type <= 5:
                    if HTML_END[container.html_type].search(line, self.offset):
                        self.finalize(container)
            elif self.offset < len(line) and not self.blank:
                container = self.add_child("paragraph")
                self.advance_next_nonspace()
                self.add_line()

    def parse(self, text):
        text = text.replace("\x00", "�")
        lines = re.split(r"\r\n|\n|\r", text)
        if lines and lines[-1] == "":
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
        return self.doc


def accepts_lines(t):
    return t == "paragraph" or t == "code_block" or t == "html_block"


def can_contain(parent, child):
    if parent == "list":
        return child == "item"
    return parent in ("document", "block_quote", "item") and child != "item"


def lists_match(a, b):
    return (a["type"] == b["type"] and a.get("delimiter") == b.get("delimiter")
            and a.get("bullet_char") == b.get("bullet_char"))


def ends_with_blank_line(b):
    while b is not None:
        if b.last_line_blank:
            return True
        if not b.last_line_checked and (b.t == "list" or b.t == "item"):
            b.last_line_checked = True
            b = b.children[-1] if b.children else None
        else:
            b.last_line_checked = True
            break
    return False


# ---- rendering

def render(doc, refmap):
    out = []

    def cr():
        if out and not out[-1].endswith("\n"):
            out.append("\n")

    def walk(b, tight_parent):
        t = b.t
        if t == "paragraph":
            if tight_parent:
                out.append(render_inlines(b.content.strip(" \t\r\n"), refmap))
            else:
                cr()
                out.append("<p>" + render_inlines(b.content.strip(" \t\r\n"), refmap) + "</p>")
                cr()
        elif t == "heading":
            cr()
            lv = b.level
            out.append("<h%d>%s</h%d>" % (lv, render_inlines(b.content.strip(" \t\r\n"), refmap), lv))
            cr()
        elif t == "block_quote":
            cr()
            out.append("<blockquote>")
            cr()
            for c in b.children:
                walk(c, False)
            cr()
            out.append("</blockquote>")
            cr()
        elif t == "list":
            cr()
            ld = b.list_data
            if ld["type"] == "bullet":
                out.append("<ul>")
                tag = "ul"
            else:
                tag = "ol"
                if ld["start"] != 1:
                    out.append('<ol start="%d">' % ld["start"])
                else:
                    out.append("<ol>")
            cr()
            for item in b.children:
                out.append("<li>")
                for c in item.children:
                    walk(c, b.tight)
                out.append("</li>")
                cr()
            cr()
            out.append("</" + tag + ">")
            cr()
        elif t == "code_block":
            cr()
            cls = ""
            if b.fenced and b.info:
                word = re.split(r"[ \t\r\n\f\v]+", b.info)[0]
                if word:
                    cls = ' class="language-' + escape_html(word) + '"'
            out.append("<pre><code" + cls + ">" + escape_html(b.literal) + "</code></pre>")
            cr()
        elif t == "html_block":
            cr()
            out.append(b.literal)
            cr()
        elif t == "thematic_break":
            cr()
            out.append("<hr />")
            cr()

    for c in doc.children:
        walk(c, False)
    return "".join(out)


def convert(text):
    p = Parser()
    doc = p.parse(text)
    return render(doc, p.refmap)
