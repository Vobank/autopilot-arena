"""Shared helpers for double-quoted strings."""

WS = " \t"
_HEX = frozenset("0123456789abcdefABCDEF")
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}


class QuoteError(Exception):
    """Bad quoted string; ``index`` is the offending index in the text."""

    def __init__(self, index, message):
        super().__init__(message)
        self.index = index
        self.message = message


def _hex4(text, i):
    """Read ``\\uXXXX`` at ``text[i]``; return (code point, next index)."""
    digits = text[i + 2:i + 6]
    if len(digits) != 4 or not all(c in _HEX for c in digits):
        raise QuoteError(i, "invalid \\u escape")
    return int(digits, 16), i + 6


def read_quoted(text, start):
    """Unquote the string whose opening quote is ``text[start]``.

    Returns (value, index just after the closing quote).
    """
    out = []
    i, n = start + 1, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            return "".join(out), i + 1
        if c != "\\":
            out.append(c)
            i += 1
            continue
        e = text[i + 1:i + 2]
        if e and e in _SIMPLE:
            out.append(_SIMPLE[e])
            i += 2
        elif e == "u":
            cp, nxt = _hex4(text, i)
            if 0xD800 <= cp < 0xDC00:
                if text[nxt:nxt + 2] != "\\u":
                    raise QuoteError(i, "lone surrogate")
                low, nxt = _hex4(text, nxt)
                if not 0xDC00 <= low < 0xE000:
                    raise QuoteError(i, "lone surrogate")
                cp = 0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00)
            elif 0xDC00 <= cp < 0xE000:
                raise QuoteError(i, "lone surrogate")
            out.append(chr(cp))
            i = nxt
        else:
            raise QuoteError(i, "invalid escape")
    raise QuoteError(start, "unterminated quoted string")


def quote(value):
    """Double-quote ``value`` using the escapes the reader understands."""
    out = ['"']
    for c in value:
        if c == "\\":
            out.append("\\\\")
        elif c == '"':
            out.append('\\"')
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
    out.append('"')
    return "".join(out)
