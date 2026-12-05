"""Tokenizer: turns SQL text into a list of tokens.

A token is a tuple ``(kind, value, start, end)`` where kind is one of
``kw`` (value upper-cased), ``id`` (value as written), ``int``, ``real``,
``str``, ``op`` and ``eof``; ``start``/``end`` are character offsets.
"""
import bisect
import re
import string

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING
LIMIT OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES
UPDATE SET DELETE CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN
COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT
""".split())

_TOKEN = re.compile(r"""
 (?P<ws>[ \t\r\n]+)
|(?P<lc>--[^\n]*)
|(?P<bc>/\*.*?\*/)
|(?P<num>(?:[0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)(?:[eE][+-]?[0-9]+)?)
|(?P<id>[A-Za-z_][A-Za-z0-9_]*)
|(?P<op><>|!=|<=|>=|\|\||[=<>+\-*/%(),.;])
""", re.X | re.S)


_IDENT_START = string.ascii_letters + "_"


class Source:
    """SQL text plus offset -> (line, column) conversion."""

    def __init__(self, text):
        self.text = text
        self._newlines = [i for i, ch in enumerate(text) if ch == "\n"]

    def pos(self, offset):
        idx = bisect.bisect_left(self._newlines, offset)
        line_start = self._newlines[idx - 1] + 1 if idx else 0
        return idx + 1, offset - line_start + 1

    def error(self, message, offset):
        return SQLError(message, *self.pos(offset))


def _string_end(text, start):
    """Offset just after the string literal opening at ``start``, or -1."""
    i = start + 1
    while True:
        j = text.find("'", i)
        if j < 0:
            return -1
        if text.startswith("''", j):
            i = j + 2
        else:
            return j + 1


def tokenize(src):
    """Tokenize the whole text; the first lexical error (by position) is raised."""
    text = src.text
    tokens = []
    pos, n = 0, len(text)
    while pos < n:
        if text[pos] == "'":
            end = _string_end(text, pos)
            if end < 0:
                raise src.error("unterminated string", pos)
            tokens.append(("str", text[pos + 1:end - 1].replace("''", "'"), pos, end))
            pos = end
            continue
        m = _TOKEN.match(text, pos)
        if text.startswith("/*", pos) and (m is None or m.lastgroup != "bc"):
            raise src.error("unterminated comment", pos)
        if m is None:
            raise src.error(f"unexpected character {text[pos]!r}", pos)
        kind, end = m.lastgroup, m.end()
        if kind == "id":
            word = m.group()
            up = word.upper()
            tokens.append(("kw", up, pos, end) if up in KEYWORDS else ("id", word, pos, end))
        elif kind == "num":
            if end < n and text[end] in _IDENT_START:
                raise src.error("malformed number", pos)
            lit = m.group()
            is_real = any(c in lit for c in ".eE")
            tokens.append(("real" if is_real else "int", lit, pos, end))
        elif kind == "str":
            tokens.append(("str", m.group()[1:-1].replace("''", "'"), pos, end))
        elif kind == "op":
            tokens.append(("op", m.group(), pos, end))
        pos = end
    tokens.append(("eof", None, n, n))
    return tokens
