"""Tokenizer: turns SQL text into a list of tokens (ending with EOF)."""
import bisect
import re
import sys

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT
""".split())

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)  # INTEGER literals have arbitrary precision

_NUMBER = re.compile(r"([0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)([eE][+-]?[0-9]+)?")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TWO_CHAR = ("<>", "!=", "<=", ">=", "||")
_ONE_CHAR = "=<>+-*/%(),.;"
_WHITESPACE = " \t\r\n"


class Token:
    """kind is KW, ID, INT, REAL, STR, OP or EOF; start/end are text offsets."""

    __slots__ = ("kind", "val", "line", "col", "start", "end")

    def __init__(self, kind, val, line, col, start, end):
        self.kind, self.val = kind, val
        self.line, self.col, self.start, self.end = line, col, start, end


class _Positions:
    def __init__(self, text):
        self.newlines = [i for i, c in enumerate(text) if c == "\n"]

    def at(self, i):
        k = bisect.bisect_left(self.newlines, i)
        line_start = self.newlines[k - 1] + 1 if k else 0
        return k + 1, i - line_start + 1


def tokenize(text):
    """Return all tokens of ``text``; raise SQLError at the first lexical error."""
    pos = _Positions(text)
    toks = []
    n = len(text)
    i = 0

    def fail(msg, at):
        line, col = pos.at(at)
        raise SQLError(msg, line, col)

    def add(kind, val, start, end):
        line, col = pos.at(start)
        toks.append(Token(kind, val, line, col, start, end))

    while i < n:
        c = text[i]
        if c in _WHITESPACE:
            i += 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                fail("unterminated comment", i)
            i = j + 2
        elif c.isascii() and (c.isalpha() or c == "_"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            if up in KEYWORDS:
                add("KW", up, i, m.end())
            else:
                add("ID", word, i, m.end())
            i = m.end()
        elif c in "0123456789" or (c == "." and text[i + 1:i + 2] in tuple("0123456789")):
            m = _NUMBER.match(text, i)
            end = m.end()
            if end < n and text[end].isascii() and (text[end].isalpha() or text[end] == "_"):
                fail("malformed number", i)
            raw = m.group()
            if m.group(2) or "." in m.group(1):
                add("REAL", float(raw), i, end)
            else:
                add("INT", int(raw), i, end)
            i = end
        elif c == "'":
            parts = []
            j = i + 1
            while True:
                k = text.find("'", j)
                if k < 0:
                    fail("unterminated string", i)
                parts.append(text[j:k])
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    break
            add("STR", "".join(parts), i, k + 1)
            i = k + 1
        elif text[i:i + 2] in _TWO_CHAR:
            op = text[i:i + 2]
            add("OP", "<>" if op == "!=" else op, i, i + 2)
            i += 2
        elif c in _ONE_CHAR:
            add("OP", c, i, i + 1)
            i += 1
        else:
            fail(f"unexpected character {c!r}", i)
    line, col = pos.at(n)
    toks.append(Token("EOF", None, line, col, n, n))
    return toks
