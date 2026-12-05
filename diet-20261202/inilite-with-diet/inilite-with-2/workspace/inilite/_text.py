"""Low-level value syntax shared by the parser and the list getter."""

import re

WS = " \t"
_HEX = frozenset("0123456789abcdefABCDEF")
_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}

SECTION_RE = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class QuoteError(Exception):
    """Bad quoted string; ``index`` is an offset into the scanned text."""

    def __init__(self, message, index):
        super().__init__(message)
        self.message = message
        self.index = index


def _hex4(text, pos):
    digits = text[pos:pos + 4]
    if len(digits) == 4 and all(c in _HEX for c in digits):
        return int(digits, 16)
    return None


def read_quoted(text, start):
    """Read the quoted string whose opening quote is ``text[start]``.

    Returns ``(value, index just after the closing quote)``.
    """
    out = []
    j = start + 1
    n = len(text)
    while j < n:
        c = text[j]
        if c == '"':
            return "".join(out), j + 1
        if c != "\\":
            out.append(c)
            j += 1
            continue
        esc = text[j + 1] if j + 1 < n else ""
        if esc in _SIMPLE_ESCAPES:
            out.append(_SIMPLE_ESCAPES[esc])
            j += 2
        elif esc == "u":
            code = _hex4(text, j + 2)
            if code is None:
                raise QuoteError("invalid unicode escape", j)
            j += 6
            if 0xD800 <= code <= 0xDBFF:
                low = _hex4(text, j + 2) if text.startswith("\\u", j) else None
                if low is None or not 0xDC00 <= low <= 0xDFFF:
                    raise QuoteError("unpaired surrogate", j - 6)
                code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                j += 6
            elif 0xDC00 <= code <= 0xDFFF:
                raise QuoteError("unpaired surrogate", j - 6)
            out.append(chr(code))
        else:
            raise QuoteError("invalid escape sequence", j)
    raise QuoteError("unterminated quoted string", start)


def skip_ws(text, pos):
    while pos < len(text) and text[pos] in WS:
        pos += 1
    return pos


def read_unquoted(text, start):
    """Unquoted value text from ``start``: ends at a ;/# preceded by whitespace."""
    end = len(text)
    for j in range(start, len(text)):
        if text[j] in ";#" and text[j - 1] in WS:
            end = j
            break
    return text[start:end].rstrip(WS)


def split_list(text):
    """Split a list value into items (see ``Config.getlist``)."""
    items = []
    cur = []  # (char, quoted) pairs
    i = 0

    def flush():
        chars = cur[:]
        while chars and chars[0][0] in " \t\n" and not chars[0][1]:
            chars.pop(0)
        while chars and chars[-1][0] in " \t\n" and not chars[-1][1]:
            chars.pop()
        if chars or any(q for _, q in cur):
            items.append("".join(c for c, _ in chars))
        cur.clear()

    while i < len(text):
        c = text[i]
        if c == ",":
            flush()
            i += 1
        elif c == '"':
            try:
                value, i = read_quoted(text, i)
            except QuoteError as e:
                raise ValueError(e.message) from None
            cur.extend((ch, True) for ch in value)
            if not value:
                cur.append(("", True))  # marks a quoted empty item
        else:
            cur.append((c, False))
            i += 1
    flush()
    return items
