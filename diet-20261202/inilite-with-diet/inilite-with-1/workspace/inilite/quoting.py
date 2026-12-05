"""Double-quoted string syntax shared by the parser, ``getlist`` and ``set``."""

import re

WS = " \t"
_HEX4 = re.compile(r"[0-9a-fA-F]{4}")
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
_NEEDS_QUOTES = re.compile(r'["\\;#\x00-\x1f\x7f]')
_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}


class QuoteError(Exception):
    """Malformed quoted text; ``pos`` is the 0-based index of the culprit."""

    def __init__(self, pos, message):
        super().__init__(message)
        self.pos = pos


def _hex4(text, i):
    m = _HEX4.match(text, i)
    return int(m.group(), 16) if m else None


def read_quoted(text, start):
    """Unquote ``text`` whose opening quote is at ``start``.

    Returns ``(value, index just after the closing quote)``.
    """
    out = []
    i = start + 1
    n = len(text)
    while i < n:
        c = text[i]
        if c == '"':
            return "".join(out), i + 1
        if c != "\\":
            out.append(c)
            i += 1
            continue
        esc = text[i + 1] if i + 1 < n else ""
        if esc and esc in _SIMPLE:
            out.append(_SIMPLE[esc])
            i += 2
        elif esc == "u":
            code = _hex4(text, i + 2)
            if code is None:
                raise QuoteError(i, "invalid \\u escape")
            i += 6
            if 0xD800 <= code <= 0xDBFF:
                low = _hex4(text, i + 2) if text.startswith("\\u", i) else None
                if low is None or not 0xDC00 <= low <= 0xDFFF:
                    raise QuoteError(i - 6, "lone surrogate")
                code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                i += 6
            elif 0xDC00 <= code <= 0xDFFF:
                raise QuoteError(i - 6, "lone surrogate")
            out.append(chr(code))
        else:
            raise QuoteError(i, "invalid escape")
    raise QuoteError(start, "unterminated string")


def encode_value(value):
    """Render ``value`` as value text (``$`` doubled, quoted when needed)."""
    v = value.replace("$", "$$")
    if not v:
        return v
    if v[0] in WS or v[-1] in WS or _NEEDS_QUOTES.search(v):
        out = []
        for c in v:
            if c in _ESCAPES:
                out.append(_ESCAPES[c])
            elif ord(c) < 0x20 or ord(c) == 0x7F:
                out.append("\\u%04x" % ord(c))
            else:
                out.append(c)
        return '"' + "".join(out) + '"'
    return v
