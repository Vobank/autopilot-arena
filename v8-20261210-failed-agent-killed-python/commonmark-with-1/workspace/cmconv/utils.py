"""String helpers: escaping, entity decoding, URL normalisation."""

import re
import unicodedata
from html.entities import html5

_ESCAPABLE = r"!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~"
_ENTITY = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
_UNESCAPE_RE = re.compile(r"\\([" + _ESCAPABLE + r"])|(" + _ENTITY + ")")
_ESCAPE_HTML_RE = re.compile(r'[&<>"]')
_ESCAPE_MAP = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}
_WS_RE = re.compile(r"[ \t\r\n]+")
_URI_SAFE = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    ";/?:@&=+$,-_.!~*'()#"
)
_HEX = frozenset("0123456789abcdefABCDEF")


def decode_entity(ent):
    """Decode an entity string like '&amp;' (returns it unchanged if unknown)."""
    body = ent[1:-1]
    if body[0] == "#":
        try:
            if body[1] in "xX":
                cp = int(body[2:], 16)
            else:
                cp = int(body[1:])
        except ValueError:
            return ent
        if cp == 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
            return "\ufffd"
        return chr(cp)
    return html5.get(body + ";", ent)


def _unescape_repl(m):
    if m.group(1) is not None:
        return m.group(1)
    return decode_entity(m.group(2))


def unescape_string(s):
    """Process backslash escapes and entity references."""
    if "\\" not in s and "&" not in s:
        return s
    return _UNESCAPE_RE.sub(_unescape_repl, s)


def escape_html(s):
    """Escape &, <, > and " for HTML output."""
    return _ESCAPE_HTML_RE.sub(lambda m: _ESCAPE_MAP[m.group(0)], s)


def normalize_uri(uri):
    """Percent-encode characters not allowed in a URL, keeping existing %XX."""
    out = []
    n = len(uri)
    for i, ch in enumerate(uri):
        if ch in _URI_SAFE:
            out.append(ch)
        elif ch == "%" and i + 2 < n and uri[i + 1] in _HEX and uri[i + 2] in _HEX:
            out.append(ch)
        else:
            for b in ch.encode("utf-8", "replace"):
                out.append("%%%02X" % b)
    return "".join(out)


def normalize_reference(label):
    """Normalise a link label (including brackets) for matching."""
    return _WS_RE.sub(" ", label[1:-1].strip(" \t\r\n")).casefold()


def is_unicode_punct(ch):
    return unicodedata.category(ch)[0] in "PS"


def is_unicode_space(ch):
    return ch in "\t\n\f\r" or unicodedata.category(ch) == "Zs"
