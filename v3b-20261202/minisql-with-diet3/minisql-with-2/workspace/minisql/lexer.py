"""Tokenizer: turns SQL text into a list of Token objects."""

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT
OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE
CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION
INTEGER REAL TEXT
""".split())

WHITESPACE = " \t\r\n"
DIGITS = "0123456789"
ID_START = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_"
ID_CHARS = ID_START + DIGITS
TWO_CHAR_OPS = ("<>", "!=", "<=", ">=", "||")
ONE_CHAR_OPS = "=<>+-*/%(),.;"


class Token:
    """kind: kw, id, int, real, str, op or eof. ``start``/``end`` are text offsets."""

    __slots__ = ("kind", "value", "start", "end")

    def __init__(self, kind, value, start, end):
        self.kind = kind
        self.value = value
        self.start = start
        self.end = end


def position(text, offset):
    """1-based (line, column) of a text offset."""
    line = text.count("\n", 0, offset) + 1
    column = offset - text.rfind("\n", 0, offset)
    return line, column


def lex_error(text, offset, message):
    line, column = position(text, offset)
    return SQLError(message, line, column)


def tokenize(text):
    tokens = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in WHITESPACE:
            i += 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                raise lex_error(text, i, "unterminated comment")
            i = j + 2
        elif c in ID_START:
            j = i + 1
            while j < n and text[j] in ID_CHARS:
                j += 1
            word = text[i:j]
            if word.upper() in KEYWORDS:
                tokens.append(Token("kw", word.upper(), i, j))
            else:
                tokens.append(Token("id", word, i, j))
            i = j
        elif c in DIGITS or (c == "." and i + 1 < n and text[i + 1] in DIGITS):
            i = _number(text, i, tokens)
        elif c == "'":
            i = _string(text, i, tokens)
        elif text[i:i + 2] in TWO_CHAR_OPS:
            op = text[i:i + 2]
            tokens.append(Token("op", "<>" if op == "!=" else op, i, i + 2))
            i += 2
        elif c in ONE_CHAR_OPS:
            tokens.append(Token("op", c, i, i + 1))
            i += 1
        else:
            raise lex_error(text, i, f"unexpected character {c!r}")
    tokens.append(Token("eof", None, n, n))
    return tokens


def _number(text, start, tokens):
    n = len(text)
    j = start
    while j < n and text[j] in DIGITS:
        j += 1
    is_real = False
    if j < n and text[j] == ".":
        is_real = True
        j += 1
        while j < n and text[j] in DIGITS:
            j += 1
    if j < n and text[j] in "eE":
        k = j + 1
        if k < n and text[k] in "+-":
            k += 1
        if k < n and text[k] in DIGITS:
            while k < n and text[k] in DIGITS:
                k += 1
            j = k
            is_real = True
    if j < n and text[j] in ID_START:
        raise lex_error(text, start, "invalid number")
    lexeme = text[start:j]
    if is_real:
        tokens.append(Token("real", float(lexeme), start, j))
    else:
        tokens.append(Token("int", int(lexeme), start, j))
    return j


def _string(text, start, tokens):
    n = len(text)
    parts = []
    i = start + 1
    while True:
        j = text.find("'", i)
        if j < 0:
            raise lex_error(text, start, "unterminated string")
        parts.append(text[i:j])
        if j + 1 < n and text[j + 1] == "'":
            parts.append("'")
            i = j + 2
        else:
            tokens.append(Token("str", "".join(parts), start, j + 1))
            return j + 1
