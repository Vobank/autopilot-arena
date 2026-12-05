"""Low-level text helpers: quoted strings, conversions, value encoding."""

import re

WS = " \t"
HEX = frozenset("0123456789abcdefABCDEF")
_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
_INT_RE = re.compile(
    r"([+-]?)(?:([0-9]+(?:_[0-9]+)*)|0[xX]([0-9a-fA-F]+(?:_[0-9a-fA-F]+)*))"
)
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}


class QuoteError(Exception):
    """Bad quoted string; ``pos`` is an index into the scanned text."""

    def __init__(self, pos, message):
        super().__init__(message)
        self.pos = pos
        self.message = message


def _hex4(s, j):
    h = s[j:j + 4]
    return int(h, 16) if len(h) == 4 and all(c in HEX for c in h) else None


def read_quoted(s, i):
    """Read the quoted string whose opening quote is ``s[i]``.

    Returns ``(text, index just after the closing quote)``.
    """
    out = []
    j, n = i + 1, len(s)
    while j < n:
        c = s[j]
        if c == '"':
            return "".join(out), j + 1
        if c != "\\":
            out.append(c)
            j += 1
            continue
        nxt = s[j + 1:j + 2]
        if nxt in _SIMPLE_ESCAPES and nxt:
            out.append(_SIMPLE_ESCAPES[nxt])
            j += 2
        elif nxt == "u":
            cp = _hex4(s, j + 2)
            if cp is None:
                raise QuoteError(j, "invalid \\u escape")
            j += 6
            if 0xD800 <= cp < 0xDC00:
                low = _hex4(s, j + 2) if s[j:j + 2] == "\\u" else None
                if low is None or not 0xDC00 <= low < 0xE000:
                    raise QuoteError(j - 6, "lone surrogate in \\u escape")
                cp = 0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00)
                j += 6
            elif 0xDC00 <= cp < 0xE000:
                raise QuoteError(j - 6, "lone surrogate in \\u escape")
            out.append(chr(cp))
        else:
            raise QuoteError(j, "invalid escape sequence")
    raise QuoteError(i, "unterminated quoted string")


def to_int(s):
    m = _INT_RE.fullmatch(s)
    if not m:
        raise ValueError(f"invalid integer: {s!r}")
    sign, dec, hexa = m.groups()
    n = int(dec.replace("_", "")) if dec else int(hexa.replace("_", ""), 16)
    return -n if sign == "-" else n


def to_bool(s):
    try:
        return _BOOLS[s.lower()]
    except KeyError:
        raise ValueError(f"invalid boolean: {s!r}") from None


def to_list(s):
    items = []
    cur = []  # (char, protected) pairs
    quoted = False

    def flush():
        nonlocal cur, quoted
        a, b = 0, len(cur)
        while a < b and not cur[a][1] and cur[a][0] in " \t\n":
            a += 1
        while b > a and not cur[b - 1][1] and cur[b - 1][0] in " \t\n":
            b -= 1
        if b > a or quoted:
            items.append("".join(ch for ch, _ in cur[a:b]))
        cur, quoted = [], False

    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == ",":
            flush()
            i += 1
        elif c == '"':
            try:
                text, i = read_quoted(s, i)
            except QuoteError as e:
                raise ValueError(e.message) from None
            cur.extend((ch, True) for ch in text)
            quoted = True
        else:
            cur.append((c, False))
            i += 1
    flush()
    return items


def encode_value(value):
    """Return the value text for a key line written by ``Config.set``."""
    v = value.replace("$", "$$")
    needs_quotes = (
        v[:1] in tuple(WS) or v[-1:] in tuple(WS)
        or any(c in '"\\;#' or ord(c) < 0x20 or ord(c) == 0x7F for c in v)
    )
    if not needs_quotes:
        return v
    out = []
    for c in v:
        if c in '"\\':
            out.append("\\" + c)
        elif c in "\n\t\r":
            out.append("\\" + "ntr"["\n\t\r".index(c)])
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append(f"\\u{ord(c):04x}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'
