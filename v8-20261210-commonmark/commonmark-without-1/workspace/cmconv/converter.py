"""Block-level parsing and HTML rendering."""
import re
from .inlines import (InlineParser, parse_reference, normalize_label, unescape_string,
                      escape_html, render_inlines, OPENTAG, CLOSETAG)

BLOCK_TAGS = ('address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|'
              'dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|'
              'frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|legend|li|link|main|menu|'
              'menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|'
              'tbody|td|tfoot|th|thead|title|tr|track|ul')

HTML_OPEN = [
    None,
    re.compile(r'<(?:script|pre|style|textarea)(?:[ \t\n\f\r>]|$)', re.I),
    re.compile(r'<!--'),
    re.compile(r'<\?'),
    re.compile(r'<![A-Za-z]'),
    re.compile(r'<!\[CDATA\['),
    re.compile(r'</?(?:' + BLOCK_TAGS + r')(?:[ \t\n\f\r>]|/>|$)', re.I),
    re.compile(r'(?:' + OPENTAG + '|' + CLOSETAG + r')[ \t]*$'),
]
HTML_CLOSE = [
    None,
    re.compile(r'</(?:script|pre|style|textarea)>', re.I),
    re.compile(r'-->'),
    re.compile(r'\?>'),
    re.compile(r'>'),
    re.compile(r'\]\]>'),
]

RE_ATX = re.compile(r'#{1,6}(?:[ \t]+|$)')
RE_FENCE = re.compile(r'`{3,}(?!.*`)|~{3,}')
RE_CLOSE_FENCE = re.compile(r'(?:`{3,}|~{3,})[ \t]*$')
RE_SETEXT = re.compile(r'(?:=+|-+)[ \t]*$')
RE_THEMATIC = re.compile(r'(?:(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}|(?:-[ \t]*){3,})$')
RE_BULLET = re.compile(r'[*+-]')
RE_ORDERED = re.compile(r'(\d{1,9})([.)])')
RE_SPECIAL = re.compile(r'[#`~*+_=<>0-9-]')


class Node:
    __slots__ = ('type', 'children', 'parent', 'open', 'lines', 'literal', 'level', 'info',
                 'fenced', 'fchar', 'flen', 'foff', 'html_type', 'ldata', 'tight',
                 'last_blank', 'start_line', 'inlines', 'content')

    def __init__(self, type_, line=0):
        self.type = type_
        self.children = []
        self.parent = None
        self.open = True
        self.lines = []
        self.literal = ''
        self.level = 0
        self.info = ''
        self.fenced = False
        self.fchar = ''
        self.flen = 0
        self.foff = 0
        self.html_type = 0
        self.ldata = None
        self.tight = True
        self.last_blank = False
        self.start_line = line
        self.content = ''


def can_contain(parent, child):
    if parent in ('document', 'block_quote', 'item'):
        return child != 'item'
    if parent == 'list':
        return child == 'item'
    return False


def accepts_lines(t):
    return t in ('paragraph', 'code_block', 'html_block')


