"""Tokenizer: turns SQL text into a list of ``Tok`` (always ends with an EOF token)."""

import re
import sys
from collections import namedtuple

from .errors import SQLError

if hasattr(sys, "set_int_max_str_digits"):  # integers have arbitrary precision
    sys.set_int_max_str_digits(0)

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT OFFSET
DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE
DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT
""".split())

# kind is one of: kw id int real str op eof
Tok = namedtuple("Tok", "kind value line col start end")

_TOKEN = re.compile(
    r"""
    (?P<ws>[ \t\r\n]+)
  | (?P<lc>--[^\n]*)
  | (?P<bc>/\*.*?\*/)
  | (?P<num>(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+|[0-9]+)
  | (?P<id>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op><>|!=|<=|>=|\|\||[=<>+\-*/%(),.;])
    """,
    re.X | re.S,
)
_IDENT_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_")


def tokenize(text):
    """Return all tokens of ``text``; raise SQLError at the first lexical error."""
    toks = []
    pos, n = 0, len(text)
    line, line_start = 1, 0

    def fail(msg, at):
        raise SQLError(msg, line, at - line_start + 1)

    while pos < n:
        ch = text[pos]
        if ch == "'":
            i = pos + 1
            while True:
                j = text.find("'", i)
                if j < 0:
                    fail("unterminated string", pos)
                if text.startswith("''", j):
                    i = j + 2
                else:
                    break
            end = j + 1
            toks.append(Tok("str", text[pos + 1:j].replace("''", "'"), line, pos - line_start + 1, pos, end))
        elif text.startswith("/*", pos) and text.find("*/", pos + 2) < 0:
            fail("unterminated comment", pos)
        else:
            m = _TOKEN.match(text, pos)
            if m is None:
                fail(f"unexpected character {ch!r}", pos)
            end = m.end()
            kind = m.lastgroup
            col = pos - line_start + 1
            if kind == "num":
                if end < n and text[end] in _IDENT_CHARS:
                    fail("malformed number", pos)
                s = m.group()
                is_real = any(c in s for c in ".eE")
                toks.append(Tok("real" if is_real else "int", float(s) if is_real else int(s),
                                line, col, pos, end))
            elif kind == "id":
                s = m.group()
                up = s.upper()
                if up in KEYWORDS:
                    toks.append(Tok("kw", up, line, col, pos, end))
                else:
                    toks.append(Tok("id", s, line, col, pos, end))
            elif kind == "op":
                toks.append(Tok("op", m.group(), line, col, pos, end))
        chunk_nl = text.count("\n", pos, end)
        if chunk_nl:
            line += chunk_nl
            line_start = text.rfind("\n", pos, end) + 1
        pos = end
    toks.append(Tok("eof", None, line, n - line_start + 1, n, n))
    return toks
