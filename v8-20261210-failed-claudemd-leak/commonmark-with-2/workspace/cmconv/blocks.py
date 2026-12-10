"""Block structure parser (first phase of CommonMark parsing)."""
import re

from .node import Node
from .inlines import InlineParser

WS = r'[ \t\n\x0b\x0c\r]'
_TAGNAME = r'[A-Za-z][A-Za-z0-9-]*'
_ATTR = WS + r'+[A-Za-z_:][A-Za-z0-9_.:-]*(?:' + WS + r'*=' + WS + r'*(?:[^ \t\n\x0b\x0c\r"\'=<>`]+|\'[^\']*\'|"[^"]*"))?'
_OPENTAG = '<' + _TAGNAME + '(?:' + _ATTR + ')*' + WS + r'*/?>'
_CLOSETAG = '</' + _TAGNAME + WS + '*>'

_BLOCK_TAGS = ('address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|'
               'dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|'
               'hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|'
               'section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul')

HTML_OPEN = [
    None,
    re.compile(r'<(?:script|pre|style|textarea)(?:[ \t\n\x0b\x0c\r>]|$)', re.I),
    re.compile(r'<!--'),
    re.compile(r'<\?'),
    re.compile(r'<![A-Za-z]'),
    re.compile(r'<!\[CDATA\['),
    re.compile(r'</?(?:' + _BLOCK_TAGS + r')(?:[ \t\n\x0b\x0c\r]|/?>|$)', re.I),
    re.compile('(?:' + _OPENTAG + '|' + _CLOSETAG + ')' + WS + '*$'),
]
HTML_CLOSE = [
    None,
    re.compile(r'</(?:script|pre|style|textarea)>', re.I),
    re.compile(r'-->'),
    re.compile(r'\?>'),
    re.compile(r'>'),
    re.compile(r'\]\]>'),
]

RE_THEMATIC = re.compile(r'(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$')
RE_ATX = re.compile(r'#{1,6}(?:[ \t]+|$)')
RE_FENCE = re.compile(r'`{3,}(?!.*`)|~{3,}')
RE_CLOSE_FENCE = re.compile(r'(?:`{3,}|~{3,})[ \t]*$')
RE_SETEXT = re.compile(r'(?:=+|-+)[ \t]*$')
RE_BULLET = re.compile(r'[*+-]')
RE_ORDERED = re.compile(r'([0-9]{1,9})([.)])')
RE_SPECIAL = re.compile(r'[#`~*+_=<>0-9-]')


class ListData:
    """Properties of a list or list item (type, delimiter, tightness, padding)."""

    def __init__(self):
        self.type = 'bullet'
        self.tight = True
        self.bullet_char = ''
        self.start = None
        self.delimiter = ''
        self.padding = 0
        self.marker_offset = 0


def _accepts_lines(t):
    return t in ('paragraph', 'code_block', 'html_block')


def _can_contain(parent, child):
    if parent in ('document', 'block_quote', 'item'):
        return child != 'item'
    if parent == 'list':
        return child == 'item'
    return False


def _ends_with_blank_line(block):
    while block is not None:
        if block.last_line_blank:
            return True
        if not block.last_line_checked and block.type in ('list', 'item'):
            block.last_line_checked = True
            block = block.last
        else:
            block.last_line_checked = True
            break
    return False


