"""Block structure parsing and HTML rendering."""
import re

from ._inline import (InlineParser, N, unescape_string, render_inline, esc,
                      OPEN_TAG, CLOSE_TAG)


class B:
    __slots__ = ('t', 'parent', 'children', 'open', 'content', 'start_line',
                 'llb', 'llc', 'literal', 'info', 'fenced', 'fence_char',
                 'fence_len', 'fence_offset', 'ld', 'level', 'html_type')

    def __init__(self, t, start_line=0):
        self.t = t
        self.parent = None
        self.children = []
        self.open = True
        self.content = ''
        self.start_line = start_line
        self.llb = False
        self.llc = False
        self.literal = ''
        self.info = ''
        self.fenced = False
        self.fence_char = ''
        self.fence_len = 0
        self.fence_offset = 0
        self.ld = None
        self.level = 0
        self.html_type = 0


RE_ATX = re.compile(r'#{1,6}(?:[ \t]+|$)')
RE_FENCE = re.compile(r'`{3,}(?!.*`)|~{3,}')
RE_SETEXT = re.compile(r'(?:=+|-+)[ \t]*$')
RE_THEMATIC = re.compile(r'(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$')
RE_CLOSE_FENCE = re.compile(r'(`{3,}|~{3,})[ \t]*$')
RE_BULLET = re.compile(r'[*+-]')
RE_ORDERED = re.compile(r'(\d{1,9})([.)])')
RE_SPECIAL = re.compile(r'[#`~*+_=<>0-9-]')
RE_ATX_TAIL1 = re.compile(r'^[ \t]*#+[ \t]*$')
RE_ATX_TAIL2 = re.compile(r'[ \t]+#+[ \t]*$')

_BLOCKS = ('address|article|aside|base|basefont|blockquote|body|caption|center|col|'
           'colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|'
           'form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|legend|li|'
           'link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|'
           'section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul')
I = re.I
HTML_OPEN = [
    None,
    re.compile(r'<(?:script|pre|style|textarea)(?:[ \t]|>|$)', I),
    re.compile(r'<!--'),
    re.compile(r'<[?]'),
    re.compile(r'<![A-Za-z]'),
    re.compile(r'<!\[CDATA\['),
    re.compile(r'</?(?:' + _BLOCKS + r')(?:[ \t]|/?>|$)', I),
    re.compile(r'(?:' + OPEN_TAG + '|' + CLOSE_TAG + r')[ \t]*$', I),
]
HTML_CLOSE = [
    None,
    re.compile(r'</(?:script|pre|style|textarea)>', I),
    re.compile(r'-->'),
    re.compile(r'\?>'),
    re.compile(r'>'),
    re.compile(r'\]\]>'),
]

ACCEPTS_LINES = ('paragraph', 'code_block', 'html_block')


def can_contain(parent, child):
    p = parent
    if p in ('document', 'block_quote', 'item'):
        return child != 'item'
    if p == 'list':
        return child == 'item'
    return False


