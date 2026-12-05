"""Quoted strings: reading (shared by parser and getlist) and writing."""

WS = " \t"
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
_HEX = frozenset("0123456789abcdefABCDEF")


class QuoteError(ValueError):
    """Bad quoted string; ``index`` is the 0-based offending position."""

    def __init__(self, message, index):
        super().__init__(message)
        self.message = message
        self.index = index


def _hex4(s, j):
    chunk = s[j:j + 4]
    if len(chunk) == 4 and all(c in _HEX for c in chunk):
        return int(chunk, 16)
    return None


def read_quoted(s, start):
    """Read the quoted string whose opening quote is ``s[start]``.

    Returns ``(value, index_after_closing_quote)``; raises QuoteError.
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
        e = s[i + 1:i + 2]
        if e and e in _SIMPLE:
            out.append(_SIMPLE[e])
            i += 2
        elif e == "u":
            cp = _hex4(s, i + 2)
            if cp is None:
                raise QuoteError("invalid \\u escape", i)
            if 0xD800 <= cp < 0xDC00:
                lo = _hex4(s, i + 8) if s[i + 6:i + 8] == "\\u" else None
                if lo is None or not 0xDC00 <= lo < 0xE000:
                    raise QuoteError("lone surrogate in \\u escape", i)
                out.append(chr(0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00)))
                i += 12
            elif 0xDC00 <= cp < 0xE000:
                raise QuoteError("lone surrogate in \\u escape", i)
            else:
                out.append(chr(cp))
                i += 6
        else:
            raise QuoteError("invalid escape sequence", i)
    raise QuoteError("unterminated quoted string", start)


def _is_control(c):
    return ord(c) < 0x20 or ord(c) == 0x7F


def format_value(value):
    """Render ``value`` for the right-hand side of a key line."""
    v = value.replace("$", "$$")
    needs_quotes = (
        (v != "" and (v[0] in WS or v[-1] in WS))
        or any(c in '"\\;#' or _is_control(c) for c in v)
    )
    if not needs_quotes:
        return v
    escapes = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}
    out = []
    for c in v:
        if c in escapes:
            out.append(escapes[c])
        elif _is_control(c):
            out.append(f"\\u{ord(c):04x}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'
