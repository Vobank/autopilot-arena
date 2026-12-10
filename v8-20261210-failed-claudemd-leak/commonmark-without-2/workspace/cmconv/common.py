"""Shared helpers: AST node, escaping, entity decoding, URL normalization."""
import re
import unicodedata
from html.entities import html5

ESCAPABLE = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")

_ENTITY = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
RE_ENTITY_FULL = re.compile(_ENTITY)
_RE_UNESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])|" + _ENTITY)


class Node:
    def __init__(self, type_):
        self.type = type_
        self.parent = None
        self.prev = None
        self.next = None
        self.first_child = None
        self.last_child = None
        self.literal = None
        self.string_content = ""
        self.open = True
        self.last_line_blank = False
        self.start_line = 0
        # type-specific
        self.list_data = None
        self.tight = True
        self.level = 0
        self.info = ""
        self.is_fenced = False
        self.fence_char = ""
        self.fence_length = 0
        self.fence_offset = 0
        self.html_block_type = 0
        self.destination = ""
        self.title = None

    def append_child(self, child):
        child.unlink()
        child.parent = self
        if self.last_child is not None:
            self.last_child.next = child
            child.prev = self.last_child
            self.last_child = child
        else:
            self.first_child = self.last_child = child

    def unlink(self):
        if self.prev is not None:
            self.prev.next = self.next
        elif self.parent is not None:
            self.parent.first_child = self.next
        if self.next is not None:
            self.next.prev = self.prev
        elif self.parent is not None:
            self.parent.last_child = self.prev
        self.parent = self.prev = self.next = None

    def insert_after(self, sibling):
        sibling.unlink()
        sibling.next = self.next
        if sibling.next is not None:
            sibling.next.prev = sibling
        sibling.prev = self
        self.next = sibling
        sibling.parent = self.parent
        if sibling.next is None and self.parent is not None:
            self.parent.last_child = sibling

    def children(self):
        c = self.first_child
        while c is not None:
            nxt = c.next
            yield c
            c = nxt


def is_unicode_whitespace(c):
    return c in " \t\n\r\f" or unicodedata.category(c) == "Zs"


def is_punctuation(c):
    if c in ESCAPABLE:
        return True
    return unicodedata.category(c)[0] in "PS"


def escape_html(s):
    if "&" in s:
        s = s.replace("&", "&amp;")
    if "<" in s:
        s = s.replace("<", "&lt;")
    if ">" in s:
        s = s.replace(">", "&gt;")
    if '"' in s:
        s = s.replace('"', "&quot;")
    return s


def decode_entity(text):
    """text is a full entity like '&amp;' or '&#35;'. Returns decoded or text."""
    body = text[1:-1]
    if body[0] == "#":
        try:
            if body[1] in "xX":
                cp = int(body[2:], 16)
            else:
                cp = int(body[1:])
        except ValueError:
            return text
        if cp == 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
            return "\ufffd"
        return chr(cp)
    return html5.get(body + ";", text)


def _unescape_repl(m):
    if m.group(1) is not None:
        return m.group(1)
    return decode_entity(m.group(0))


def unescape_string(s):
    if "\\" not in s and "&" not in s:
        return s
    return _RE_UNESCAPE.sub(_unescape_repl, s)


_SAFE = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    ";/?:@&=+$,-_.!~*'()#"
)
_HEX = set("0123456789abcdefABCDEF")


def normalize_uri(uri):
    out = []
    n = len(uri)
    i = 0
    while i < n:
        c = uri[i]
        if c in _SAFE:
            out.append(c)
        elif c == "%" and i + 2 < n + 0 and uri[i + 1] in _HEX and uri[i + 2] in _HEX:
            out.append(c)
        else:
            for b in c.encode("utf-8", "replace"):
                out.append("%%%02X" % b)
        i += 1
    return "".join(out)


_RE_WS = re.compile(r"[ \t\r\n]+")


def normalize_label(label):
    """label includes the surrounding brackets."""
    s = label[1:-1]
    s = _RE_WS.sub(" ", s.strip(" \t\r\n"))
    return s.casefold()
