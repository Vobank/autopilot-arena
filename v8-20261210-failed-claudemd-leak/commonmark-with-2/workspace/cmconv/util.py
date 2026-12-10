"""Small helpers: escaping, entity decoding, URL normalisation."""
import re
from html.entities import html5

ASCII_PUNCT = '!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~'

_ESC_RE = re.compile(r'\\([!-/:-@\[-`{-~])|&(?:#[xX]([0-9a-fA-F]{1,6})|#([0-9]{1,7})|([A-Za-z][A-Za-z0-9]{1,31}));')
_XML_ESC = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}
_XML_RE = re.compile(r'[&<>"]')


def escape_html(s):
    """Escape the four characters CommonMark escapes in HTML output."""
    return _XML_RE.sub(lambda m: _XML_ESC[m.group(0)], s)


def decode_entity(m):
    """Decode an entity regex match (groups 2-4 of _ESC_RE style); return None if unknown."""
    hexnum, dec, name = m
    if name is not None:
        return html5.get(name + ';')
    code = int(hexnum, 16) if hexnum is not None else int(dec)
    if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        return '\ufffd'
    return chr(code)


def _repl(m):
    if m.group(1) is not None:
        return m.group(1)
    r = decode_entity((m.group(2), m.group(3), m.group(4)))
    return m.group(0) if r is None else r


def unescape_string(s):
    """Process backslash escapes and entity references in ``s``."""
    if '\\' not in s and '&' not in s:
        return s
    return _ESC_RE.sub(_repl, s)


def normalize_label(label):
    """Normalise a link label for matching: trim, collapse whitespace, case fold."""
    return ' '.join(label[1:-1].split()).casefold() if label[:1] == '[' else ' '.join(label.split()).casefold()


_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.!~*'();/?:@&=+$,#")
_HEX = set('0123456789abcdefABCDEF')


def normalize_uri(uri):
    """Percent-encode a URL the way CommonMark reference implementations do."""
    out = []
    n = len(uri)
    for i, ch in enumerate(uri):
        if ch in _SAFE:
            out.append(ch)
        elif ch == '%' and i + 2 < n + 0 and uri[i + 1] in _HEX and uri[i + 2] in _HEX:
            out.append(ch)
        else:
            out.extend('%%%02X' % b for b in ch.encode('utf-8', 'replace'))
    return ''.join(out)
