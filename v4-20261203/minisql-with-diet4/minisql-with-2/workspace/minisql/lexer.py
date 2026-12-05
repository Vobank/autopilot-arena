"""Tokenizer: turns SQL text into a list of Tokens ending with an 'eof' token."""

from .errors import SQLError, position

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT OFFSET
DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE
DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT
""".split())

_WS = " \t\r\n"
_DIGITS = "0123456789"
_ALPHA = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_"
_IDCHARS = _ALPHA + _DIGITS
_OPS2 = ("<>", "!=", "<=", ">=", "||")
_OPS1 = "=<>+-*/%(),.;"


class Token:
    """kind: kw | id | int | real | str | op | eof; pos/end are text offsets."""

    __slots__ = ("kind", "value", "pos", "end")

    def __init__(self, kind, value, pos, end):
        self.kind, self.value, self.pos, self.end = kind, value, pos, end


def _fail(text, offset, message):
    raise SQLError(message, *position(text, offset))


def _number(text, i):
    n = len(text)
    j = i
    while j < n and text[j] in _DIGITS:
        j += 1
    real = False
    if j < n and text[j] == ".":
        real = True
        j += 1
        while j < n and text[j] in _DIGITS:
            j += 1
    if j < n and text[j] in "eE":
        k = j + 1
        if k < n and text[k] in "+-":
            k += 1
        if k < n and text[k] in _DIGITS:
            while k < n and text[k] in _DIGITS:
                k += 1
            j, real = k, True
    if j < n and text[j] in _ALPHA:
        _fail(text, i, "invalid number")
    lit = text[i:j]
    try:
        value = float(lit) if real else int(lit)
    except ValueError:
        _fail(text, i, "number too long")
    return Token("real" if real else "int", value, i, j)


def tokenize(text):
    toks, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in _WS:
            i += 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                _fail(text, i, "unterminated comment")
            i = j + 2
        elif c in _ALPHA:
            j = i + 1
            while j < n and text[j] in _IDCHARS:
                j += 1
            word = text[i:j]
            up = word.upper()
            toks.append(Token("kw", up, i, j) if up in KEYWORDS else Token("id", word, i, j))
            i = j
        elif c in _DIGITS or (c == "." and i + 1 < n and text[i + 1] in _DIGITS):
            tok = _number(text, i)
            toks.append(tok)
            i = tok.end
        elif c == "'":
            parts, j = [], i + 1
            while True:
                k = text.find("'", j)
                if k < 0:
                    _fail(text, i, "unterminated string")
                parts.append(text[j:k])
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    j = k + 1
                    break
            toks.append(Token("str", "".join(parts), i, j))
            i = j
        elif text[i:i + 2] in _OPS2:
            toks.append(Token("op", text[i:i + 2], i, i + 2))
            i += 2
        elif c in _OPS1:
            toks.append(Token("op", c, i, i + 1))
            i += 1
        else:
            _fail(text, i, f"unexpected character {c!r}")
    toks.append(Token("eof", None, n, n))
    return toks
