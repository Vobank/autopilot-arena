"""Tokenizer: turns SQL text into a list of Token objects."""

import re
from collections import namedtuple

from .errors import SQLError

Token = namedtuple("Token", "kind val line col start end")
# kinds: KW (val upper-case), ID, INT, REAL, STR, OP, EOF

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT
""".split())

_TOKEN = re.compile(r"""
 (?P<ws>[ \t\r\n]+)
|(?P<lc>--[^\n]*)
|(?P<bc>/\*.*?\*/)
|(?P<num>(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+|[0-9]+)
|(?P<id>[A-Za-z_][A-Za-z0-9_]*)
|(?P<str>'(?:[^']|'')*')
|(?P<op>\|\||<>|!=|<=|>=|[=<>+\-*/%(),.;])
""", re.X | re.S)

_IDENT_CHAR = re.compile(r"[A-Za-z0-9_]")


def tokenize(text):
    """Return all tokens of ``text`` followed by an EOF token."""
    tokens = []
    pos, line, line_start = 0, 1, 0
    n = len(text)
    while pos < n:
        m = _TOKEN.match(text, pos)
        col = pos - line_start + 1
        if m is None or (m.lastgroup == "op" and text.startswith("/*", pos)):
            ch = text[pos]
            if ch == "'":
                raise SQLError("unterminated string", line, col)
            if text.startswith("/*", pos):
                raise SQLError("unterminated comment", line, col)
            raise SQLError(f"unexpected character {ch!r}", line, col)
        kind = m.lastgroup
        s = m.group()
        end = m.end()
        if kind == "num":
            if end < n and (text[end].isascii() and _IDENT_CHAR.match(text[end])
                            and not text[end].isdigit()):
                raise SQLError("malformed number", line, col)
            is_real = any(c in s for c in ".eE")
            tokens.append(Token("REAL" if is_real else "INT",
                                float(s) if is_real else int(s), line, col, pos, end))
        elif kind == "id":
            up = s.upper()
            if up in KEYWORDS:
                tokens.append(Token("KW", up, line, col, pos, end))
            else:
                tokens.append(Token("ID", s, line, col, pos, end))
        elif kind == "str":
            tokens.append(Token("STR", s[1:-1].replace("''", "'"), line, col, pos, end))
        elif kind == "op":
            tokens.append(Token("OP", "<>" if s == "!=" else s, line, col, pos, end))
        if "\n" in s:
            line += s.count("\n")
            line_start = pos + s.rfind("\n") + 1
        pos = end
    tokens.append(Token("EOF", None, line, pos - line_start + 1, n, n))
    return tokens
