"""Tokenizer: turns SQL text into a list of Token objects."""
import re

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK
TRANSACTION INTEGER REAL TEXT
""".split())

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_TWO = {"<>": "<>", "!=": "<>", "<=": "<=", ">=": ">=", "||": "||"}
_ONE = set("=<>+-*/%(),.;")


class Token:
    """kind: KW (val upper-case), ID, INT, REAL, STR, OP, EOF; start/end are offsets."""
    __slots__ = ("kind", "val", "start", "end")

    def __init__(self, kind, val, start, end):
        self.kind, self.val, self.start, self.end = kind, val, start, end


def line_col(text, offset):
    """1-based (line, column) of a character offset."""
    line = text.count("\n", 0, offset) + 1
    return line, offset - (text.rfind("\n", 0, offset) + 1) + 1


def lex_error(text, offset, message):
    line, col = line_col(text, offset)
    return SQLError(message, line, col)


def tokenize(text):
    toks = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif c == "-" and text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c == "/" and text.startswith("/*", i):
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
            toks.append(Token("STR", "".join(parts), i, j))
            i = j
        elif c.isascii() and (c.isalpha() or c == "_"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            toks.append(Token("KW", up, i, m.end()) if up in KEYWORDS
                        else Token("ID", word, i, m.end()))
            i = m.end()
        elif c in "0123456789" or (c == "." and text[i + 1:i + 2] in tuple("0123456789")):
            m = _NUMBER.match(text, i)
            j = m.end()
            if j < n and text[j].isascii() and (text[j].isalpha() or text[j] == "_"):
                raise lex_error(text, i, "malformed number")
            s = m.group()
            if s.isdigit():
                try:
                    toks.append(Token("INT", int(s), i, j))
                except ValueError:
                    raise lex_error(text, i, "integer literal too large") from None
            else:
                toks.append(Token("REAL", float(s), i, j))
            i = j
        elif text[i:i + 2] in _TWO:
            toks.append(Token("OP", _TWO[text[i:i + 2]], i, i + 2))
            i += 2
        elif c in _ONE:
            toks.append(Token("OP", c, i, i + 1))
            i += 1
        else:
            raise lex_error(text, i, f"unexpected character {c!r}")
    toks.append(Token("EOF", None, n, n))
    return toks
