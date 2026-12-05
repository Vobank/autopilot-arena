"""Shared handling of double-quoted strings and value encoding."""

import re

WS = " \t"
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
_HEX = frozenset("0123456789abcdefABCDEF")


class QuoteError(Exception):
    """Bad quoted string; ``index`` is the 0-based offending position."""

    def __init__(self, index, message):
        super().__init__(message)
        self.index = index
        self.message = message


def _hex4(s, k):
    seg = s[k:k + 4]
    if len(seg) == 4 and all(c in _HEX for c in seg):
        return int(seg, 16)
    return None


def read_quoted(s, i):
    """Decode the quoted string whose opening quote is ``s[i]``.

    Returns ``(value, index just past the closing quote)``.
    """
    out = []
    j = i + 1
    while j < len(s):
        c = s[j]
        if c == '"':
            return "".join(out), j + 1
        if c != "\\":
            out.append(c)
            j += 1
            continue
        e = s[j + 1:j + 2]
        if e and e in _SIMPLE:
            out.append(_SIMPLE[e])
            j += 2
        elif e == "u":
            cp = _hex4(s, j + 2)
            if cp is None:
                raise QuoteError(j, "invalid \\u escape")
            if 0xD800 <= cp <= 0xDBFF:
                low = _hex4(s, j + 8) if s[j + 6:j + 8] == "\\u" else None
                if low is None or not 0xDC00 <= low <= 0xDFFF:
                    raise QuoteError(j, "lone surrogate")
                out.append(chr(0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00)))
                j += 12
            elif 0xDC00 <= cp <= 0xDFFF:
                raise QuoteError(j, "lone surrogate")
            else:
                out.append(chr(cp))
                j += 6
        else:
            raise QuoteError(j, "invalid escape")
    raise QuoteError(i, "unterminated string")


_NEEDS_QUOTES = re.compile('[\\x00-\\x1f\\x7f"\\\\;#]')


def encode_value(value):
    """Render ``value`` as the text after ``=`` (``$`` doubled, quoted if needed)."""
    v = value.replace("$", "$$")
    if not (v and (v[0] in WS or v[-1] in WS or _NEEDS_QUOTES.search(v))):
        return v
    out = []
    for c in v:
        if c in ('"', "\\"):
            out.append("\\" + c)
        elif c == "\n":
            out.append("\\n")
        elif c == "\t":
            out.append("\\t")
        elif c == "\r":
            out.append("\\r")
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append("\\u%04x" % ord(c))
        else:
            out.append(c)
    return '"' + "".join(out) + '"'
