"""Shared helpers: escaping, entities, reference normalisation, URL encoding."""

import html.entities
import re

ESCAPABLE = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"

_ENTITY = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
ENTITY_RE = re.compile(_ENTITY)
_UNESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])|(" + _ENTITY + ")")
_ESC_MAP = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}
_ESC_RE = re.compile(r'[&<>"]')


def escape_html(s):
    """Escape the four characters CommonMark escapes in text and attributes."""
    return _ESC_RE.sub(lambda m: _ESC_MAP[m.group(0)], s)


def decode_entity(ent):
    """Decode an entity string like '&amp;' or '&#35;'; unknown ones are returned as is."""
    if ent[1] == "#":
        body = ent[2:-1]
        try:
            code = int(body[1:], 16) if body[0] in "xX" else int(body)
        except ValueError:
            return ent
        if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            return "\ufffd"
        return chr(code)
    return html.entities.html5.get(ent[1:], ent)


def unescape_string(s):
    """Process backslash escapes and entity references in a string."""
    if "\\" not in s and "&" not in s:
        return s

    def repl(m):
        if m.group(1) is not None:
            return m.group(1)
        return decode_entity(m.group(2))

    return _UNESCAPE_RE.sub(repl, s)


def normalize_label(label):
    """Normalise a bracketed link label for reference matching."""
    s = label[1:-1]
    return " ".join(re.split(r"[ \t\r\n]+", s.strip(" \t\r\n"))).casefold()


_SAFE = set(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    ";/?:@&=+$,-_.!~*'()#"
)
_HEX = set("0123456789abcdefABCDEF")


def encode_url(url):
    """Percent-encode a URL the way CommonMark reference renderers do."""
    out = []
    n = len(url)
    i = 0
    while i < n:
        c = url[i]
        if c in _SAFE:
            out.append(c)
        elif c == "%" and i + 2 < n + 0 and url[i + 1] in _HEX and url[i + 2] in _HEX:
            out.append(c)
        else:
            out.append("".join("%%%02X" % b for b in c.encode("utf-8", "replace")))
        i += 1
    return "".join(out)
