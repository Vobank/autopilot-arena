"""Tokenizer: turns SQL text into a list of Token objects."""
import re
import sys
from collections import namedtuple

from .errors import SQLError

if hasattr(sys, "set_int_max_str_digits"):
    # INTEGER literals have arbitrary precision (also needed by persistence).
    sys.set_int_max_str_digits(0)

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT
""".split())

# kind is one of: kw, id, int, real, str, op, eof.  start/end are text offsets.
Token = namedtuple("Token", "kind value start end")

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"(?:[0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)(?:[eE][+-]?[0-9]+)?")
_TWO_CHAR = ("<>", "!=", "<=", ">=", "||")
_ONE_CHAR = "=<>+-*/%(),.;"


def position(text, offset):
    """1-based (line, column) of a text offset."""
    line = text.count("\n", 0, offset) + 1
    column = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return line, column


def lex_error(text, offset, message):
    line, column = position(text, offset)
    return SQLError(message, line, column)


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
                raise lex_error(text, i, "unterminated comment")
            i = j + 2
        elif c.isascii() and (c.isalpha() or c == "_"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            if up in KEYWORDS:
                toks.append(Token("kw", up, i, m.end()))
            else:
                toks.append(Token("id", word, i, m.end()))
            i = m.end()
        elif c in "0123456789" or (c == "." and text[i + 1:i + 2] in tuple("0123456789")):
            m = _NUMBER.match(text, i)
            s = m.group()
            end = m.end()
            if end < n and text[end].isascii() and (text[end].isalpha() or text[end] == "_"):
                raise lex_error(text, i, "malformed number")
            if s.isdigit():
                toks.append(Token("int", int(s), i, end))
            else:
                toks.append(Token("real", float(s), i, end))
            i = end
        elif c == "'":
            j = i + 1
            parts = []
            while True:
                k = text.find("'", j)
                if k < 0:
                    raise lex_error(text, i, "unterminated string")
                parts.append(text[j:k])
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    j = k + 1
                    break
            toks.append(Token("str", "".join(parts), i, j))
            i = j
        elif text[i:i + 2] in _TWO_CHAR:
            toks.append(Token("op", text[i:i + 2], i, i + 2))
            i += 2
        elif c in _ONE_CHAR:
            toks.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise lex_error(text, i, f"unexpected character {c!r}")
    toks.append(Token("eof", None, n, n))
    return toks
