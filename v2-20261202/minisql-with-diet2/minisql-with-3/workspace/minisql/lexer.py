"""Tokenizer: turns SQL text into a list of tokens."""

import bisect
import re
import sys
from collections import namedtuple

from .errors import SQLError

if hasattr(sys, "set_int_max_str_digits"):  # integers are arbitrary precision
    sys.set_int_max_str_digits(0)

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT OFFSET
DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE
DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT
""".split())

# kind: kw | id | int | real | str | op | eof
Token = namedtuple("Token", "kind value line col start end")

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"[0-9]+\.?[0-9]*(?:[eE][+-]?[0-9]+)?|\.[0-9]+(?:[eE][+-]?[0-9]+)?")
_TWO_CHAR = ("<>", "!=", "<=", ">=", "||")
_ONE_CHAR = "=<>+-*/%(),.;"


class _Locator:
    def __init__(self, text):
        self.starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]

    def __call__(self, pos):
        line = bisect.bisect_right(self.starts, pos)
        return line, pos - self.starts[line - 1] + 1


def tokenize(text):
    """Return all tokens, ending with an 'eof' token. Raises SQLError."""
    locate = _Locator(text)
    toks = []
    n = len(text)

    def fail(pos, msg):
        raise SQLError(msg, *locate(pos))

    def add(kind, value, start, end):
        toks.append(Token(kind, value, *locate(start), start, end))

    i = 0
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
                fail(i, "unterminated comment")
            i = j + 2
        elif c.isascii() and (c.isalpha() or c == "_"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            if up in KEYWORDS:
                add("kw", up, i, m.end())
            else:
                add("id", word, i, m.end())
            i = m.end()
        elif ("0" <= c <= "9") or (c == "." and i + 1 < n and "0" <= text[i + 1] <= "9"):
            m = _NUMBER.match(text, i)
            s = m.group()
            e = m.end()
            if e < n and text[e].isascii() and (text[e].isalpha() or text[e] == "_"):
                fail(i, "malformed number")
            if s.isdigit():
                add("int", int(s), i, e)
            else:
                add("real", float(s), i, e)
            i = e
        elif c == "'":
            parts = []
            j = i + 1
            while True:
                k = text.find("'", j)
                if k < 0:
                    fail(i, "unterminated string")
                parts.append(text[j:k])
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    j = k + 1
                    break
            add("str", "".join(parts), i, j)
            i = j
        elif text[i:i + 2] in _TWO_CHAR:
            op = text[i:i + 2]
            add("op", "<>" if op == "!=" else op, i, i + 2)
            i += 2
        elif c in _ONE_CHAR:
            add("op", c, i, i + 1)
            i += 1
        else:
            fail(i, f"unexpected character {c!r}")
    add("eof", None, n, n)
    return toks
