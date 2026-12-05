"""Tokenizer: turns SQL text into a list of tokens (whole text first)."""
import sys

from .errors import SQLError

if hasattr(sys, "set_int_max_str_digits"):  # integers are arbitrary precision
    sys.set_int_max_str_digits(0)

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT OFFSET
DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE
DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT
""".split())

_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")
_DIGITS = frozenset("0123456789")
_IDENT = _LETTERS | _DIGITS
_TWO = ("<>", "!=", "<=", ">=", "||")
_ONE = frozenset("=<>+-*/%(),.;")


class Tok:
    """kind: kw | id | int | real | str | op | eof."""
    __slots__ = ("kind", "val", "start", "end")

    def __init__(self, kind, val, start, end):
        self.kind, self.val, self.start, self.end = kind, val, start, end


def position(text, offset):
    """1-based (line, column) of a character offset."""
    line = text.count("\n", 0, offset) + 1
    return line, offset - (text.rfind("\n", 0, offset) + 1) + 1


def lex_error(text, offset, message):
    return SQLError(message, *position(text, offset))


def tokenize(text):
    toks, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                raise lex_error(text, i, "unterminated comment")
            i = j + 2
        elif c in _LETTERS:
            j = i + 1
            while j < n and text[j] in _IDENT:
                j += 1
            word = text[i:j]
            up = word.upper()
            toks.append(Tok("kw", up, i, j) if up in KEYWORDS else Tok("id", word, i, j))
            i = j
        elif c in _DIGITS or (c == "." and i + 1 < n and text[i + 1] in _DIGITS):
            tok = _number(text, i)
            toks.append(tok)
            i = tok.end
        elif c == "'":
            j, buf = i + 1, []
            while True:
                k = text.find("'", j)
                if k < 0:
                    raise lex_error(text, i, "unterminated string")
                buf.append(text[j:k])
                if text[k + 1:k + 2] == "'":
                    buf.append("'")
                    j = k + 2
                else:
                    break
            toks.append(Tok("str", "".join(buf), i, k + 1))
            i = k + 1
        elif text[i:i + 2] in _TWO:
            toks.append(Tok("op", text[i:i + 2], i, i + 2))
            i += 2
        elif c in _ONE:
            toks.append(Tok("op", c, i, i + 1))
            i += 1
        else:
            raise lex_error(text, i, f"unexpected character {c!r}")
    toks.append(Tok("eof", None, n, n))
    return toks


def _number(text, i):
    n, j, real = len(text), i, False
    while j < n and text[j] in _DIGITS:
        j += 1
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
    if j < n and text[j] in _LETTERS:
        raise lex_error(text, i, "malformed number")
    lit = text[i:j]
    return Tok("real", float(lit), i, j) if real else Tok("int", int(lit), i, j)
