"""Tokenizer."""
import re
from collections import namedtuple

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION
INTEGER REAL TEXT
""".split())

# kind: kw (val upper-cased), id, int, real, str, op, eof
Token = namedtuple("Token", "kind val start end")

_NUM = re.compile(r"(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+|[0-9]+")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TWO = ("<>", "!=", "<=", ">=", "||")
_ONE = "=<>+-*/%(),.;"
_DIGITS = "0123456789"


def position(text, offset):
    """1-based (line, column) of a character offset."""
    line = text.count("\n", 0, offset) + 1
    return line, offset - text.rfind("\n", 0, offset)


def lex_error(text, offset, message):
    return SQLError(message, *position(text, offset))


def _ascii_word_char(c):
    return c == "_" or ("a" <= c <= "z") or ("A" <= c <= "Z")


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
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    j = k + 1
                    break
            toks.append(Token("str", "".join(parts), i, j))
            i = j
        elif c in _DIGITS or (c == "." and text[i + 1:i + 2] != "" and text[i + 1] in _DIGITS):
            m = _NUM.match(text, i)
            end = m.end()
            if end < n and _ascii_word_char(text[end]):
                raise lex_error(text, i, "malformed number")
            s = m.group()
            is_int = all(ch in _DIGITS for ch in s)
            toks.append(Token("int" if is_int else "real", int(s) if is_int else float(s), i, end))
            i = end
        elif _ascii_word_char(c):
            m = _IDENT.match(text, i)
            s = m.group()
            up = s.upper()
            toks.append(Token("kw", up, i, m.end()) if up in KEYWORDS else Token("id", s, i, m.end()))
            i = m.end()
        elif text[i:i + 2] in _TWO:
            op = text[i:i + 2]
            toks.append(Token("op", "<>" if op == "!=" else op, i, i + 2))
            i += 2
        elif c in _ONE:
            toks.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise lex_error(text, i, f"unexpected character {c!r}")
    toks.append(Token("eof", None, n, n))
    return toks
