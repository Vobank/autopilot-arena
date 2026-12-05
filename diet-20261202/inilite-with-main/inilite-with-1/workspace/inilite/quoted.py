"""Quoted-string reading and writing, shared by the parser and ``getlist``."""

WS = " \t"
_HEX = frozenset("0123456789abcdefABCDEF")
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}


class QuoteError(Exception):
    """``index`` is where the problem is: the backslash or the opening quote."""

    def __init__(self, index, message):
        super().__init__(message)
        self.index = index


def _hex4(text, i):
    """Code unit of the ``\\uXXXX`` escape whose backslash is at ``i``, else None."""
    digits = text[i + 2:i + 6]
    if text[i + 1:i + 2] == "u" and len(digits) == 4 and _HEX.issuperset(digits):
        return int(digits, 16)
    return None


def read_quoted(text, start):
    """Read the string whose opening quote is ``text[start]``.

    Returns ``(value, index_after_closing_quote)``.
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
        e = text[i + 1:i + 2]
        if e and e in _SIMPLE:
            out.append(_SIMPLE[e])
            i += 2
        elif e == "u":
            unit = _hex4(text, i)
            if unit is None:
                raise QuoteError(i, "invalid \\u escape")
            if 0xD800 <= unit < 0xDC00:
                low = _hex4(text, i + 6) if text[i + 6:i + 8] == "\\u" else None
                if low is None or not 0xDC00 <= low < 0xE000:
                    raise QuoteError(i, "lone surrogate")
                out.append(chr(0x10000 + ((unit - 0xD800) << 10) + (low - 0xDC00)))
                i += 12
            elif 0xDC00 <= unit < 0xE000:
                raise QuoteError(i, "lone surrogate")
            else:
                out.append(chr(unit))
                i += 6
        else:
            raise QuoteError(i, "invalid escape")
    raise QuoteError(start, "unterminated quoted string")


def quote(value):
    """Escape ``value`` and wrap it in double quotes."""
    out = []
    for c in value:
        if c in '"\\':
            out.append("\\" + c)
        elif c == "\n":
            out.append("\\n")
        elif c == "\t":
            out.append("\\t")
        elif c == "\r":
            out.append("\\r")
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append(f"\\u{ord(c):04x}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'
