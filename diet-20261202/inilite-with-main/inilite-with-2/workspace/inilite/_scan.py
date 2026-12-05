"""Low-level text scanning shared by the parser and the list getter."""

import re

WS = " \t"
_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
_HEX4 = re.compile(r"[0-9a-fA-F]{4}")


class ScanError(Exception):
    """A quoted string is malformed; ``index`` is where to blame."""

    def __init__(self, message, index):
        super().__init__(message)
        self.message = message
        self.index = index


def _read_u(text, i):
    """Code unit of the ``\\uXXXX`` escape whose backslash is at ``i``."""
    m = _HEX4.fullmatch(text, i + 2, i + 6)
    if not m:
        raise ScanError("invalid \\u escape", i)
    return int(m.group(), 16)


def scan_quoted(text, start):
    """Scan the quoted string opening at ``text[start]``.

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
        if nxt in _SIMPLE_ESCAPES:
            out.append(_SIMPLE_ESCAPES[nxt])
            i += 2
        elif nxt == "u":
            unit = _read_u(text, i)
            i += 6
            if 0xD800 <= unit <= 0xDBFF:
                if text[i:i + 2] != "\\u":
                    raise ScanError("lone surrogate", i - 6)
                low = _read_u(text, i)
                if not 0xDC00 <= low <= 0xDFFF:
                    raise ScanError("lone surrogate", i - 6)
                i += 6
                unit = 0x10000 + ((unit - 0xD800) << 10) + (low - 0xDC00)
            elif 0xDC00 <= unit <= 0xDFFF:
                raise ScanError("lone surrogate", i - 6)
            out.append(chr(unit))
        else:
            raise ScanError("invalid escape", i)
    raise ScanError("unterminated quoted string", start)
