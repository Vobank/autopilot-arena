"""Tokenizer."""
import re
import sys
from collections import namedtuple

from .errors import SQLError

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT OFFSET
DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE
DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT
""".split())

Token = namedtuple("Token", "kind value pos end")  # kind: kw id int real str op eof

_NUM = re.compile(r"[0-9]+\.[0-9]*(?:[eE][+-]?[0-9]+)?|\.[0-9]+(?:[eE][+-]?[0-9]+)?"
                  r"|[0-9]+[eE][+-]?[0-9]+|[0-9]+")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_OPS2 = ("<>", "!=", "<=", ">=", "||")
_OPS1 = "=<>+-*/%(),.;"
_ALPHA = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")


def line_col(text, pos):
    line = text.count("\n", 0, pos) + 1
    return line, pos - (text.rfind("\n", 0, pos) + 1) + 1


def error_at(text, pos, message):
    return SQLError(message, *line_col(text, pos))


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
                if text[k + 1:k + 2] == "'":
                    parts.append(text[j:k + 1])
                    j = k + 2
                else:
                    parts.append(text[j:k])
                    break
            toks.append(Token("str", "".join(parts), i, k + 1))
            i = k + 1
        elif c.isdigit() and c.isascii() or (c == "." and text[i + 1:i + 2].isdigit()
                                              and text[i + 1].isascii()):
            m = _NUM.match(text, i)
            s = m.group()
            if text[m.end():m.end() + 1] in _ALPHA and m.end() < n:
                raise error_at(text, i, "malformed number")
            if s.isdigit():
                toks.append(Token("int", int(s), i, m.end()))
            else:
                toks.append(Token("real", float(s), i, m.end()))
            i = m.end()
        elif c in _ALPHA:
            m = _IDENT.match(text, i)
            s = m.group()
            if s.upper() in KEYWORDS:
                toks.append(Token("kw", s.upper(), i, m.end()))
            else:
                toks.append(Token("id", s, i, m.end()))
            i = m.end()
        elif text[i:i + 2] in _OPS2:
            toks.append(Token("op", text[i:i + 2], i, i + 2))
            i += 2
        elif c in _OPS1:
            toks.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise error_at(text, i, f"unexpected character {c!r}")
    toks.append(Token("eof", None, n, n))
    return toks