class Parser:
    def __init__(self):
        self.doc = B('document', 1)
        self.tip = self.doc
        self.oldtip = self.doc
        self.refmap = {}
        self.inl = InlineParser(self.refmap)
        self.line_number = 0
        self.line = ''
        self.offset = 0
        self.column = 0
        self.next_nonspace = 0
        self.next_nonspace_column = 0
        self.indent = 0
        self.indented = False
        self.blank = False
        self.partial_tab = False
        self.all_closed = True
        self.last_matched = self.doc

    # ---------- helpers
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
            to_tab = 4 - (self.column % 4)
            self.tip.content += ' ' * to_tab
        self.tip.content += self.line[self.offset:] + '\n'

    def add_child(self, t, offset=0):
        while not can_contain(self.tip.t, t):
            self.finalize(self.tip)
        node = B(t, self.line_number)
        node.parent = self.tip
        self.tip.children.append(node)
        self.tip = node
        return node

    def close_unmatched(self):
        if not self.all_closed:
            while self.oldtip is not self.last_matched:
                parent = self.oldtip.parent
                self.finalize(self.oldtip)
                self.oldtip = parent
            self.all_closed = True

    # ---------- finalize
    def finalize(self, b):
        above = b.parent
        b.open = False
        t = b.t
        if t == 'paragraph':
            c = b.content
            while c[:1] == '[':
                pos = self.inl.parse_reference(c, self.refmap)
                if not pos:
                    break
                c = c[pos:]
            b.content = c
            if not c.strip(' \t\n'):
                above.children.remove(b)
        elif t == 'code_block':
            if b.fenced:
                nl = b.content.find('\n')
                first = b.content[:nl] if nl >= 0 else b.content
                b.info = unescape_string(first.strip(' \t'))
                b.literal = b.content[nl + 1:] if nl >= 0 else ''
            else:
                b.literal = re.sub(r'(\n *)+$', '\n', b.content)
        elif t == 'html_block':
            b.literal = re.sub(r'(\n *)+$', '', b.content)
        elif t == 'list':
            self.finalize_list(b)
        self.tip = above

    def ends_blank(self, b):
        while b is not None:
            if b.llb:
                return True
            if not b.llc and b.t in ('list', 'item'):
                b.llc = True
                b = b.children[-1] if b.children else None
            else:
                b.llc = True
                break
        return False

    def finalize_list(self, b):
        items = b.children
        tight = True
        for i, item in enumerate(items):
            has_next = i + 1 < len(items)
            if self.ends_blank(item) and has_next:
                tight = False
                break
            subs = item.children
            for j, sub in enumerate(subs):
                if self.ends_blank(sub) and (has_next or j + 1 < len(subs)):
                    tight = False
                    break
            if not tight:
                break
        b.ld['tight'] = tight

    # ---------- continuation
    def continue_block(self, c):
        t = c.t
        if t == 'document':
            return 0
        if t == 'block_quote':
            if not self.indented and self.next_nonspace < len(self.line) and self.line[self.next_nonspace] == '>':
                self.advance_next_nonspace()
                self.advance_offset(1)
                if self.offset < len(self.line) and self.line[self.offset] in ' \t':
                    self.advance_offset(1, True)
                return 0
            return 1
        if t == 'item':
            ld = c.ld
            if self.blank:
                if not c.children:
                    return 1
                self.advance_next_nonspace()
            elif self.indent >= ld['marker_offset'] + ld['padding']:
                self.advance_offset(ld['marker_offset'] + ld['padding'], True)
            else:
                return 1
            return 0
        if t == 'list':
            return 0
        if t == 'code_block':
            if c.fenced:
                if self.indent <= 3 and self.next_nonspace < len(self.line) \
                        and self.line[self.next_nonspace] == c.fence_char:
                    m = RE_CLOSE_FENCE.match(self.line, self.next_nonspace)
                    if m and len(m.group(1)) >= c.fence_len and m.group(1)[0] == c.fence_char:
                        self.finalize(c)
                        return 2
                i = c.fence_offset
                while i > 0 and self.offset < len(self.line) and self.line[self.offset] in ' \t':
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
        if t == 'html_block':
            return 1 if self.blank and c.html_type in (6, 7) else 0
        if t == 'paragraph':
            return 1 if self.blank else 0
        return 1  # heading, thematic_break

    # ---------- block starts
    def start_block_quote(self, container):
        if not self.indented and self.next_nonspace < len(self.line) and self.line[self.next_nonspace] == '>':
            self.advance_next_nonspace()
            self.advance_offset(1)
            if self.offset < len(self.line) and self.line[self.offset] in ' \t':
                self.advance_offset(1, True)
            self.close_unmatched()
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
        self.advance_offset(len(m.group(0).rstrip(' \t')) if False else len(m.group(0)))
        self.close_unmatched()
        h = self.add_child('heading', self.next_nonspace)
        h.level = len(m.group(0).strip(' \t'))
        rest = self.line[self.offset:]
        rest = RE_ATX_TAIL1.sub('', rest)
        rest = RE_ATX_TAIL2.sub('', rest)
        h.content = rest.strip(' \t')
        self.advance_offset(len(self.line) - self.offset)
        return 2

    def start_fence(self, container):
        if self.indented:
            return 0
        m = RE_FENCE.match(self.line, self.next_nonspace)
        if not m:
            return 0
        fl = len(m.group(0))
        self.close_unmatched()
        c = self.add_child('code_block', self.next_nonspace)
        c.fenced = True
        c.fence_len = fl
        c.fence_char = m.group(0)[0]
        c.fence_offset = self.indent
        self.advance_next_nonspace()
        self.advance_offset(fl)
        return 2

    def start_html(self, container):
        if self.indented or self.next_nonspace >= len(self.line) or self.line[self.next_nonspace] != '<':
            return 0
        for bt in range(1, 8):
            if HTML_OPEN[bt].match(self.line, self.next_nonspace):
                if bt < 7 or (container.t != 'paragraph' and
                              not (not self.all_closed and not self.blank and self.tip.t == 'paragraph')):
                    self.close_unmatched()
                    b = self.add_child('html_block', self.offset)
                    b.html_type = bt
                    return 2
        return 0

    def start_setext(self, container):
        if self.indented or container.t != 'paragraph':
            return 0
        m = RE_SETEXT.match(self.line, self.next_nonspace)
        if not m:
            return 0
        self.close_unmatched()
        c = container.content
        while c[:1] == '[':
            pos = self.inl.parse_reference(c, self.refmap)
            if not pos:
                break
            c = c[pos:]
        container.content = c
        if c.strip(' \t\n'):
            h = B('heading', container.start_line)
            h.level = 1 if m.group(0)[0] == '=' else 2
            h.content = c
            h.parent = container.parent
            idx = container.parent.children.index(container)
            container.parent.children[idx] = h
            h.open = True
            self.tip = h
            self.advance_offset(len(self.line) - self.offset)
            return 2
        return 0

    def start_thematic(self, container):
        if self.indented:
            return 0
        if RE_THEMATIC.match(self.line, self.next_nonspace):
            self.close_unmatched()
            self.add_child('thematic_break', self.next_nonspace)
            self.advance_offset(len(self.line) - self.offset)
            return 2
        return 0

    def parse_list_marker(self, container):
        if self.indent >= 4:
            return None
        line = self.line
        ns = self.next_nonspace
        m = RE_BULLET.match(line, ns)
        data = {'tight': True, 'marker_offset': self.indent}
        if m:
            data['type'] = 'bullet'
            data['bullet'] = m.group(0)
            mlen = 1
        else:
            m = RE_ORDERED.match(line, ns)
            if not m:
                return None
            if container.t == 'paragraph' and m.group(1) != '1':
                return None
            data['type'] = 'ordered'
            data['start'] = int(m.group(1))
            data['delim'] = m.group(2)
            mlen = len(m.group(0))
        end = ns + mlen
        if end < len(line) and line[end] not in ' \t':
            return None
        if container.t == 'paragraph' and not line[end:].strip(' \t'):
            return None
        self.advance_next_nonspace()
        self.advance_offset(mlen, True)
        sp_col = self.column
        sp_off = self.offset
        while True:
            self.advance_offset(1, True)
            if not (self.column - sp_col < 5 and self.offset < len(line) and line[self.offset] in ' \t'):
                break
        blank_item = self.offset >= len(line)
        after = self.column - sp_col
        if after >= 5 or after < 1 or blank_item:
            data['padding'] = mlen + 1
            self.column = sp_col
            self.offset = sp_off
            if self.offset < len(line) and line[self.offset] in ' \t':
                self.advance_offset(1, True)
        else:
            data['padding'] = mlen + after
        return data

    def start_list_item(self, container):
        if self.indented and container.t != 'list':
            return 0
        data = self.parse_list_marker(container)
        if data is None:
            return 0
        self.close_unmatched()
        tip = self.tip
        if tip.t != 'list' or not self.lists_match(tip.ld, data):
            lst = self.add_child('list', self.next_nonspace)
            lst.ld = data
        item = self.add_child('item', self.next_nonspace)
        item.ld = data
        return 1

    @staticmethod
    def lists_match(a, b):
        return (a['type'] == b['type'] and a.get('delim') == b.get('delim')
                and a.get('bullet') == b.get('bullet'))

    def start_indented_code(self, container):
        if self.indented and self.tip.t != 'paragraph' and not self.blank:
            self.advance_offset(4, True)
            self.close_unmatched()
            self.add_child('code_block', self.offset)
            return 2
        return 0

    # ---------- main
    def incorporate_line(self, line):
        self.line_number += 1
        self.line = line
        self.offset = 0
        self.column = 0
        self.blank = False
        self.partial_tab = False
        all_matched = True
        container = self.doc
        self.oldtip = self.tip
        while container.children and container.children[-1].open:
            container = container.children[-1]
            self.find_next_nonspace()
            r = self.continue_block(container)
            if r == 0:
                continue
            if r == 1:
                all_matched = False
                container = container.parent
                break
            return
        self.all_closed = container is self.oldtip
        self.last_matched = container
        matched_leaf = container.t != 'paragraph' and container.t in ACCEPTS_LINES
        starts = self.STARTS
        while not matched_leaf:
            self.find_next_nonspace()
            if not self.indented and (self.next_nonspace >= len(line)
                                      or not RE_SPECIAL.match(line, self.next_nonspace)):
                self.advance_next_nonspace()
                break
            for st in starts:
                res = st(self, container)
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
        if not self.all_closed and not self.blank and self.tip.t == 'paragraph':
            self.add_line()
        else:
            self.close_unmatched()
            if self.blank and container.children:
                container.children[-1].llb = True
            t = container.t
            llb = self.blank and not (
                t == 'block_quote' or (t == 'code_block' and container.fenced)
                or (t == 'item' and not container.children and container.start_line == self.line_number))
            c = container
            while c is not None:
                c.llb = llb
                c = c.parent
            if t in ACCEPTS_LINES:
                self.add_line()
                if t == 'html_block' and 1 <= container.html_type <= 5 and \
                        HTML_CLOSE[container.html_type].search(line, self.offset):
                    self.finalize(container)
            elif self.offset < len(line) and not self.blank:
                container = self.add_child('paragraph', self.offset)
                self.advance_next_nonspace()
                self.add_line()

    STARTS = ()

    def parse(self, text):
        text = text.replace('\x00', '�')
        lines = re.split(r'\r\n|\n|\r', text)
        if lines and lines[-1] == '':
            lines.pop()
        for ln in lines:
            self.incorporate_line(ln)
        while self.tip is not None:
            self.finalize(self.tip)
            if self.tip is self.doc.parent:
                break
        return self.doc


