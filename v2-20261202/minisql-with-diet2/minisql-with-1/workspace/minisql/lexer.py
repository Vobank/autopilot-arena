"""Tokenizer: turns SQL text into a list of Tokens (always ends with EOF)."""

import bisect
import re
from collections import namedtuple

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT
""".split())

# kind: KW (value upper-cased), ID (as written), INT, REAL, STR, OP, EOF
Token = namedtuple("Token", "kind value start end")

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"(?:[0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)(?:[eE][+-]?[0-9]+)?")
_OPS2 = ("<>", "!=", "<=", ">=", "||")
_OPS1 = "=<>+-*/%(),.;"
_WS = " \t\r\n"


class Source:
    """Maps character offsets to 1-based (line, column)."""

    def __init__(self, text):
        self.text = text
        self._newlines = [i for i, c in enumerate(text) if c == "\n"]

    def position(self, offset):
        k = bisect.bisect_left(self._newlines, offset)
        line_start = self._newlines[k - 1] + 1 if k else 0
        return k + 1, offset - line_start + 1

    def error(self, message, offset):
        line, col = self.position(offset)
        return SQLError(message, line, col)


def tokenize(source):
    text = source.text
    n = len(text)
    i = 0
    out = []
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
                raise source.error("unterminated comment", i)
            i = j + 2
        elif c == "'":
            j = i + 1
            parts = []
            while True:
                k = text.find("'", j)
                if k < 0:
                    raise source.error("unterminated string", i)
                parts.append(text[j:k])
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    j = k + 1
                    break
            out.append(Token("STR", "".join(parts), i, j))
            i = j
        elif c in "0123456789" or (c == "." and text[i + 1:i + 2] in tuple("0123456789")):
            m = _NUMBER.match(text, i)
            j = m.end()
            if j < n and (text[j] == "_" or text[j] in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"):
                raise source.error("malformed number", i)
            lit = m.group()
            if lit.isdigit():
                out.append(Token("INT", int(lit), i, j))
            else:
                out.append(Token("REAL", float(lit), i, j))
            i = j
        elif c == "_" or "A" <= c <= "Z" or "a" <= c <= "z":
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            kind, val = ("KW", up) if up in KEYWORDS else ("ID", word)
            out.append(Token(kind, val, i, m.end()))
            i = m.end()
        elif text[i:i + 2] in _OPS2:
            out.append(Token("OP", text[i:i + 2], i, i + 2))
            i += 2
        elif c in _OPS1:
            out.append(Token("OP", c, i, i + 1))
            i += 1
        else:
            raise source.error(f"unexpected character {c!r}", i)
    out.append(Token("EOF", None, n, n))
    return out