class BlockParser:
    def __init__(self):
        self.doc = Node('document')
        self.tip = self.doc
        self.oldtip = self.doc
        self.refmap = {}
        self.lineno = 0

    # ---- helpers
    def add_child(self, type_, offset=0):
        while not can_contain(self.tip.type, type_):
            self.finalize(self.tip)
        n = Node(type_, self.lineno)
        n.parent = self.tip
        self.tip.children.append(n)
        self.tip = n
        return n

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
        t = b.type
        if t == 'paragraph':
            content = ''.join(b.lines)
            while content[:1] == '[':
                r = parse_reference(content)
                if r is None:
                    break
                consumed, label, dest, title = r
                key = normalize_label(label)
                if key not in self.refmap:
                    self.refmap[key] = (dest, title)
                content = content[consumed:]
            b.content = content
            if not content.strip():
                if above is not None:
                    above.children.remove(b)
        elif t == 'code_block':
            if b.fenced:
                first = b.lines[0] if b.lines else ''
                b.info = unescape_string(first.strip())
                b.literal = ''.join(b.lines[1:])
            else:
                c = ''.join(b.lines)
                b.literal = re.sub(r'(\n *)+$', '\n', c)
        elif t == 'html_block':
            b.literal = re.sub(r'(\n *)+$', '', ''.join(b.lines))
        elif t == 'list':
            b.tight = True
            for idx, item in enumerate(b.children):
                last_item = idx == len(b.children) - 1
                if self.ends_blank(item) and not last_item:
                    b.tight = False
                    break
                done = False
                for j, sub in enumerate(item.children):
                    if self.ends_blank(sub) and (not last_item or j < len(item.children) - 1):
                        b.tight = False
                        done = True
                        break
                if done:
                    break
        self.tip = above

    def ends_blank(self, b):
        while b is not None:
            if b.last_blank:
                return True
            if b.type in ('list', 'item') and b.children:
                b = b.children[-1]
            else:
                break
        return False

    # ---- line state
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
        self.next_nonspace_col = cols
        self.indent = cols - self.column
        self.indented = self.indent >= 4

    def advance_next_nonspace(self):
        self.offset = self.next_nonspace
        self.column = self.next_nonspace_col
        self.partial_tab = False

    def advance_offset(self, count, columns):
        line = self.line
        n = len(line)
        while count > 0 and self.offset < n:
            c = line[self.offset]
            if c == '\t':
                to_tab = 4 - (self.column % 4)
                if columns:
                    self.partial_tab = to_tab > count
                    add = count if self.partial_tab else to_tab
                    self.column += add
                    self.offset += 0 if self.partial_tab else 1
                    count -= add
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
            self.tip.lines.append(' ' * to_tab + self.line[self.offset:] + '\n')
        else:
            self.tip.lines.append(self.line[self.offset:] + '\n')

    def peek(self, i):
        return self.line[i] if i < len(self.line) else ''

    # ---- continuation
    def cont(self, b):
        t = b.type
        if t == 'block_quote':
            if not self.indented and self.peek(self.next_nonspace) == '>':
                self.advance_next_nonspace()
                self.advance_offset(1, False)
                if self.peek(self.offset) in (' ', '\t'):
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == 'item':
            ld = b.ldata
            if self.blank:
                if not b.children:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= ld['marker_offset'] + ld['padding']:
                self.advance_offset(ld['marker_offset'] + ld['padding'], True)
            else:
                return 1
            return 0
        if t == 'list':
            return 0
        if t == 'paragraph':
            return 1 if self.blank else 0
        if t == 'code_block':
            if b.fenced:
                if self.indent <= 3 and self.peek(self.next_nonspace) == b.fchar:
                    m = RE_CLOSE_FENCE.match(self.line, self.next_nonspace)
                    if m and len(m.group(0).rstrip(' \t')) >= b.flen and m.group(0)[0] == b.fchar:
                        self.finalize(b)
                        return 2
                i = b.foff
                while i > 0 and self.peek(self.offset) in (' ', '\t'):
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
            return 1 if (self.blank and b.html_type in (6, 7)) else 0
        return 1

    # ---- block starts
    def start_block_quote(self, container):
        if not self.indented and self.peek(self.next_nonspace) == '>':
            self.advance_next_nonspace()
            self.advance_offset(1, False)
            if self.peek(self.offset) in (' ', '\t'):
                self.advance_offset(1, True)
            self.close_unmatched()
            self.add_child('block_quote')
            return 1
        return 0

    def start_atx(self, container):
        if self.indented:
            return 0
        m = RE_ATX.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.advance_next_nonspace()
        self.advance_offset(len(m.group(0)), False)
        self.close_unmatched()
        h = self.add_child('heading')
        h.level = len(m.group(0).strip())
        rest = self.line[self.offset:]
        rest = re.sub(r'^[ \t]*#+[ \t]*$', '', rest)
        rest = re.sub(r'[ \t]+#+[ \t]*$', '', rest)
        h.lines = [rest]
        self.advance_offset(len(self.line) - self.offset, False)
        return 2

    def start_fence(self, container):
        if self.indented:
            return 0
        m = RE_FENCE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched()
        b = self.add_child('code_block')
        b.fenced = True
        b.fchar = m.group(0)[0]
        b.flen = len(m.group(0))
        b.foff = self.indent
        self.advance_next_nonspace()
        self.advance_offset(b.flen, False)
        return 2

    def start_html(self, container):
        if self.indented or self.peek(self.next_nonspace) != '<':
            return 0
        for bt in range(1, 8):
            if HTML_OPEN[bt].match(self.line, self.next_nonspace):
                if bt < 7 or (container.type != 'paragraph' and not (
                        not self.all_closed and not self.blank and self.tip.type == 'paragraph')):
                    self.close_unmatched()
                    b = self.add_child('html_block')
                    b.html_type = bt
                    return 2
        return 0

    def start_setext(self, container):
        if self.indented or container.type != 'paragraph':
            return 0
        m = RE_SETEXT.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched()
        content = ''.join(container.lines)
        while content[:1] == '[':
            r = parse_reference(content)
            if r is None:
                break
            consumed, label, dest, title = r
            key = normalize_label(label)
            if key not in self.refmap:
                self.refmap[key] = (dest, title)
            content = content[consumed:]
        if content.strip():
            h = Node('heading', container.start_line)
            h.level = 1 if m.group(0)[0] == '=' else 2
            h.lines = [content]
            p = container.parent
            p.children[p.children.index(container)] = h
            h.parent = p
            h.open = True
            self.tip = h
            self.advance_offset(len(self.line) - self.offset, False)
            return 2
        container.lines = []
        container.children = []
        return 0

    def start_thematic(self, container):
        if self.indented:
            return 0
        if RE_THEMATIC.match(self.line, self.next_nonspace):
            self.close_unmatched()
            self.add_child('thematic_break')
            self.advance_offset(len(self.line) - self.offset, False)
            return 2
        return 0

    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        line = self.line
        ns = self.next_nonspace
        m = RE_BULLET.match(line, ns)
        data = {'type': 'bullet', 'bullet': None, 'start': None, 'delim': None}
        if m:
            data['bullet'] = m.group(0)
        else:
            m = RE_ORDERED.match(line, ns)
            if not m:
                return None
            if container.type == 'paragraph' and m.group(1) != '1':
                return None
            data['type'] = 'ordered'
            data['start'] = int(m.group(1))
            data['delim'] = m.group(2)
        after = ns + len(m.group(0))
        nxt = line[after:after + 1]
        if nxt not in ('', ' ', '\t'):
            return None
        if container.type == 'paragraph' and not line[after:].strip(' \t'):
            return None
        mlen = len(m.group(0))
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        sc = self.column
        so = self.offset
        while True:
            self.advance_offset(1, True)
            nc = self.peek(self.offset)
            if not (self.column - sc < 5 and nc in (' ', '\t')):
                break
        blank_item = self.peek(self.offset) == ''
        spaces = self.column - sc
        if spaces >= 5 or spaces < 1 or blank_item:
            data['padding'] = mlen + 1
            self.column = sc
            self.offset = so
            if self.peek(self.offset) in (' ', '\t'):
                self.advance_offset(1, True)
        else:
            data['padding'] = mlen + spaces
        data['marker_offset'] = self.indent
        return data

    def start_list_item(self, container):
        if self.indented and container.type != 'list':
            return 0
        data = self.parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched()
        tip = self.tip
        if tip.type != 'list' or not self.lists_match(tip.ldata, data):
            lst = self.add_child('list')
            lst.ldata = data
        it = self.add_child('item')
        it.ldata = data
        return 1

    @staticmethod
    def lists_match(a, b):
        return a['type'] == b['type'] and a['delim'] == b['delim'] and a['bullet'] == b['bullet']

    def start_indented(self, container):
        if self.indented and self.tip.type != 'paragraph' and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child('code_block')
            return 2
        return 0

    # ---- main
    def incorporate_line(self, line):
        self.lineno += 1
        self.line = line
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partial_tab = False
        self.all_closed = True
        container = self.doc
        self.oldtip = self.tip
        stopped = False
        while container.children and container.children[-1].open:
            container = container.children[-1]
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
        matched_leaf = container.type != 'paragraph' and accepts_lines(container.type)
        starts = (self.start_block_quote, self.start_atx, self.start_fence, self.start_html,
                  self.start_setext, self.start_thematic, self.start_list_item, self.start_indented)
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and not RE_SPECIAL.match(self.peek(self.next_nonspace) or ' '):
                self.advance_next_nonspace()
                break
            ok = False
            for st in starts:
                r = st(container)
                if r == 1:
                    container = self.tip
                    ok = True
                    break
                if r == 2:
                    container = self.tip
                    matched_leaf = True
                    ok = True
                    break
            if not ok:
                self.advance_next_nonspace()
                break
        if not self.all_closed and not self.blank and self.tip.type == 'paragraph':
            self.add_line()
        else:
            self.close_unmatched()
            if self.blank and container.children:
                container.children[-1].last_blank = True
            t = container.type
            lb = self.blank and not (t == 'block_quote' or (t == 'code_block' and container.fenced)
                                     or (t == 'item' and not container.children
                                         and container.start_line == self.lineno))
            c = container
            while c is not None:
                c.last_blank = lb
                c = c.parent
            if accepts_lines(t):
                self.add_line()
                if t == 'html_block' and 1 <= container.html_type <= 5 and \
                        HTML_CLOSE[container.html_type].search(self.line[self.offset:]):
                    self.finalize(container)
            elif self.offset < len(self.line) and not self.blank:
                self.add_child('paragraph')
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
        return self.doc