class BlockParser:
    """Parses lines into a block tree, then runs the inline parser over leaf blocks."""

    def __init__(self):
        self.doc = Node('document')
        self.tip = self.doc
        self.old_tip = self.doc
        self.last_matched = self.doc
        self.all_closed = True
        self.line = ''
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

    # -- line scanning helpers
    def find_next_nonspace(self):
        line = self.line
        i = self.offset
        cols = self.column
        n = len(line)
        while i < n:
            c = line[i]
            if c == ' ':
                i += 1
                cols += 1
            elif c == '\t':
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
            if c == '\t':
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

    def add_line(self):
        if self.partial_tab:
            self.offset += 1
            to_tab = 4 - (self.column % 4)
            self.tip.content += ' ' * to_tab
        self.tip.content += self.line[self.offset:] + '\n'

    def add_child(self, type, offset):
        while not _can_contain(self.tip.type, type):
            self.finalize(self.tip)
        node = Node(type)
        node.start_line = self.line_number
        self.tip.append_child(node)
        self.tip = node
        return node

    def close_unmatched(self):
        if not self.all_closed:
            while self.old_tip is not self.last_matched:
                parent = self.old_tip.parent
                self.finalize(self.old_tip)
                self.old_tip = parent
            self.all_closed = True

    # -- finalisation
    def finalize(self, block):
        above = block.parent
        block.open = False
        t = block.type
        if t == 'paragraph':
            self.resolve_refs(block)
            if block.content == '':
                block.unlink()
        elif t == 'code_block':
            if block.is_fenced:
                content = block.content
                nl = content.find('\n')
                first = content[:nl]
                rest = content[nl + 1:]
                from .util import unescape_string
                block.info = unescape_string(first.strip())
                block.literal = rest
            else:
                block.literal = re.sub(r'(\n *)+$', '\n', block.content)
            block.content = ''
        elif t == 'html_block':
            block.literal = re.sub(r'(\n *)+$', '', block.content)
            block.content = ''
        elif t == 'list':
            block.list_data.tight = True
            item = block.first
            while item is not None:
                if _ends_with_blank_line(item) and item.next is not None:
                    block.list_data.tight = False
                    break
                sub = item.first
                while sub is not None:
                    if _ends_with_blank_line(sub) and (item.next is not None or sub.next is not None):
                        block.list_data.tight = False
                        break
                    sub = sub.next
                if not block.list_data.tight:
                    break
                item = item.next
        self.tip = above

    def resolve_refs(self, block):
        ip = InlineParser(self.refmap)
        content = block.content
        pos = 0
        while content[pos:pos + 1] == '[':
            n = ip.parse_reference(content[pos:])
            if not n:
                break
            pos += n
        if pos:
            block.content = content[pos:]

    # -- block continuation
    def _continue(self, c):
        t = c.type
        if t == 'block_quote':
            if not self.indented and self.line[self.next_nonspace:self.next_nonspace + 1] == '>':
                self.advance_next_nonspace()
                self.advance_offset(1)
                if self.line[self.offset:self.offset + 1] in (' ', '\t') and self.offset < len(self.line):
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == 'item':
            ld = c.list_data
            if self.blank:
                if c.first is None:
                    return 1
                self.advance_next_nonspace()
                return 0
            if self.indent >= ld.marker_offset + ld.padding:
                self.advance_offset(ld.marker_offset + ld.padding, True)
                return 0
            return 1
        if t in ('heading', 'thematic_break'):
            return 1
        if t == 'code_block':
            if c.is_fenced:
                m = None
                if self.indent <= 3 and self.line[self.next_nonspace:self.next_nonspace + 1] == c.fence_char:
                    m = RE_CLOSE_FENCE.match(self.line, self.next_nonspace)
                if m and len(m.group(0).rstrip(' \t')) >= c.fence_length:
                    self.finalize(c)
                    return 2
                i = c.fence_offset
                while i > 0 and self.line[self.offset:self.offset + 1] in (' ', '\t'):
                    self.advance_offset(1, True)
                    i -= 1
                return 0
            if self.indent >= 4:
                self.advance_offset(4, True)
                return 0
            if self.blank:
                self.advance_next_nonspace()
                return 0
            return 1
        if t == 'html_block':
            return 1 if self.blank and c.html_type in (6, 7) else 0
        if t == 'paragraph':
            return 1 if self.blank else 0
        return 0  # document, list

    # -- block starts
    def _start_block_quote(self, container):
        if not self.indented and self.line[self.next_nonspace:self.next_nonspace + 1] == '>':
            self.advance_next_nonspace()
            self.advance_offset(1)
            if self.line[self.offset:self.offset + 1] in (' ', '\t') and self.offset < len(self.line):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child('block_quote', self.next_nonspace)
            return 1
        return 0

    def _start_atx(self, container):
        if self.indented:
            return 0
        m = RE_ATX.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.advance_next_nonspace()
        self.advance_offset(len(m.group(0)))
        self.close_unmatched()
        h = self.add_child('heading', self.next_nonspace)
        h.level = len(m.group(0).strip())
        text = self.line[self.offset:]
        text = re.sub(r'^[ \t]*#+[ \t]*$', '', text)
        text = re.sub(r'[ \t]+#+[ \t]*$', '', text)
        h.content = text
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def _start_fence(self, container):
        if self.indented:
            return 0
        m = RE_FENCE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        flen = len(m.group(0))
        self.close_unmatched()
        c = self.add_child('code_block', self.next_nonspace)
        c.is_fenced = True
        c.fence_length = flen
        c.fence_char = m.group(0)[0]
        c.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(flen)
        return 2

    def _start_html(self, container):
        if self.indented or self.line[self.next_nonspace:self.next_nonspace + 1] != '<':
            return 0
        s = self.line[self.next_nonspace:]
        for bt in range(1, 8):
            if HTML_OPEN[bt].match(s) and (bt < 7 or (container.type != 'paragraph' and not (
                    not self.all_closed and not self.blank and self.tip.type == 'paragraph'))):
                self.close_unmatched()
                b = self.add_child('html_block', self.offset)
                b.html_type = bt
                return 2
        return 0

    def _start_setext(self, container):
        if self.indented or container.type != 'paragraph':
            return 0
        m = RE_SETEXT.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched()
        self.resolve_refs(container)
        if container.content:
            h = Node('heading')
            h.level = 1 if m.group(0)[0] == '=' else 2
            h.content = container.content
            h.start_line = container.start_line
            container.insert_after(h)
            container.unlink()
            self.tip = h
            self.advance_offset(len(self.line) - self.offset)
            return 2
        return 0

    def _start_thematic(self, container):
        if self.indented or not RE_THEMATIC.match(self.line, self.next_nonspace):
            return 0
        self.close_unmatched()
        self.add_child('thematic_break', self.next_nonspace)
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def _parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        line = self.line
        data = ListData()
        data.marker_offset = self.indent
        m = RE_BULLET.match(line, self.next_nonspace)
        if m:
            data.type = 'bullet'
            data.bullet_char = m.group(0)
        else:
            m = RE_ORDERED.match(line, self.next_nonspace)
            if not m or (container.type == 'paragraph' and m.group(1) != '1'):
                return None
            data.type = 'ordered'
            data.start = int(m.group(1))
            data.delimiter = m.group(2)
        end = m.end()
        nextc = line[end:end + 1]
        if nextc not in ('', ' ', '\t'):
            return None
        if container.type == 'paragraph' and line[end:].strip(' \t') == '':
            return None
        return data, end

    def _start_list_item(self, container):
        if self.indented and container.type != 'list':
            return 0
        parsed = self._parse_list_marker(container)
        if parsed is None:
            return 0
        data, end = parsed
        marker_len = end - self.next_nonspace
        self.advance_next_nonspace()
        self.advance_offset(marker_len, True)
        spaces_start_col = self.column
        spaces_start_offset = self.offset
        while True:
            self.advance_offset(1, True)
            nextc = self.line[self.offset:self.offset + 1]
            if not (self.column - spaces_start_col < 5 and nextc in (' ', '\t')):
                break
        blank_item = self.offset >= len(self.line)
        spaces_after = self.column - spaces_start_col
        if spaces_after >= 5 or spaces_after < 1 or blank_item:
            data.padding = marker_len + 1
            self.column = spaces_start_col
            self.offset = spaces_start_offset
            if self.line[self.offset:self.offset + 1] in (' ', '\t'):
                self.advance_offset(1, True)
        else:
            data.padding = marker_len + spaces_after
        self.close_unmatched()
        if self.tip.type != 'list' or not _lists_match(container.list_data, data):
            lst = self.add_child('list', self.next_nonspace)
            lst.list_data = data
        item = self.add_child('item', self.next_nonspace)
        item.list_data = data
        return 1

    def _start_indented_code(self, container):
        if self.indented and self.tip.type != 'paragraph' and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child('code_block', self.offset)
            return 2
        return 0

    # -- main
    def incorporate_line(self, line):
        self.line = line
        self.line_number += 1
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partial_tab = False
        all_matched = True
        container = self.doc
        self.old_tip = self.tip
        while container.last is not None and container.last.open:
            container = container.last
            self.find_next_nonspace()
            r = self._continue(container)
            if r == 0:
                continue
            if r == 1:
                container = container.parent
                all_matched = False
                break
            return  # r == 2: line fully consumed
        self.all_closed = container is self.old_tip
        self.last_matched = container
        matched_leaf = container.type != 'paragraph' and _accepts_lines(container.type)
        starters = (self._start_block_quote, self._start_atx, self._start_fence, self._start_html,
                    self._start_setext, self._start_thematic, self._start_list_item, self._start_indented_code)
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not RE_SPECIAL.match(self.line, self.next_nonspace):
                self.advance_next_nonspace()
                break
            for st in starters:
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
        if not self.all_closed and not self.blank and self.tip.type == 'paragraph':
            self.add_line()
        else:
            self.close_unmatched()
            if self.blank and container.last is not None:
                container.last.last_line_blank = True
            t = container.type
            llb = self.blank and not (t == 'block_quote' or (t == 'code_block' and container.is_fenced) or (
                t == 'item' and container.first is None and container.start_line == self.line_number))
            c = container
            while c is not None:
                c.last_line_blank = llb
                c = c.parent
            if _accepts_lines(t):
                self.add_line()
                if t == 'html_block' and 1 <= container.html_type <= 5 and \
                        HTML_CLOSE[container.html_type].search(self.line[self.offset:]):
                    self.finalize(container)
            elif self.offset < len(self.line) and not self.blank:
                self.add_child('paragraph', self.offset)
                self.advance_next_nonspace()
                self.add_line()

    def parse(self, text):
        text = text.replace('\x00', '\ufffd')
        lines = re.split(r'\r\n|\n|\r', text)
        if lines and lines[-1] == '':
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
        self.process_inlines(self.doc)
        return self.doc

    def process_inlines(self, doc):
        ip = InlineParser(self.refmap)
        stack = [doc]
        while stack:
            n = stack.pop()
            if n.type in ('paragraph', 'heading'):
                ip.parse(n)
            else:
                c = n.first
                while c is not None:
                    stack.append(c)
                    c = c.next


def _lists_match(a, b):
    return (a is not None and a.type == b.type and a.delimiter == b.delimiter
            and a.bullet_char == b.bullet_char)
