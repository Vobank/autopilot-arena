"""Block-structure parser (line by line, container/leaf algorithm)."""
import re

from .inlines import InlineParser, parse_reference
from .node import Node
from .utils import unescape_string

_BLOCK_NAMES = (
    'address|article|aside|base|basefont|blockquote|body|caption|center|col|'
    'colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|'
    'footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|'
    'legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|'
    'param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|'
    'track|ul')
from .inlines import OPEN_TAG, CLOSE_TAG, WS  # noqa: E402

_I = re.I
RE_HTML_OPEN = [
    None,
    re.compile(r'<(?:script|pre|style|textarea)(?:[ \t\n\x0b\x0c\r>]|$)', _I),
    re.compile(r'<!--'),
    re.compile(r'<\?'),
    re.compile(r'<![A-Za-z]'),
    re.compile(r'<!\[CDATA\['),
    re.compile(r'</?(?:' + _BLOCK_NAMES + r')(?:[ \t\n\x0b\x0c\r]|/?>|$)', _I),
    re.compile(r'(?!<(?:script|style|pre|textarea)(?:[ \t\n\x0b\x0c\r/>]|$))(?:'
               + OPEN_TAG + '|' + CLOSE_TAG + ')' + WS + r'*$', _I),
]
RE_HTML_CLOSE = [
    None,
    re.compile(r'</(?:script|pre|style|textarea)>', _I),
    re.compile(r'-->'),
    re.compile(r'\?>'),
    re.compile(r'>'),
    re.compile(r'\]\]>'),
]
RE_MAYBE_SPECIAL = re.compile(r'[#`~*+_=<>0-9-]')
RE_ATX = re.compile(r'#{1,6}(?:[ \t]+|$)')
RE_FENCE = re.compile(r'`{3,}(?!.*`)|~{3,}')
RE_CLOSE_FENCE = re.compile(r'(?:`{3,}|~{3,})[ \t]*$')
RE_SETEXT = re.compile(r'(?:=+|-+)[ \t]*$')
RE_THEMATIC = re.compile(r'(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$')
RE_THEMATIC_CHARS = re.compile(r'[-_* \t]*$')
RE_BAD_CHARS = re.compile('[\x00\ud800-\udfff]')
RE_BULLET = re.compile(r'[*+-]')
RE_ORDERED = re.compile(r'(\d{1,9})([.)])')
RE_NONBLANK = re.compile(r'[ \t]*\S')
RE_LINES = re.compile(r'\r\n|\n|\r')
RE_ATX_CLOSE1 = re.compile(r'^[ \t]*#+[ \t]*$')
RE_ATX_CLOSE2 = re.compile(r'[ \t]+#+[ \t]*$')
RE_TRAIL_BLANKS = re.compile(r'(\n *)+$')


class ListData:
    """Properties of a list marker."""

    def __init__(self):
        self.type = 'bullet'
        self.tight = True
        self.bullet_char = ''
        self.start = 1
        self.delimiter = ''
        self.padding = 0
        self.marker_offset = 0


def _can_contain(parent, child):
    if parent in ('document', 'block_quote', 'item'):
        return child != 'item'
    if parent == 'list':
        return child == 'item'
    return False


def _accepts_lines(t):
    return t in ('paragraph', 'code_block', 'html_block')


def _ends_with_blank_line(block):
    while block is not None:
        if block.last_line_blank:
            return True
        if not block.last_line_checked and block.type in ('list', 'item'):
            block.last_line_checked = True
            block = block.last_child
        else:
            block.last_line_checked = True
            break
    return False


