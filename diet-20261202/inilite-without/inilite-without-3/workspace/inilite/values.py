"""Value-level helpers: escapes, quoted strings, unquoted text, encoding."""

WS = " \t"
_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
_HEX = set("0123456789abcdefABCDEF")


class BadEscape(Exception):
    """Invalid escape; ``index`` is the position of its backslash."""

    def __init__(self, index):
        super().__init__(index)
        self.index = index


class Unterminated(Exception):
    """Quoted string without a closing quote."""


def _hex4(s, i):
    h = s[i:i + 4]
    if len(h) == 4 and all(c in _HEX for c in h):
        return int(h, 16)
    return None


def read_escape(s, i):
    """Decode the escape whose backslash is at ``s[i]``; return (text, next)."""
    c = s[i + 1:i + 2]
    if c in _SIMPLE_ESCAPES:
        return _SIMPLE_ESCAPES[c], i + 2
    if c == "u":
        cp = _hex4(s, i + 2)
        if cp is None:
            raise BadEscape(i)
        if 0xD800 <= cp < 0xDC00:
            if s[i + 6:i + 8] == "\\u":
                lo = _hex4(s, i + 8)
                if lo is not None and 0xDC00 <= lo < 0xE000:
                    return chr(0x10000 + ((cp - 0xD800) << 10) + lo - 0xDC00), i + 12
            raise BadEscape(i)
        if 0xDC00 <= cp < 0xE000:
            raise BadEscape(i)
        return chr(cp), i + 6
    raise BadEscape(i)


def read_quoted(s, i):
    """Decode the quoted string opening at ``s[i]``; return (text, index after close)."""
    out = []
    j = i + 1
    while j < len(s):
        c = s[j]
        if c == '"':
            return "".join(out), j + 1
        if c == "\\":
            text, j = read_escape(s, j)
            out.append(text)
        else:
            out.append(c)
            j += 1
    raise Unterminated()


def is_comment_start(t, i):
    """A ``;``/``#`` at index i that is directly preceded by whitespace."""
    return t[i] in ";#" and i > 0 and t[i - 1] in WS


def unquoted(t, p):
    """Unquoted value text starting at index p (up to an inline comment)."""
    end = len(t)
    for i in range(p, len(t)):
        if is_comment_start(t, i):
            end = i
            break
    return t[p:end].rstrip(WS)


def split_list(s):
    """Split a list value; raises ValueError on bad quoting."""
    items = []
    pieces = []  # (text, quoted)

    def finish():
        if pieces:
            if not pieces[0][1]:
                pieces[0] = (pieces[0][0].lstrip(" \t\n"), False)
            if not pieces[-1][1]:
                pieces[-1] = (pieces[-1][0].rstrip(" \t\n"), False)
        text = "".join(p for p, _ in pieces)
        if text or any(q for _, q in pieces):
            items.append(text)
        pieces.clear()

    i = 0
    buf = []
    while i < len(s):
        c = s[i]
        if c == '"':
            if buf:
                pieces.append(("".join(buf), False))
                buf = []
            try:
                text, i = read_quoted(s, i)
            except Unterminated:
                raise ValueError("unterminated quote in list") from None
            except BadEscape:
                raise ValueError("bad escape in list") from None
            pieces.append((text, True))
        elif c == ",":
            if buf:
                pieces.append(("".join(buf), False))
                buf = []
            finish()
            i += 1
        else:
            buf.append(c)
            i += 1
    if buf:
        pieces.append(("".join(buf), False))
    finish()
    return items


def encode(value):
    """Encode ``value`` as it is written after ``key =`` in a document."""
    v = value.replace("$", "$$")
    special = any(c in '"\\;#' or ord(c) < 0x20 or ord(c) == 0x7F for c in v)
    if not (special or v != v.strip(WS)):
        return v
    out = []
    for c in v:
        if c == "\\":
            out.append("\\\\")
        elif c == '"':
            out.append('\\"')
        elif c in "\n\t\r":
            out.append({"\n": "\\n", "\t": "\\t", "\r": "\\r"}[c])
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append("\\u%04x" % ord(c))
        else:
            out.append(c)
    return '"' + "".join(out) + '"'
