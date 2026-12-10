"""String helpers: escaping, entity decoding, URI and label normalisation."""

import re
import unicodedata
from html.entities import html5

ESCAPABLE = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
_ESC_RE = r"\\[!-/:-@\[-`{-~]"
_ENTITY_RE = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
ENTITY_RE = re.compile(_ENTITY_RE)
_UNESCAPE_RE = re.compile(_ESC_RE + "|" + _ENTITY_RE)


def decode_entity(text):
    """Decode one entity reference ('&amp;'); return it unchanged if unknown."""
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
    s = m.group(0)
    if s[0] == "\\":
        return s[1]
    return decode_entity(s)


def unescape_string(s):
    """Process backslash escapes and entity references in `s`."""
    if "\\" not in s and "&" not in s:
        return s
    return _UNESCAPE_RE.sub(_unescape_repl, s)


_ESCAPE_HTML = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}
_ESCAPE_HTML_RE = re.compile(r'[&<>"]')


def escape_html(s):
    """Escape the four HTML-significant characters."""
    if not _ESCAPE_HTML_RE.search(s):
        return s
    return _ESCAPE_HTML_RE.sub(lambda m: _ESCAPE_HTML[m.group(0)], s)


_URI_SAFE = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    ";/?:@&=+$,-_.!~*'()#"
)
_HEX = frozenset("0123456789abcdefABCDEF")


def normalize_uri(uri):
    """Percent-encode characters not allowed in a URL, keeping valid %XX."""
    out = []
    n = len(uri)
    i = 0
    while i < n:
        c = uri[i]
        if c == "%" and i + 2 < n and uri[i + 1] in _HEX and uri[i + 2] in _HEX:
            out.append(uri[i:i + 3])
            i += 3
            continue
        if c in _URI_SAFE:
            out.append(c)
        else:
            try:
                data = c.encode("utf-8")
            except UnicodeEncodeError:
                data = "\ufffd".encode("utf-8")
            out.append("".join("%%%02X" % b for b in data))
        i += 1
    return "".join(out)


_WS_RUN = re.compile(r"[ \t\r\n]+")


def normalize_reference(label):
    """Normalise a link label for case-insensitive matching."""
    return _WS_RUN.sub(" ", label.strip(" \t\r\n")).casefold()


def is_unicode_whitespace(c):
    return c in "\t\n\f\r" or unicodedata.category(c) == "Zs"


def is_punctuation(c):
    if c in ESCAPABLE:
        return True
    return unicodedata.category(c)[0] in "PS"
