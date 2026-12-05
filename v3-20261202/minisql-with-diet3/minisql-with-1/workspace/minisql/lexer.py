"""Tokenizer: turns SQL text into a list of tokens (ending with an 'eof' token)."""
import re

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT OFFSET
DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE
DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT
""".split())

_NUMBER = re.compile(r"(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+|[0-9]+")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TWO_CHAR = ("<>", "!=", "<=", ">=", "||")
_ONE_CHAR = "=<>+-*/%(),.;"


class Token:
    """kind: kw / id / int / real / str / op / eof. ``start``/``end`` are text offsets."""

    __slots__ = ("kind", "value", "start", "end")

    def __init__(self, kind, value, start, end):
        self.kind = kind
        self.value = value
        self.start = start
        self.end = end


def error_at(text, offset, message):
    """Build an SQLError positioned at the character ``offset`` of ``text``."""
    line = text.count("\n", 0, offset) + 1
    column = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return SQLError(line, column, message)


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
            parts, j = [], i + 1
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
            toks.append(Token("str", "".join(parts), i, j))
            i = j
        elif c in "0123456789" or (c == "." and text[i + 1:i + 2] in tuple("0123456789")):
            m = _NUMBER.match(text, i)
            j = m.end()
            if j < n and (text[j] in "_" or ("A" <= text[j] <= "Z") or ("a" <= text[j] <= "z")):
                raise error_at(text, i, "malformed number")
            s = m.group()
            if s.isdigit() and s.isascii():
                toks.append(Token("int", int(s), i, j))
            else:
                toks.append(Token("real", float(s), i, j))
            i = j
        elif c.isascii() and (c.isalpha() or c == "_"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            if up in KEYWORDS:
                toks.append(Token("kw", up, i, m.end()))
            else:
                toks.append(Token("id", word, i, m.end()))
            i = m.end()
        elif text[i:i + 2] in _TWO_CHAR:
            op = text[i:i + 2]
            toks.append(Token("op", "<>" if op == "!=" else op, i, i + 2))
            i += 2
        elif c in _ONE_CHAR:
            toks.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise error_at(text, i, f"unexpected character {c!r}")
    toks.append(Token("eof", None, n, n))
    return toks
