"""Tokenizer: turns SQL text into a list of Token objects."""

import re
from collections import namedtuple

from .errors import SQLError

# kind: 'kw' (value upper-case), 'id', 'int', 'real', 'str', 'op', 'eof'
Token = namedtuple("Token", "kind value start end")

RESERVED = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING
LIMIT OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES
UPDATE SET DELETE CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN
COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT""".split())

_NUMBER = re.compile(r"([0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)([eE][+-]?[0-9]+)?")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TWO_CHAR = ("<>", "!=", "<=", ">=", "||")
_ONE_CHAR = "=<>+-*/%(),.;"


def position(text, index):
    """1-based (line, column) of character offset ``index``."""
    line = text.count("\n", 0, index) + 1
    column = index - (text.rfind("\n", 0, index) + 1) + 1
    return line, column


def _fail(text, index, message):
    raise SQLError(message, *position(text, index))


def tokenize(text):
    """Tokenize the whole text; the last token is always 'eof'."""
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
                _fail(text, i, "unterminated comment")
            i = j + 2
        elif c in "0123456789" or (c == "." and text[i + 1:i + 2].isdigit()
                                   and text[i + 1] in "0123456789"):
            m = _NUMBER.match(text, i)
            end = m.end()
            if end < n and (text[end] == "_" or (text[end].isascii() and text[end].isalpha())):
                _fail(text, i, "malformed number")
            lexeme = m.group()
            if m.group(2) is None and "." not in lexeme:
                tokens.append(Token("int", int(lexeme), i, end))
            else:
                value = float(lexeme)
                if value in (float("inf"), float("-inf")):
                    _fail(text, i, "number out of range")
                tokens.append(Token("real", value, i, end))
            i = end
        elif c.isascii() and (c.isalpha() or c == "_"):
            m = _IDENT.match(text, i)
            word = m.group()
            upper = word.upper()
            if upper in RESERVED:
                tokens.append(Token("kw", upper, i, m.end()))
            else:
                tokens.append(Token("id", word, i, m.end()))
            i = m.end()
        elif c == "'":
            parts = []
            j = i + 1
            while True:
                k = text.find("'", j)
                if k < 0:
                    _fail(text, i, "unterminated string")
                parts.append(text[j:k])
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    break
            tokens.append(Token("str", "".join(parts), i, k + 1))
            i = k + 1
        elif text[i:i + 2] in _TWO_CHAR:
            op = text[i:i + 2]
            tokens.append(Token("op", "<>" if op == "!=" else op, i, i + 2))
            i += 2
        elif c in _ONE_CHAR:
            tokens.append(Token("op", c, i, i + 1))
            i += 1
        else:
            _fail(text, i, f"unexpected character {c!r}")
    tokens.append(Token("eof", None, n, n))
    return tokens
