"""Tokenizer."""
import re

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION
INTEGER REAL TEXT
""".split())

_NUM = re.compile(r"[0-9]+\.[0-9]*(?:[eE][+-]?[0-9]+)?|\.[0-9]+(?:[eE][+-]?[0-9]+)?"
                  r"|[0-9]+[eE][+-]?[0-9]+|[0-9]+")
_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_OPS2 = ("<>", "!=", "<=", ">=", "||")
_OPS1 = "=<>+-*/%(),.;"


class Token:
    """kind: kw, id, int, real, str, op or eof; start/end are text offsets."""
    __slots__ = ("kind", "value", "start", "end")

    def __init__(self, kind, value, start, end):
        self.kind, self.value, self.start, self.end = kind, value, start, end


def position(text, offset):
    """Return the 1-based (line, column) of a text offset."""
    line = text.count("\n", 0, offset) + 1
    return line, offset - (text.rfind("\n", 0, offset) + 1) + 1


def lex_error(text, offset, message):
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
                raise lex_error(text, i, "unterminated comment")
            i = j + 2
        elif c == "'":
            parts, j = [], i + 1
            while True:
                k = text.find("'", j)
                if k < 0:
                    raise lex_error(text, i, "unterminated string")
                parts.append(text[j:k])
                if text.startswith("'", k + 1):
                    parts.append("'")
                    j = k + 2
                else:
                    j = k + 1
                    break
            toks.append(Token("str", "".join(parts), i, j))
            i = j
        elif ("0" <= c <= "9") or (c == "." and text[i + 1:i + 2].isascii()
                                   and text[i + 1:i + 2].isdigit()):
            m = _NUM.match(text, i)
            s = m.group()
            j = m.end()
            if j < n and (text[j] == "_" or ("A" <= text[j] <= "Z") or ("a" <= text[j] <= "z")):
                raise lex_error(text, i, "malformed number")
            if s.isdigit():
                try:
                    toks.append(Token("int", int(s), i, j))
                except ValueError:
                    raise lex_error(text, i, "integer literal too large") from None
            else:
                toks.append(Token("real", float(s), i, j))
            i = j
        elif ("A" <= c <= "Z") or ("a" <= c <= "z") or c == "_":
            m = _ID.match(text, i)
            s = m.group()
            up = s.upper()
            if up in KEYWORDS:
                toks.append(Token("kw", up, i, m.end()))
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
            raise lex_error(text, i, f"unexpected character {c!r}")
    toks.append(Token("eof", None, n, n))
    return toks