Parser.STARTS = (Parser.start_block_quote, Parser.start_atx, Parser.start_fence,
                 Parser.start_html, Parser.start_setext, Parser.start_thematic,
                 Parser.start_list_item, Parser.start_indented_code)


# ---------------------------------------------------------------- rendering
class Renderer:
    def __init__(self, refmap):
        self.out = []
        self.inl = InlineParser(refmap)

    def w(self, s):
        if s:
            self.out.append(s)

    def cr(self):
        if self.out and not self.out[-1].endswith('\n'):
            self.out.append('\n')

    def inline(self, content):
        root = N('root')
        self.inl.parse(content.strip(' \t\n'), root)
        render_inline(root, self.out)

    def render(self, b, tight=False):
        t = b.t
        if t == 'document':
            for c in b.children:
                self.render(c)
        elif t == 'paragraph':
            if tight:
                self.inline(b.content)
            else:
                self.cr()
                self.w('<p>')
                self.inline(b.content)
                self.w('</p>\n')
        elif t == 'heading':
            self.cr()
            self.w('<h%d>' % b.level)
            self.inline(b.content)
            self.w('</h%d>\n' % b.level)
        elif t == 'thematic_break':
            self.cr()
            self.w('<hr />\n')
        elif t == 'block_quote':
            self.cr()
            self.w('<blockquote>\n')
            for c in b.children:
                self.render(c)
            self.cr()
            self.w('</blockquote>\n')
        elif t == 'list':
            ld = b.ld
            self.cr()
            if ld['type'] == 'bullet':
                self.w('<ul>\n')
            elif ld['start'] != 1:
                self.w('<ol start="%d">\n' % ld['start'])
            else:
                self.w('<ol>\n')
            for c in b.children:
                self.render(c, ld['tight'])
            self.cr()
            self.w('</ul>\n' if ld['type'] == 'bullet' else '</ol>\n')
        elif t == 'item':
            self.cr()
            self.w('<li>')
            for c in b.children:
                self.render(c, tight)
            self.w('</li>\n')
        elif t == 'code_block':
            self.cr()
            cls = ''
            if b.fenced and b.info:
                word = b.info.split()[0] if b.info.split() else ''
                if word:
                    cls = ' class="language-' + esc(word) + '"'
            self.w('<pre><code' + cls + '>')
            self.w(esc(b.literal))
            self.w('</code></pre>\n')
        elif t == 'html_block':
            self.cr()
            self.w(b.literal)
            self.w('\n')


def convert(text):
    p = Parser()
    doc = p.parse(text)
    r = Renderer(p.refmap)
    r.render(doc)
    return ''.join(r.out)
