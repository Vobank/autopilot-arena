"""Inline parsing (code spans, emphasis, links, images, autolinks, raw HTML...)."""
import bisect
import re

from .common import (
    ESCAPABLE,
    Node,
    RE_ENTITY_FULL,
    decode_entity,
    is_punctuation,
    is_unicode_whitespace,
    normalize_label,
    normalize_uri,
    unescape_string,
)

_WS = r"[ \t\n\v\f\r]"
_TAGNAME = r"[A-Za-z][A-Za-z0-9-]*"
_ATTRNAME = r"[a-zA-Z_:][a-zA-Z0-9:._-]*"
_UNQUOTED = r"[^\"'=<>`\x00-\x20]+"
_ATTRVALUE = r"(?:" + _UNQUOTED + r"|'[^']*'|\"[^\"]*\")"
_ATTR = _WS + r"+" + _ATTRNAME + r"(?:" + _WS + r"*=" + _WS + r"*" + _ATTRVALUE + r")?"
OPENTAG = r"<" + _TAGNAME + r"(?:" + _ATTR + r")*" + _WS + r"*/?>"
CLOSETAG = r"</" + _TAGNAME + _WS + r"*>"

RE_HTML_TAG = re.compile(
    r"(?:" + OPENTAG + "|" + CLOSETAG + r"|<!--(?:>|->|[\s\S]*?-->)"
    r"|<\?[\s\S]*?\?>|<![A-Za-z][^>]*>|<!\[CDATA\[[\s\S]*?\]\]>)"
)
RE_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9.+-]{1,31}:[^<>\x00-\x20]*)>")
RE_EMAIL = re.compile(
    r"<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9]"
    r"(?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)>"
)
RE_TITLE = re.compile(
    r"\"(?:\\[\s\S]|[^\"\\])*\"|'(?:\\[\s\S]|[^'\\])*'|\((?:\\[\s\S]|[^()\\])*\)"
)
RE_LABEL = re.compile(r"\[(?:[^\\\[\]]|\\[\s\S]){0,1000}\]")
RE_SPNL = re.compile(r" *(?:\n *)?")
RE_EOL = re.compile(r" *(?:\n|$)")
RE_ENTITY_AT = re.compile(
    r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
)
RE_TICKS = re.compile(r"`+")
RE_MAIN = re.compile(r"[^\n`\[\]\\!<&*_]+")


class Delimiter:
    __slots__ = ("cc", "numdelims", "origdelims", "node", "previous", "next",
                 "can_open", "can_close")


class Bracket:
    __slots__ = ("node", "previous", "previous_delimiter", "index", "image",
                 "active", "bracket_after")


def parse_inlines(block, refmap):
    InlineParser(refmap).parse(block)


