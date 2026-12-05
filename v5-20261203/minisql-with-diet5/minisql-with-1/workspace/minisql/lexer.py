"""Tokenizer: turns SQL text into a list of Token tuples."""
import re
from collections import namedtuple

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT""".split())

# kind: kw | id | int | real | str | op | eof ; start/end are text offsets.
Token = namedtuple("Token", "kind val start end")

_NUM = re.compile(r"(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+|[0-9]+")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TWO = ("<>", "!=", "<=", ">=", "||")
_ONE = "=<>+-*/%(),.;"


def linecol(text, offset):
    """1-based (line, column) of a text offset."""
    line = text.count("\n", 0, offset) + 1
    return line, offset - (text.rfind("\n", 0, offset) + 1) + 1


def error_at(text, offset, message):
    return SQLError(message, *linecol(text, offset))


def tokenize(text):
    """Return all tokens, ending with an 'eof' token; raise SQLError on lexical errors."""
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
                parts.append(text[j:k])
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    j = k + 1
                    break
            toks.append(Token("str", "".join(parts), i, j))
            i = j
        elif c.isascii() and (c.isalpha() or c == "_"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            toks.append(Token("kw", up, i, m.end()) if up in KEYWORDS else Token("id", word, i, m.end()))
            i = m.end()
        elif (c.isascii() and c.isdigit()) or (c == "." and i + 1 < n and text[i + 1].isascii() and text[i + 1].isdigit()):
            m = _NUM.match(text, i)
            s = m.group()
            if m.end() < n and text[m.end()].isascii() and (text[m.end()].isalpha() or text[m.end()] == "_"):
                raise error_at(text, i, "malformed number")
            is_real = any(ch in s for ch in ".eE")
            try:
                value = float(s) if is_real else int(s)
            except ValueError:
                raise error_at(text, i, "number too large") from None
            toks.append(Token("real" if is_real else "int", value, i, m.end()))
            i = m.end()
        elif text[i:i + 2] in _TWO:
            toks.append(Token("op", text[i:i + 2], i, i + 2))
            i += 2
        elif c in _ONE:
            toks.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise error_at(text, i, f"unexpected character {c!r}")
    toks.append(Token("eof", None, n, n))
    return toks
