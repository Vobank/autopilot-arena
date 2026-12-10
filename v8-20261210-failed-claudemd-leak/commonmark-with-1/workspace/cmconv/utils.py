"""Shared helpers: escaping, entities, URL normalisation, label normalisation."""
import html.entities
import re

ESCAPABLE = frozenset('!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~')
ENTITY_RE = r'&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});'
_UNESCAPE_RE = re.compile(r'\\([!-/:-@\[-`{-~])|(' + ENTITY_RE + ')')


def decode_entity(text):
    """Decode ``&name;`` / ``&#N;`` / ``&#xH;``; return None if unknown."""
    body = text[1:-1]
    if body[0] == '#':
        n = int(body[2:], 16) if body[1] in 'xX' else int(body[1:])
        if n == 0 or n > 0x10FFFF or 0xD800 <= n <= 0xDFFF:
            return '\ufffd'
        return chr(n)
    return html.entities.html5.get(body + ';')


def _unescape_sub(m):
    if m.group(1) is not None:
        return m.group(1)
    d = decode_entity(m.group(2))
    return m.group(2) if d is None else d


def unescape_string(s):
    """Resolve backslash escapes and entity references in ``s``."""
    if '\\' not in s and '&' not in s:
        return s
    return _UNESCAPE_RE.sub(_unescape_sub, s)


def escape_html(s):
    """Escape ``& < > "`` for HTML output."""
    if '&' in s:
        s = s.replace('&', '&amp;')
    if '<' in s:
        s = s.replace('<', '&lt;')
    if '>' in s:
        s = s.replace('>', '&gt;')
    if '"' in s:
        s = s.replace('"', '&quot;')
    return s


_SAFE = frozenset(
    'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
    ";/?:@&=+$,-_.!~*'()#")
_HEX = frozenset('0123456789abcdefABCDEF')


def normalize_uri(uri):
    """Percent-encode unsafe characters of a URL, keeping valid ``%XX``."""
    out = []
    n = len(uri)
    i = 0
    while i < n:
        c = uri[i]
        if c in _SAFE:
            out.append(c)
        elif c == '%' and i + 2 < n + 0 and uri[i + 1] in _HEX and uri[i + 2] in _HEX:
            out.append(uri[i:i + 3])
            i += 3
            continue
        else:
            if 0xD800 <= ord(c) <= 0xDFFF:
                c = '\ufffd'
            out.append(''.join('%%%02X' % b for b in c.encode('utf-8')))
        i += 1
    return ''.join(out)


_WS_RUN = re.compile(r'[ \t\r\n]+')


def normalize_label(label):
    """Normalise a link label (without brackets) for reference matching."""
    return _WS_RUN.sub(' ', label.strip(' \t\r\n')).casefold()