class InlineParser:
    def __init__(self, refmap, subject=""):
        self.refmap = refmap
        self.subject = subject
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        self._ticks = None

    # ------------------------------------------------------------ driver
    def parse(self, block):
        self.subject = block.string_content.strip(" \t\n")
        self.pos = 0
        self.delimiters = None
        self.brackets = None
        self._ticks = None
        while self.parse_inline(block):
            pass
        self.process_emphasis(None)

    def peek(self):
        if self.pos < len(self.subject):
            return self.subject[self.pos]
        return None

    def parse_inline(self, block):
        c = self.peek()
        if c is None:
            return False
        if c == "\n":
            self.parse_newline(block)
        elif c == "\\":
            self.parse_backslash(block)
        elif c == "`":
            self.parse_backticks(block)
        elif c == "*" or c == "_":
            self.handle_delim(c, block)
        elif c == "[":
            self.parse_open_bracket(block)
        elif c == "!":
            self.parse_bang(block)
        elif c == "]":
            self.parse_close_bracket(block)
        elif c == "<":
            if not (self.parse_autolink(block) or self.parse_html_tag(block)):
                self.pos += 1
                block.append_child(text("<"))
        elif c == "&":
            self.parse_entity(block)
        else:
            m = RE_MAIN.match(self.subject, self.pos)
            self.pos = m.end()
            block.append_child(text(m.group()))
        return True

    # --------------------------------------------------------- simple ones
    def parse_newline(self, block):
        self.pos += 1
        last = block.last_child
        if last is not None and last.type == "text" and last.literal.endswith(" "):
            hard = last.literal.endswith("  ")
            last.literal = last.literal.rstrip(" ")
            block.append_child(Node("linebreak" if hard else "softbreak"))
        else:
            block.append_child(Node("softbreak"))
        s = self.subject
        while self.pos < len(s) and s[self.pos] == " ":
            self.pos += 1

    def parse_backslash(self, block):
        s = self.subject
        self.pos += 1
        nxt = s[self.pos] if self.pos < len(s) else None
        if nxt == "\n":
            self.pos += 1
            block.append_child(Node("linebreak"))
            while self.pos < len(s) and s[self.pos] == " ":
                self.pos += 1
        elif nxt is not None and nxt in ESCAPABLE:
            self.pos += 1
            block.append_child(text(nxt))
        else:
            block.append_child(text("\\"))

    def _build_ticks(self):
        runs = {}
        for m in RE_TICKS.finditer(self.subject):
            runs.setdefault(len(m.group()), []).append(m.start())
        self._ticks = runs

    def parse_backticks(self, block):
        s = self.subject
        m = RE_TICKS.match(s, self.pos)
        n = len(m.group())
        after = m.end()
        if self._ticks is None:
            self._build_ticks()
        starts = self._ticks.get(n, [])
        i = bisect.bisect_left(starts, after)
        if i < len(starts):
            end = starts[i]
            contents = s[after:end].replace("\n", " ")
            if (len(contents) >= 2 and contents[0] == " " and contents[-1] == " "
                    and contents.strip(" ") != ""):
                contents = contents[1:-1]
            node = Node("code")
            node.literal = contents
            block.append_child(node)
            self.pos = end + n
        else:
            self.pos = after
            block.append_child(text(m.group()))

    def parse_entity(self, block):
        m = RE_ENTITY_AT.match(self.subject, self.pos)
        if m:
            self.pos = m.end()
            block.append_child(text(decode_entity(m.group())))
        else:
            self.pos += 1
            block.append_child(text("&"))

    def parse_autolink(self, block):
        s = self.subject
        m = RE_EMAIL.match(s, self.pos)
        if m:
            dest = m.group(1)
            node = Node("link")
            node.destination = normalize_uri("mailto:" + dest)
            node.title = None
            node.append_child(text(dest))
            block.append_child(node)
            self.pos = m.end()
            return True
        m = RE_AUTOLINK.match(s, self.pos)
        if m:
            dest = m.group(1)
            node = Node("link")
            node.destination = normalize_uri(dest)
            node.title = None
            node.append_child(text(dest))
            block.append_child(node)
            self.pos = m.end()
            return True
        return False

    def parse_html_tag(self, block):
        m = RE_HTML_TAG.match(self.subject, self.pos)
        if not m:
            return False
        node = Node("html_inline")
        node.literal = m.group()
        block.append_child(node)
        self.pos = m.end()
        return True

    # ------------------------------------------------------------ emphasis
    def handle_delim(self, cc, block):
        s = self.subject
        start = self.pos
        i = start
        while i < len(s) and s[i] == cc:
            i += 1
        num = i - start
        self.pos = i
        before = s[start - 1] if start > 0 else "\n"
        after = s[i] if i < len(s) else "\n"
        after_ws = is_unicode_whitespace(after)
        after_p = is_punctuation(after)
        before_ws = is_unicode_whitespace(before)
        before_p = is_punctuation(before)
        left = not after_ws and (not after_p or before_ws or before_p)
        right = not before_ws and (not before_p or after_ws or after_p)
        if cc == "_":
            can_open = left and (not right or before_p)
            can_close = right and (not left or after_p)
        else:
            can_open, can_close = left, right
        node = text(s[start:i])
        block.append_child(node)
        if can_open or can_close:
            d = Delimiter()
            d.cc = cc
            d.numdelims = d.origdelims = num
            d.node = node
            d.previous = self.delimiters
            d.next = None
            d.can_open = can_open
            d.can_close = can_close
            if d.previous is not None:
                d.previous.next = d
            self.delimiters = d

    def remove_delimiter(self, d):
        if d.previous is not None:
            d.previous.next = d.next
        if d.next is None:
            self.delimiters = d.previous
        else:
            d.next.previous = d.previous

    def process_emphasis(self, stack_bottom):
        bottoms = {}
        closer = self.delimiters
        while closer is not None and closer.previous is not stack_bottom:
            closer = closer.previous
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.cc, closer.can_open, closer.origdelims % 3)
            bottom = bottoms.get(key, stack_bottom)
            opener = closer.previous
            found = False
            while opener is not None and opener is not stack_bottom and opener is not bottom:
                odd = ((closer.can_open or opener.can_close)
                       and closer.origdelims % 3 != 0
                       and (opener.origdelims + closer.origdelims) % 3 == 0)
                if opener.cc == closer.cc and opener.can_open and not odd:
                    found = True
                    break
                opener = opener.previous
            old_closer = closer
            if found:
                use = 2 if (closer.numdelims >= 2 and opener.numdelims >= 2) else 1
                o_node = opener.node
                c_node = closer.node
                opener.numdelims -= use
                closer.numdelims -= use
                o_node.literal = o_node.literal[:-use]
                c_node.literal = c_node.literal[:-use]
                emph = Node("emph" if use == 1 else "strong")
                tmp = o_node.next
                while tmp is not None and tmp is not c_node:
                    nxt = tmp.next
                    emph.append_child(tmp)
                    tmp = nxt
                o_node.insert_after(emph)
                # remove delimiters between opener and closer
                d = closer.previous
                while d is not None and d is not opener:
                    prev = d.previous
                    self.remove_delimiter(d)
                    d = prev
                if opener.numdelims == 0:
                    o_node.unlink()
                    self.remove_delimiter(opener)
                if closer.numdelims == 0:
                    c_node.unlink()
                    nxt = closer.next
                    self.remove_delimiter(closer)
                    closer = nxt
            else:
                closer = closer.next
                bottoms[key] = old_closer.previous
                if not old_closer.can_open:
                    self.remove_delimiter(old_closer)
        while self.delimiters is not None and self.delimiters is not stack_bottom:
            self.remove_delimiter(self.delimiters)

    # ------------------------------------------------------ links / images
    def add_bracket(self, node, index, image):
        if self.brackets is not None:
            self.brackets.bracket_after = True
        b = Bracket()
        b.node = node
        b.previous = self.brackets
        b.previous_delimiter = self.delimiters
        b.index = index
        b.image = image
        b.active = True
        b.bracket_after = False
        self.brackets = b

    def parse_open_bracket(self, block):
        start = self.pos
        self.pos += 1
        node = text("[")
        block.append_child(node)
        self.add_bracket(node, start, False)

    def parse_bang(self, block):
        start = self.pos
        self.pos += 1
        if self.peek() == "[":
            self.pos += 1
            node = text("![")
            block.append_child(node)
            self.add_bracket(node, start + 1, True)
        else:
            block.append_child(text("!"))

    def spnl(self):
        self.pos = RE_SPNL.match(self.subject, self.pos).end()
        return True

    def parse_link_label(self):
        m = RE_LABEL.match(self.subject, self.pos)
        if not m:
            return 0
        return m.end() - m.start()

    def parse_link_title(self):
        m = RE_TITLE.match(self.subject, self.pos)
        if m:
            self.pos = m.end()
            return unescape_string(m.group()[1:-1])
        return None

    def parse_link_destination(self, allow_empty=True):
        s = self.subject
        n = len(s)
        if self.peek() == "<":
            i = self.pos + 1
            while i < n:
                c = s[i]
                if c == ">":
                    res = s[self.pos + 1:i]
                    self.pos = i + 1
                    return normalize_uri(unescape_string(res))
                if c == "\n" or c == "<":
                    return None
                if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
                    i += 2
                else:
                    i += 1
            return None
        start = i = self.pos
        depth = 0
        while i < n:
            c = s[i]
            if c == "\\" and i + 1 < n and s[i + 1] in ESCAPABLE:
                i += 2
                continue
            if c == "(":
                depth += 1
                if depth > 32:
                    return None
            elif c == ")":
                if depth == 0:
                    break
                depth -= 1
            elif c <= " " or c == "\x7f":
                break
            i += 1
        if i == start and not (allow_empty and i < n and s[i] == ")"):
            return None
        if depth != 0:
            return None
        self.pos = i
        return normalize_uri(unescape_string(s[start:i]))

    def parse_close_bracket(self, block):
        s = self.subject
        self.pos += 1
        startpos = self.pos
        opener = self.brackets
        if opener is None:
            block.append_child(text("]"))
            return
        if not opener.active:
            block.append_child(text("]"))
            self.brackets = opener.previous
            return
        is_image = opener.image
        savepos = self.pos
        matched = False
        dest = ""
        title = None
        if self.peek() == "(":
            self.pos += 1
            self.spnl()
            d = self.parse_link_destination()
            if d is not None:
                dest = d
                before = self.pos
                self.spnl()
                t = None
                if self.pos > before:
                    t = self.parse_link_title()
                    if t is None:
                        self.pos = before
                        self.spnl()
                self.spnl()
                if self.peek() == ")":
                    self.pos += 1
                    title = t
                    matched = True
            if not matched:
                self.pos = savepos
        if not matched:
            beforelabel = self.pos
            n = self.parse_link_label()
            reflabel = None
            if n > 2:
                reflabel = s[beforelabel:beforelabel + n]
                self.pos = beforelabel + n
            elif not opener.bracket_after:
                reflabel = s[opener.index:startpos]
            if n == 0:
                self.pos = savepos
            elif n <= 2:
                self.pos = beforelabel + n
            if reflabel:
                ref = self.refmap.get(normalize_label(reflabel))
                if ref is not None:
                    dest, title = ref
                    matched = True
        if matched:
            node = Node("image" if is_image else "link")
            node.destination = dest
            node.title = title
            tmp = opener.node.next
            while tmp is not None:
                nxt = tmp.next
                node.append_child(tmp)
                tmp = nxt
            block.append_child(node)
            self.process_emphasis(opener.previous_delimiter)
            self.brackets = opener.previous
            opener.node.unlink()
            if not is_image:
                o = self.brackets
                while o is not None:
                    if not o.image:
                        o.active = False
                    o = o.previous
        else:
            self.brackets = opener.previous
            self.pos = startpos
            block.append_child(text("]"))

    # ---------------------------------------------------- reference defs
    def parse_reference(self, s):
        """Parse a link reference definition at the start of s.
        Returns number of chars consumed (0 if none)."""
        self.subject = s
        self.pos = 0
        n = self.parse_link_label()
        if n == 0:
            return 0
        rawlabel = s[:n]
        self.pos = n
        if self.peek() != ":":
            return 0
        self.pos += 1
        self.spnl()
        dest = self.parse_link_destination(allow_empty=False)
        if dest is None:
            return 0
        beforetitle = self.pos
        self.spnl()
        title = None
        if self.pos != beforetitle:
            title = self.parse_link_title()
        if title is None:
            self.pos = beforetitle
        m = RE_EOL.match(s, self.pos)
        if m is None:
            if title is None:
                return 0
            title = None
            self.pos = beforetitle
            m = RE_EOL.match(s, self.pos)
            if m is None:
                return 0
        self.pos = m.end()
        norm = normalize_label(rawlabel)
        if norm == "":
            return 0
        if norm not in self.refmap:
            self.refmap[norm] = (dest, title)
        return self.pos


def text(s):
    node = Node("text")
    node.literal = s
    return node
