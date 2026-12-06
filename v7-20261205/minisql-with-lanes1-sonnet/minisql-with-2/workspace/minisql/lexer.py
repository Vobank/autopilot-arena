"""Tokenizer for the minisql dialect."""

import re
import sys
from collections import namedtuple

from .errors import error_at

try:  # arbitrary-precision integer literals
    sys.set_int_max_str_digits(0)
except AttributeError:  # pragma: no cover
    pass

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT
""".split())

# kind: 'kw' (value upper-case), 'id', 'int', 'real', 'str', 'op', 'eof'
Token = namedtuple("Token", "kind value start end")

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_TWO_CHAR = ("<>", "!=", "<=", ">=", "||")
_ONE_CHAR = "=<>+-*/%(),.;"


def tokenize(text):
    """Return the token list for ``text`` (ending with an 'eof' token)."""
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
        elif c == "_" or ("A" <= c <= "Z") or ("a" <= c <= "z"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            if up in KEYWORDS:
                tokens.append(Token("kw", up, i, m.end()))
            else:
                tokens.append(Token("id", word, i, m.end()))
            i = m.end()
        elif "0" <= c <= "9" or (c == "." and text[i + 1:i + 2].isascii()
                                 and text[i + 1:i + 2].isdigit()):
            m = _NUMBER.match(text, i)
            s = m.group()
            nxt = text[m.end():m.end() + 1]
            if nxt and (nxt == "_" or ("A" <= nxt <= "Z") or ("a" <= nxt <= "z")):
                raise error_at(text, i, "malformed number")
            if "." in s or "e" in s or "E" in s:
                tokens.append(Token("real", float(s), i, m.end()))
            else:
                tokens.append(Token("int", int(s), i, m.end()))
            i = m.end()
        elif c == "'":
            parts = []
            j = i + 1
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
        elif text[i:i + 2] in _TWO_CHAR:
            op = text[i:i + 2]
            tokens.append(Token("op", "<>" if op == "!=" else op, i, i + 2))
            i += 2
        elif c in _ONE_CHAR:
            tokens.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise error_at(text, i, f"unexpected character {c!r}")
    tokens.append(Token("eof", None, n, n))
    return tokens