class BlockParser:
    """Parses a whole document into a block tree with inline children."""

    def parse(self, text):
        """Return the document node for ``text``."""
        self.doc = Node('document')
        self.tip = self.doc
        self.refmap = {}
        self.line_number = 0
        self.offset = self.column = 0
        self.next_nonspace = self.next_nonspace_column = 0
        self.indent = 0
        self.indented = self.blank = False
        self.partially_consumed_tab = False
        self.all_closed = True
        self.last_matched_container = self.doc
        self.oldtip = self.doc
        text = RE_BAD_CHARS.sub('\ufffd', text)
        lines = RE_LINES.split(text)
        if lines and lines[-1] == '':
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
        self.process_inlines()
        return self.doc

    # -- helpers ---------------------------------------------------------
    def peek(self, i):
        return self.line[i] if i < len(self.line) else None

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
        self.blank = i == n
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
            if line[self.offset] == '\t':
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
            self.tip.lines.append(' ' * to_tab + self.line[self.offset:])
        else:
            self.tip.lines.append(self.line[self.offset:])

    def add_child(self, type_, offset):
        while not _can_contain(self.tip.type, type_):
            self.finalize(self.tip)
        node = Node(type_)
        node.start_line = self.line_number
        self.tip.append_child(node)
        self.tip = node
        return node

    def close_unmatched_blocks(self):
        if not self.all_closed:
            while self.oldtip is not self.last_matched_container:
                parent = self.oldtip.parent
                self.finalize(self.oldtip)
                self.oldtip = parent
            self.all_closed = True

    # -- continuation ----------------------------------------------------
    def continue_block(self, c):
        """0 = matched, 1 = not matched, 2 = line consumed."""
        t = c.type
        if t == 'block_quote':
            if not self.indented and self.peek(self.next_nonspace) == '>':
                self.advance_next_nonspace()
                self.advance_offset(1)
                if self.peek(self.offset) in (' ', '\t'):
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == 'item':
            ld = c.list_data
            if self.blank:
                if c.first_child is None:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= ld.marker_offset + ld.padding:
                self.advance_offset(ld.marker_offset + ld.padding, True)
            else:
                return 1
            return 0
        if t == 'heading':
            return 1
        if t == 'code_block':
            if c.fenced:
                if self.indent <= 3 and self.peek(self.next_nonspace) == c.fence_char:
                    m = RE_CLOSE_FENCE.match(self.line, self.next_nonspace)
                    if m and len(m.group().rstrip(' \t')) >= c.fence_length:
                        self.finalize(c)
                        return 2
                i = c.fence_offset
                while i > 0 and self.peek(self.offset) in (' ', '\t'):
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
        if t == 'html_block':
            return 1 if self.blank and c.html_block_type in (6, 7) else 0
        if t == 'paragraph':
            return 1 if self.blank else 0
        return 0  # document, list

    # -- block starts ----------------------------------------------------
    def start_block_quote(self, container):
        if not self.indented and self.peek(self.next_nonspace) == '>':
            self.advance_next_nonspace()
            self.advance_offset(1)
            if self.peek(self.offset) in (' ', '\t'):
                self.advance_offset(1, True)
            self.close_unmatched_blocks()
            self.add_child('block_quote', self.next_nonspace)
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
        self.close_unmatched_blocks()
        h = self.add_child('heading', self.next_nonspace)
        h.level = len(m.group().strip())
        rest = self.line[self.offset:]
        rest = RE_ATX_CLOSE1.sub('', rest)
        rest = RE_ATX_CLOSE2.sub('', rest)
        h.lines = [rest]
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_fenced(self, container):
        if self.indented:
            return 0
        m = RE_FENCE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        length = len(m.group())
        self.close_unmatched_blocks()
        b = self.add_child('code_block', self.next_nonspace)
        b.fenced = True
        b.fence_length = length
        b.fence_char = m.group()[0]
        b.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(length)
        return 2

    def start_html(self, container):
        if self.indented or self.peek(self.next_nonspace) != '<':
            return 0
        s = self.line[self.next_nonspace:]
        for bt in range(1, 8):
            if RE_HTML_OPEN[bt].match(s) and (
                    bt < 7 or (container.type != 'paragraph' and not (
                        not self.all_closed and not self.blank
                        and self.tip.type == 'paragraph'))):
                self.close_unmatched_blocks()
                b = self.add_child('html_block', self.offset)
                b.html_block_type = bt
                return 2
        return 0

    def start_setext(self, container):
        if self.indented or container.type != 'paragraph':
            return 0
        m = RE_SETEXT.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched_blocks()
        content = '\n'.join(container.lines)
        while content[:1] == '[':
            pos = parse_reference(content, self.refmap)
            if pos == 0:
                break
            content = content[pos:]
        if not content.strip(' \t\n'):
            container.lines = []
            return 0
        h = Node('heading')
        h.level = 1 if m.group()[0] == '=' else 2
        h.start_line = container.start_line
        h.lines = [content]
        container.insert_after(h)
        container.unlink()
        self.tip = h
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_thematic(self, container):
        if self.indented or not self.thematic_possible or not RE_THEMATIC.match(self.line, self.next_nonspace):
            return 0
        self.close_unmatched_blocks()
        self.add_child('thematic_break', self.next_nonspace)
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        line = self.line
        ns = self.next_nonspace
        data = ListData()
        data.marker_offset = self.indent
        m = RE_BULLET.match(line, ns)
        if m:
            data.type = 'bullet'
            data.bullet_char = m.group()
        else:
            m = RE_ORDERED.match(line, ns)
            if not m or (container.type == 'paragraph' and m.group(1) != '1'):
                return None
            data.type = 'ordered'
            data.start = int(m.group(1))
            data.delimiter = m.group(2)
        nxt = self.peek(m.end())
        if nxt is not None and nxt not in (' ', '\t'):
            return None
        if container.type == 'paragraph' and not RE_NONBLANK.match(line, m.end()):
            return None
        marker_len = m.end() - ns
        self.advance_next_nonspace()
        self.advance_offset(marker_len, True)
        spaces_start_col = self.column
        spaces_start_offset = self.offset
        while True:
            self.advance_offset(1, True)
            nc = self.peek(self.offset)
            if not (self.column - spaces_start_col < 5 and nc in (' ', '\t')):
                break
        blank_item = self.peek(self.offset) is None
        spaces_after = self.column - spaces_start_col
        if spaces_after >= 5 or spaces_after < 1 or blank_item:
            data.padding = marker_len + 1
            self.column = spaces_start_col
            self.offset = spaces_start_offset
            if self.peek(self.offset) in (' ', '\t'):
                self.advance_offset(1, True)
        else:
            data.padding = marker_len + spaces_after
        return data

    def start_list_item(self, container):
        if self.indented and container.type != 'list':
            return 0
        data = self.parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched_blocks()
        if self.tip.type != 'list' or not self._lists_match(container.list_data, data):
            lst = self.add_child('list', self.next_nonspace)
            lst.list_data = data
        item = self.add_child('item', self.next_nonspace)
        item.list_data = data
        return 1

    @staticmethod
    def _lists_match(a, b):
        return (a is not None and a.type == b.type and a.delimiter == b.delimiter
                and a.bullet_char == b.bullet_char)

    def start_indented_code(self, container):
        if self.indented and self.tip.type != 'paragraph' and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched_blocks()
            self.add_child('code_block', self.offset)
            return 2
        return 0

    # -- main line loop --------------------------------------------------
    def incorporate_line(self, ln):
        self.oldtip = self.tip
        self.offset = self.column = 0
        self.blank = False
        self.partially_consumed_tab = False
        self.line_number += 1
        self.line = ln
        self.thematic_possible = RE_THEMATIC_CHARS.match(ln) is not None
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
                container = container.parent
                all_matched = False
                break
            if r == 2:
                return
        self.all_closed = container is self.oldtip
        self.last_matched_container = container
        matched_leaf = container.type != 'paragraph' and _accepts_lines(container.type)
        starts = self.STARTS
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not RE_MAYBE_SPECIAL.match(self.line, self.next_nonspace):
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
        if not self.all_closed and not self.blank and self.tip.type == 'paragraph':
            self.add_line()
        else:
            self.close_unmatched_blocks()
            if self.blank and container.last_child is not None:
                container.last_child.last_line_blank = True
            t = container.type
            llb = self.blank and not (
                t == 'block_quote'
                or (t == 'code_block' and container.fenced)
                or (t == 'item' and container.first_child is None
                    and container.start_line == self.line_number))
            c = container
            while c is not None:
                c.last_line_blank = llb
                c = c.parent
            if _accepts_lines(t):
                self.add_line()
                if t == 'html_block' and 1 <= container.html_block_type <= 5 \
                        and RE_HTML_CLOSE[container.html_block_type].search(self.line, self.offset):
                    self.finalize(container)
            elif self.offset < len(self.line) and not self.blank:
                container = self.add_child('paragraph', self.offset)
                self.advance_next_nonspace()
                self.add_line()

    def finalize(self, block):
        above = block.parent
        block.open = False
        t = block.type
        if t == 'paragraph':
            content = '\n'.join(block.lines)
            while content[:1] == '[':
                pos = parse_reference(content, self.refmap)
                if pos == 0:
                    break
                content = content[pos:]
            if not content.strip(' \t\n'):
                block.unlink()
            else:
                block.lines = [content]
        elif t == 'code_block':
            if block.fenced:
                first = block.lines[0] if block.lines else ''
                block.info = unescape_string(first.strip(' \t'))
                block.literal = ''.join(l + '\n' for l in block.lines[1:])
            else:
                lit = ''.join(l + '\n' for l in block.lines)
                block.literal = RE_TRAIL_BLANKS.sub('\n', lit)
        elif t == 'html_block':
            block.literal = RE_TRAIL_BLANKS.sub('', '\n'.join(block.lines))
        elif t == 'list':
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

    def process_inlines(self):
        ip = InlineParser(self.refmap)
        stack = [self.doc]
        while stack:
            node = stack.pop()
            if node.type in ('paragraph', 'heading'):
                node.content = '\n'.join(node.lines).strip(' \t\n')
                ip.parse(node)
            else:
                c = node.first_child
                while c is not None:
                    stack.append(c)
                    c = c.next

    STARTS = []


BlockParser.STARTS = [
    BlockParser.start_block_quote, BlockParser.start_atx,
    BlockParser.start_fenced, BlockParser.start_html,
    BlockParser.start_setext, BlockParser.start_thematic,
    BlockParser.start_list_item, BlockParser.start_indented_code,
]
