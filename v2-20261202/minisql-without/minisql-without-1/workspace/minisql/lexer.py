"""Tokenizer: turns SQL text into a list of Token objects."""
import string
from bisect import bisect_left

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT
""".split())

_WS = " \t\r\n"
_DIGITS = frozenset("0123456789")
_IDSTART = frozenset(string.ascii_letters + "_")
_IDCHAR = _IDSTART | _DIGITS
_OPS2 = ("<>", "!=", "<=", ">=", "||")
_OPS1 = "=<>+-*/%(),.;"


class Token:
    """kind: kw, id, int, real, str, op or eof. start/end are text offsets."""
    __slots__ = ("kind", "value", "start", "end")

    def __init__(self, kind, value, start, end):
        self.kind, self.value, self.start, self.end = kind, value, start, end


class Source:
    """SQL text plus helpers to turn offsets into line/column errors."""

    def __init__(self, text):
        self.text = text
        self._newlines = [i for i, c in enumerate(text) if c == "\n"]

    def error(self, message, offset):
        k = bisect_left(self._newlines, offset)
        line_start = self._newlines[k - 1] + 1 if k else 0
        return SQLError(message, k + 1, offset - line_start + 1)


def tokenize(src):
    text, n = src.text, len(src.text)
    toks = []
    i = 0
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
                raise src.error("unterminated comment", i)
            i = j + 2
        elif c in _IDSTART:
            j = i + 1
            while j < n and text[j] in _IDCHAR:
                j += 1
            word = text[i:j]
            up = word.upper()
            toks.append(Token("kw", up, i, j) if up in KEYWORDS else Token("id", word, i, j))
            i = j
        elif c in _DIGITS or (c == "." and i + 1 < n and text[i + 1] in _DIGITS):
            i = _number(src, toks, i)
        elif c == "'":
            i = _string(src, toks, i)
        else:
            two = text[i:i + 2]
            if two in _OPS2:
                toks.append(Token("op", "<>" if two == "!=" else two, i, i + 2))
                i += 2
            elif c in _OPS1:
                toks.append(Token("op", c, i, i + 1))
                i += 1
            else:
                raise src.error(f"unexpected character {c!r}", i)
    toks.append(Token("eof", None, n, n))
    return toks


def _digits(text, j):
    while j < len(text) and text[j] in _DIGITS:
        j += 1
    return j


def _number(src, toks, i):
    text = src.text
    j = _digits(text, i)
    is_real = False
    if j < len(text) and text[j] == ".":
        is_real = True
        j = _digits(text, j + 1)
    if j < len(text) and text[j] in "eE":
        k = j + 1
        if k < len(text) and text[k] in "+-":
            k += 1
        if k < len(text) and text[k] in _DIGITS:
            is_real = True
            j = _digits(text, k)
    if j < len(text) and text[j] in _IDSTART:
        raise src.error("malformed number", i)
    word = text[i:j]
    toks.append(Token("real", float(word), i, j) if is_real else Token("int", int(word), i, j))
    return j


def _string(src, toks, i):
    text = src.text
    parts = []
    j = i + 1
    while True:
        k = text.find("'", j)
        if k < 0:
            raise src.error("unterminated string", i)
        parts.append(text[j:k])
        if text.startswith("'", k + 1):
            parts.append("'")
            j = k + 2
        else:
            toks.append(Token("str", "".join(parts), i, k + 1))
            return k + 1
