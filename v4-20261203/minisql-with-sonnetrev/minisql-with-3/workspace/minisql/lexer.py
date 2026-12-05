"""Tokenizer: turns SQL text into a list of Token objects."""
import re
import sys

from .errors import SQLError

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)  # INTEGER literals have arbitrary precision

KEYWORDS = frozenset(
    """SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
    OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
    CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION
    INTEGER REAL TEXT""".split()
)

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(
    r"(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+(?:[eE][+-]?[0-9]+)?"
)
_BAD_AFTER_NUMBER = re.compile(r"[A-Za-z_]")
_TWO_CHAR = {"<>": "<>", "!=": "<>", "<=": "<=", ">=": ">=", "||": "||"}
_ONE_CHAR = set("=<>+-*/%(),.;")


class Token:
    """kind: kw, id, int, real, str, op or eof; start/end are text offsets."""

    __slots__ = ("kind", "value", "start", "end")

    def __init__(self, kind, value, start, end):
        self.kind = kind
        self.value = value
        self.start = start
        self.end = end


def position(text, offset):
    """1-based (line, column) of a character offset."""
    line = text.count("\n", 0, offset) + 1
    column = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return line, column


def error_at(text, offset, message):
    line, column = position(text, offset)
    return SQLError(message, line, column)


def tokenize(text):
    """Tokenize the whole text; the last token is always ``eof``."""
    tokens = []
    i, n = 0, len(text)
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
                raise error_at(text, i, "unterminated comment")
            i = j + 2
        elif c == "'":
            j = i + 1
            while True:
                k = text.find("'", j)
                if k < 0:
                    raise error_at(text, i, "unterminated string")
                if text.startswith("''", k):
                    j = k + 2
                    continue
                break
            tokens.append(Token("str", text[i + 1:k].replace("''", "'"), i, k + 1))
            i = k + 1
        elif c.isascii() and (c.isalpha() or c == "_"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            kind, value = ("kw", up) if up in KEYWORDS else ("id", word)
            tokens.append(Token(kind, value, i, m.end()))
            i = m.end()
        elif c in "0123456789" or (c == "." and text[i + 1:i + 2] in tuple("0123456789")):
            m = _NUMBER.match(text, i)
            if _BAD_AFTER_NUMBER.match(text, m.end()):
                raise error_at(text, i, "malformed number")
            lit = m.group()
            if any(ch in lit for ch in ".eE"):
                tokens.append(Token("real", float(lit), i, m.end()))
            else:
                tokens.append(Token("int", int(lit), i, m.end()))
            i = m.end()
        elif text[i:i + 2] in _TWO_CHAR:
            tokens.append(Token("op", _TWO_CHAR[text[i:i + 2]], i, i + 2))
            i += 2
        elif c in _ONE_CHAR:
            tokens.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise error_at(text, i, f"unexpected character {c!r}")
    tokens.append(Token("eof", None, n, n))
    return tokens
