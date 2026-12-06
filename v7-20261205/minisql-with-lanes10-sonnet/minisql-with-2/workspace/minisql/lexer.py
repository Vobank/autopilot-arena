"""Tokenizer: turns SQL text into a list of tokens."""

import re

from .errors import SQLError

RESERVED = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT
""".split())

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_REAL = re.compile(r"(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+")
_INT = re.compile(r"[0-9]+")
_TWO_CHAR = ("<>", "!=", "<=", ">=", "||")
_ONE_CHAR = "=<>+-*/%(),.;"


class Token:
    """kind: kw, id, int, real, str, op or eof. ``value`` is the keyword
    (upper case), identifier as written, number, string or operator."""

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
    return SQLError(line, column, message)


def tokenize(text):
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
            parts = []
            while True:
                k = text.find("'", j)
                if k < 0:
                    raise error_at(text, i, "unterminated string")
                parts.append(text[j:k])
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    j = k + 1
                    break
            tokens.append(Token("str", "".join(parts), i, j))
            i = j
        elif c in "0123456789" or (c == "." and text[i + 1:i + 2].isdigit() and text[i + 1] in "0123456789"):
            m = _REAL.match(text, i)
            kind = "real"
            if m is None:
                m = _INT.match(text, i)
                kind = "int"
            j = m.end()
            if j < n and (text[j] == "_" or ("A" <= text[j] <= "Z") or ("a" <= text[j] <= "z")):
                raise error_at(text, i, "malformed number")
            try:
                value = int(m.group()) if kind == "int" else float(m.group())
            except ValueError:
                raise error_at(text, i, "number too large")
            tokens.append(Token(kind, value, i, j))
            i = j
        elif c == "_" or ("A" <= c <= "Z") or ("a" <= c <= "z"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            if up in RESERVED:
                tokens.append(Token("kw", up, i, m.end()))
            else:
                tokens.append(Token("id", word, i, m.end()))
            i = m.end()
        elif text[i:i + 2] in _TWO_CHAR:
            tokens.append(Token("op", text[i:i + 2], i, i + 2))
            i += 2
        elif c in _ONE_CHAR:
            tokens.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise error_at(text, i, "unexpected character %r" % c)
    tokens.append(Token("eof", None, n, n))
    return tokens