class Renderer:
    def __init__(self, refmap):
        self.out = []
        self.ip = InlineParser(refmap)

    def cr(self):
        if self.out and not self.out[-1].endswith('\n'):
            self.out.append('\n')

    def inl(self, text):
        return render_inlines(self.ip.parse(text))

    def render(self, node, tight=False):
        t = node.type
        o = self.out
        if t == 'document':
            for c in node.children:
                self.render(c)
        elif t == 'paragraph':
            if tight:
                o.append(self.inl(node.content))
            else:
                self.cr()
                o.append('<p>' + self.inl(node.content) + '</p>\n')
        elif t == 'heading':
            self.cr()
            o.append('<h%d>%s</h%d>\n' % (node.level, self.inl(''.join(node.lines)), node.level))
        elif t == 'block_quote':
            self.cr()
            o.append('<blockquote>\n')
            for c in node.children:
                self.render(c)
            self.cr()
            o.append('</blockquote>\n')
        elif t == 'list':
            self.cr()
            ld = node.ldata
            if ld['type'] == 'bullet':
                tag = 'ul'
                o.append('<ul>\n')
            else:
                tag = 'ol'
                o.append('<ol>\n' if ld['start'] == 1 else '<ol start="%d">\n' % ld['start'])
            for c in node.children:
                self.render(c, node.tight)
            self.cr()
            o.append('</%s>\n' % tag)
        elif t == 'item':
            o.append('<li>')
            for c in node.children:
                self.render(c, tight)
            o.append('</li>\n')
        elif t == 'code_block':
            self.cr()
            cls = ''
            if node.fenced and node.info:
                lang = node.info.split(None, 1)[0]
                cls = ' class="language-%s"' % escape_html(lang)
            o.append('<pre><code%s>%s</code></pre>\n' % (cls, escape_html(node.literal)))
        elif t == 'html_block':
            self.cr()
            o.append(node.literal + '\n')
        elif t == 'thematic_break':
            self.cr()
            o.append('<hr />\n')


def to_html(markdown):
    p = BlockParser()
    doc = p.parse(markdown)
    r = Renderer(p.refmap)
    r.render(doc)
    return ''.join(r.out)
