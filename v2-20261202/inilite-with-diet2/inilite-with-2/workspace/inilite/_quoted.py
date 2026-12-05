"""Shared scanner for double-quoted strings with backslash escapes."""

from string import hexdigits

_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}


class ScanError(Exception):
    """Raised with the index in the text that the error points at."""

    def __init__(self, message, index):
        super().__init__(message)
        self.message = message
        self.index = index


def _hex4(text, pos):
    chunk = text[pos:pos + 4]
    if len(chunk) == 4 and all(c in hexdigits for c in chunk):
        return int(chunk, 16)
    return None


def scan_quoted(text, start):
    """Scan the quoted string whose opening quote is ``text[start]``.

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
        nxt = text[i + 1:i + 2]
        if nxt and nxt in _SIMPLE:
            out.append(_SIMPLE[nxt])
            i += 2
        elif nxt == "u":
            cp = _hex4(text, i + 2)
            if cp is None:
                raise ScanError("invalid unicode escape", i)
            if 0xD800 <= cp < 0xDC00:
                low = _hex4(text, i + 8) if text[i + 6:i + 8] == "\\u" else None
                if low is None or not 0xDC00 <= low < 0xE000:
                    raise ScanError("lone surrogate escape", i)
                out.append(chr(0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00)))
                i += 12
            elif 0xDC00 <= cp < 0xE000:
                raise ScanError("lone surrogate escape", i)
            else:
                out.append(chr(cp))
                i += 6
        else:
            raise ScanError("invalid escape sequence", i)
    raise ScanError("unterminated quoted string", start)
