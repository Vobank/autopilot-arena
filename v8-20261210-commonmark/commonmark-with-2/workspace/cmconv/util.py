"""Shared helpers: escaping, entities, URL normalisation, label normalisation."""

import re
from html.entities import html5 as _HTML5

_ENTITY_PAT = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
ENTITY_RE = re.compile(_ENTITY_PAT)
_UNESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])|(" + _ENTITY_PAT + ")")
_ESC_RE = re.compile(r'[&<>"]')
_ESC_MAP = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}
_URI_RE = re.compile(
    r"(%[0-9A-Fa-f]{2}|[A-Za-z0-9;/?:@&=+$,\-_.!~*'()#]+)|(.)", re.DOTALL
)
_WS_RE = re.compile(r"[ \t\r\n]+")

ASCII_PUNCT = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")


def decode_entity(ent):
    """Decode one entity string such as ``&amp;``; unknown ones are returned as is."""
    body = ent[1:-1]
    if body[0] == "#":
        try:
            cp = int(body[2:], 16) if body[1] in "xX" else int(body[1:])
        except ValueError:
            return ent
        if cp == 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
            return "\ufffd"
        return chr(cp)
    return _HTML5.get(body + ";", ent)


def unescape_string(s):
    """Resolve backslash escapes and entity references in ``s``."""
    if "\\" not in s and "&" not in s:
        return s

    def repl(m):
        if m.group(1) is not None:
            return m.group(1)
        return decode_entity(m.group(2))

    return _UNESCAPE_RE.sub(repl, s)


def escape_html(s):
    """Escape ``& < > "`` for HTML output."""
    if not _ESC_RE.search(s):
        return s
    return _ESC_RE.sub(lambda m: _ESC_MAP[m.group(0)], s)


def normalize_uri(uri):
    """Percent-encode characters that are unsafe in a URL, keeping valid escapes."""

    def repl(m):
        if m.group(1) is not None:
            return m.group(1)
        return "".join("%%%02X" % b for b in m.group(2).encode("utf-8", "replace"))

    return _URI_RE.sub(repl, uri)


def normalize_label(label):
    """Normalise a link label: trim, collapse whitespace, Unicode case fold."""
    return _WS_RE.sub(" ", label.strip(" \t\r\n")).casefold()
