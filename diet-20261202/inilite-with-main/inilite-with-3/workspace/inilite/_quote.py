"""Quoted-string reading and writing shared by the parser, getlist and set."""

WS = " \t"
_HEX = frozenset("0123456789abcdefABCDEF")
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
_WRITE = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}


class QuoteError(Exception):
    """Bad quoted string; ``pos`` is the index to report."""

    def __init__(self, message, pos):
        super().__init__(message)
        self.message = message
        self.pos = pos


def _hex4(s, i):
    """Code unit of the ``\\uXXXX`` escape whose backslash is at ``i``, or None."""
    digits = s[i + 2:i + 6]
    if s[i + 1:i + 2] == "u" and len(digits) == 4 and _HEX.issuperset(digits):
        return int(digits, 16)
    return None


def read_quoted(s, start):
    """Read the quoted string opening at ``s[start]``.

    Returns ``(text, index just after the closing quote)``.
    """
    out = []
    i = start + 1
    n = len(s)
    while i < n:
        c = s[i]
        if c == '"':
            return "".join(out), i + 1
        if c != "\\":
            out.append(c)
            i += 1
            continue
        nxt = s[i + 1:i + 2]
        if nxt and nxt in _SIMPLE:
            out.append(_SIMPLE[nxt])
            i += 2
            continue
        unit = _hex4(s, i)
        if unit is None:
            raise QuoteError("invalid escape sequence", i)
        if 0xD800 <= unit <= 0xDBFF:
            low = _hex4(s, i + 6) if s[i + 6:i + 7] == "\\" else None
            if low is None or not 0xDC00 <= low <= 0xDFFF:
                raise QuoteError("unpaired surrogate escape", i)
            out.append(chr(0x10000 + ((unit - 0xD800) << 10) + (low - 0xDC00)))
            i += 12
            continue
        if 0xDC00 <= unit <= 0xDFFF:
            raise QuoteError("unpaired surrogate escape", i)
        out.append(chr(unit))
        i += 6
    raise QuoteError("unterminated quoted string", start)


def _is_control(c):
    return ord(c) < 0x20 or ord(c) == 0x7F


def format_value(value):
    """Render ``value`` for a key line so that it reads back unchanged."""
    text = value.replace("$", "$$")
    needs_quotes = bool(text) and (
        text[0] in WS
        or text[-1] in WS
        or any(c in '"\\;#' or _is_control(c) for c in text)
    )
    if not needs_quotes:
        return text
    parts = []
    for c in text:
        if c in _WRITE:
            parts.append(_WRITE[c])
        elif _is_control(c):
            parts.append(f"\\u{ord(c):04x}")
        else:
            parts.append(c)
    return '"' + "".join(parts) + '"'
