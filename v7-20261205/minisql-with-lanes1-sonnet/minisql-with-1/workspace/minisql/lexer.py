"""Tokenizer for minisql."""

import bisect
import re

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT
""".split())

_NUMBER = re.compile(r"(?:[0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)(?:[eE][+-]?[0-9]+)?")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TWO_CHAR = ("<>", "!=", "<=", ">=", "||")
_ONE_CHAR = "=<>+-*/%(),.;"


class Token:
    """kind: kw, id, int, real, str, op or eof; ``value`` is normalised."""

    __slots__ = ("kind", "value", "line", "column", "start", "end")

    def __init__(self, kind, value, line, column, start, end):
        self.kind = kind
        self.value = value
        self.line = line
        self.column = column
        self.start = start
        self.end = end


class _Positions:
    def __init__(self, text):
        self.newlines = [i for i, c in enumerate(text) if c == "\n"]

    def at(self, index):
        k = bisect.bisect_left(self.newlines, index)
        line_start = self.newlines[k - 1] + 1 if k else 0
        return k + 1, index - line_start + 1


def tokenize(text):
    """Return the list of tokens, ending with an ``eof`` token."""
    pos = _Positions(text)
    tokens = []
    n = len(text)
    i = 0

    def fail(index, message):
        line, col = pos.at(index)
        raise SQLError(message, line, col)

    def add(kind, value, start, end):
        line, col = pos.at(start)
        tokens.append(Token(kind, value, line, col, start, end))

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
        elif "0" <= c <= "9" or (c == "." and i + 1 < n and "0" <= text[i + 1] <= "9"):
            m = _NUMBER.match(text, i)
            lit = m.group()
            j = m.end()
            if j < n and (text[j] == "_" or ("a" <= text[j] <= "z") or ("A" <= text[j] <= "Z")):
                fail(i, "malformed number")
            if "." in lit or "e" in lit or "E" in lit:
                add("real", float(lit), i, j)
            else:
                try:
                    add("int", int(lit), i, j)
                except ValueError:
                    fail(i, "integer literal too large")
            i = j
        elif c == "_" or ("a" <= c <= "z") or ("A" <= c <= "Z"):
            m = _IDENT.match(text, i)
            word = m.group()
            if word.upper() in KEYWORDS:
                add("kw", word.upper(), i, m.end())
            else:
                add("id", word, i, m.end())
            i = m.end()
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
    line, col = pos.at(n)
    tokens.append(Token("eof", None, line, col, n, n))
    return tokens
