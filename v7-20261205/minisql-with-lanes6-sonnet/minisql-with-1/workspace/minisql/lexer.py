"""Tokenizer: turns SQL text into a list of tokens."""

import re
import sys
from collections import namedtuple

from .errors import SQLError

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)  # INTEGER literals are arbitrary precision

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT""".split())

# kind: 'kw' | 'id' | 'int' | 'real' | 'str' | 'op' | 'eof'; pos/end are text offsets
Token = namedtuple("Token", "kind val pos end")

_NUMBER = re.compile(r"\d+(\.\d*)?([eE][+-]?\d+)?|\.\d+([eE][+-]?\d+)?")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_OPS2 = {"<>": "<>", "!=": "<>", "<=": "<=", ">=": ">=", "||": "||"}
_OPS1 = set("=<>+-*/%(),.;")


def position(text, offset):
    """Return the 1-based (line, column) of a text offset."""
    line = text.count("\n", 0, offset) + 1
    return line, offset - text.rfind("\n", 0, offset)


def error_at(text, offset, message):
    return SQLError(message, *position(text, offset))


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
            toks.append(Token("str", "".join(parts), i, j))
            i = j
        elif c.isascii() and (c.isdigit() or (c == "." and text[i + 1:i + 2].isascii()
                                              and text[i + 1:i + 2].isdigit())):
            m = _NUMBER.match(text, i)
            s = m.group()
            j = m.end()
            if j < n and text[j].isascii() and (text[j].isalpha() or text[j] == "_"):
                raise error_at(text, i, "malformed number")
            if m.group(1) is None and m.group(2) is None and not s.startswith("."):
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
        elif text[i:i + 2] in _OPS2:
            toks.append(Token("op", _OPS2[text[i:i + 2]], i, i + 2))
            i += 2
        elif c in _OPS1:
            toks.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise error_at(text, i, f"unexpected character {c!r}")
    toks.append(Token("eof", None, n, n))
    return toks
