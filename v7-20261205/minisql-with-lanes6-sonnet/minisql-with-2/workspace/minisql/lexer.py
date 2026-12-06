"""Tokenizer: turns SQL text into a list of tokens (whole text first)."""
import re
import sys

from .errors import SQLError

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)  # arbitrary-precision integer literals

KEYWORDS = frozenset(
    "SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING "
    "LIMIT OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES "
    "UPDATE SET DELETE CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN "
    "COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT".split()
)

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(
    r"(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+(?:[eE][+-]?[0-9]+)?"
)
_TWO = {"<>": "<>", "!=": "<>", "<=": "<=", ">=": ">=", "||": "||"}
_ONE = frozenset("=<>+-*/%(),.;")
_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")


class Token:
    """kind: kw, id, int, real, str, op or eof. ``pos``/``end`` are text offsets."""

    __slots__ = ("kind", "value", "pos", "end")

    def __init__(self, kind, value, pos, end):
        self.kind, self.value, self.pos, self.end = kind, value, pos, end


def locate(text, pos):
    """Return the 1-based (line, column) of offset ``pos``."""
    line = text.count("\n", 0, pos) + 1
    col = pos - (text.rfind("\n", 0, pos) + 1) + 1
    return line, col


def error_at(text, pos, message):
    line, col = locate(text, pos)
    return SQLError(message, line, col)


def tokenize(text):
    toks = []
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
            j, parts = i + 1, []
            while True:
                k = text.find("'", j)
                if k < 0:
                    raise error_at(text, i, "unterminated string")
                if text.startswith("''", k):
                    parts.append(text[j:k + 1])
                    j = k + 2
                else:
                    parts.append(text[j:k])
                    break
            toks.append(Token("str", "".join(parts), i, k + 1))
            i = k + 1
        elif c in "0123456789" or (c == "." and text[i + 1:i + 2].isdigit() and text[i + 1] in "0123456789"):
            m = _NUMBER.match(text, i)
            s = m.group()
            if m.end() < n and text[m.end()] in _LETTERS:
                raise error_at(text, i, "malformed number")
            if s.isdigit():
                toks.append(Token("int", int(s), i, m.end()))
            else:
                toks.append(Token("real", float(s), i, m.end()))
            i = m.end()
        elif c in _LETTERS:
            m = _IDENT.match(text, i)
            s = m.group()
            up = s.upper()
            if up in KEYWORDS:
                toks.append(Token("kw", up, i, m.end()))
            else:
                toks.append(Token("id", s, i, m.end()))
            i = m.end()
        elif text[i:i + 2] in _TWO:
            toks.append(Token("op", _TWO[text[i:i + 2]], i, i + 2))
            i += 2
        elif c in _ONE:
            toks.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise error_at(text, i, f"unexpected character {c!r}")
    toks.append(Token("eof", None, n, n))
    return toks
