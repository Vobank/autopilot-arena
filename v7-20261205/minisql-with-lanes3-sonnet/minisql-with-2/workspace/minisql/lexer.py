"""Tokenizer: turns SQL text into a list of tokens."""
import re
import sys
from collections import namedtuple

from .errors import SQLError, position

try:  # arbitrary-precision integer literals
    sys.set_int_max_str_digits(0)
except AttributeError:  # pragma: no cover
    pass

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION
INTEGER REAL TEXT
""".split())

# kind: 'kw' (value upper-cased), 'id', 'int', 'real', 'str', 'op', 'eof'
Token = namedtuple("Token", "kind value start end")

_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_REAL = re.compile(
    r"[0-9]+\.[0-9]*(?:[eE][+-]?[0-9]+)?|\.[0-9]+(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+"
)
_INT = re.compile(r"[0-9]+")
_OPS2 = ("<>", "!=", "<=", ">=", "||")
_OPS1 = "=<>+-*/%(),.;"
_WS = " \t\r\n"


def _fail(text, offset, message):
    line, col = position(text, offset)
    raise SQLError(message, line, col)


def tokenize(text):
    """Tokenize ``text``; the last token is always of kind ``eof``."""
    tokens = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in _WS:
            i += 1
        elif c == "-" and text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                _fail(text, i, "unterminated comment")
            i = j + 2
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
            tokens.append(Token("str", "".join(parts), i, j))
            i = j
        elif c.isdigit() and c in "0123456789" or (
            c == "." and i + 1 < n and text[i + 1] in "0123456789"
        ):
            m = _REAL.match(text, i)
            kind = "real"
            if m is None:
                m = _INT.match(text, i)
                kind = "int"
            j = m.end()
            if j < n and (text[j] == "_" or ("a" <= text[j] <= "z") or ("A" <= text[j] <= "Z")):
                _fail(text, i, "malformed number")
            value = int(m.group()) if kind == "int" else float(m.group())
            tokens.append(Token(kind, value, i, j))
            i = j
        elif ("a" <= c <= "z") or ("A" <= c <= "Z") or c == "_":
            m = _ID.match(text, i)
            word = m.group()
            up = word.upper()
            if up in KEYWORDS:
                tokens.append(Token("kw", up, i, m.end()))
            else:
                tokens.append(Token("id", word, i, m.end()))
            i = m.end()
        elif text[i:i + 2] in _OPS2:
            tokens.append(Token("op", text[i:i + 2], i, i + 2))
            i += 2
        elif c in _OPS1:
            tokens.append(Token("op", c, i, i + 1))
            i += 1
        else:
            _fail(text, i, "unexpected character %r" % c)
    tokens.append(Token("eof", None, n, n))
    return tokens
