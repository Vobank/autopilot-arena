"""Helpers: escaping, entity decoding, URL normalisation, label normalisation."""
import re
from html.entities import html5

ASCII_PUNCT = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
_ESC_RE = re.compile(r'[&<>"]')
_ESC_MAP = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}

ENTITY_PATTERN = r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});"
_UNESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])|(" + ENTITY_PATTERN + ")")


def escape_html(s):
    return _ESC_RE.sub(lambda m: _ESC_MAP[m.group()], s)


def decode_entity(ent):
    """Decode an entity string like '&amp;'; returns it unchanged if unknown."""
    body = ent[1:-1]
    if body[0] == "#":
        try:
            n = int(body[2:], 16) if body[1] in "xX" else int(body[1:])
        except ValueError:
            return ent
        if n == 0 or n > 0x10FFFF or 0xD800 <= n <= 0xDFFF:
            return "\ufffd"
        return chr(n)
    return html5.get(body + ";", ent)


def unescape_string(s):
    """Process backslash escapes and entities."""
    if "\\" not in s and "&" not in s:
        return s

    def rep(m):
        if m.group(1):
            return m.group(1)
        return decode_entity(m.group(2))

    return _UNESCAPE_RE.sub(rep, s)


_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
            ";/?:@&=+$,-_.!~*'()#")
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
            out.append("".join("%%%02X" % b for b in c.encode("utf-8", "surrogatepass")))
        i += 1
    return "".join(out)


_WS_RE = re.compile(r"[ \t\r\n]+")


def normalize_label(label):
    return _WS_RE.sub(" ", label.strip(" \t\r\n")).casefold()
