"""Tokenizer: turns SQL text into a list of Token objects."""
import re
from collections import namedtuple

from .errors import SQLError

KEYWORDS = frozenset("""SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP
HAVING LIMIT OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET
DELETE CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION
INTEGER REAL TEXT""".split())

# kind: kw (value upper-case), id (value as written), int, real, str, op, eof
Token = namedtuple("Token", "kind value line col start end")

_TOKEN_RE = re.compile(r"""
  (?P<ws>[ \t\r\n]+)
 |(?P<lc>--[^\n]*)
 |(?P<bc>/\*.*?\*/)
 |(?P<real>(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+)
 |(?P<int>[0-9]+)
 |(?P<id>[A-Za-z_][A-Za-z0-9_]*)
 |(?P<str>'(?:[^']|'')*')
 |(?P<op><>|!=|<=|>=|\|\||[=<>+\-*/%(),.;])
""", re.X | re.S)


def _pos(text, idx):
    line = text.count("\n", 0, idx) + 1
    return line, idx - (text.rfind("\n", 0, idx) + 1) + 1


def tokenize(text):
    """Return all tokens, ending with an ``eof`` token; raise SQLError on a lexical error."""
    tokens = []
    i, n = 0, len(text)
    while i < n:
        m = _TOKEN_RE.match(text, i)
        if m is None or (m.lastgroup == "op" and text.startswith("/*", i)):
            if text[i] == "'":
                msg = "unterminated string"
            elif text.startswith("/*", i):
                msg = "unterminated comment"
            else:
                msg = f"unexpected character {text[i]!r}"
            raise SQLError(msg, *_pos(text, i))
        kind, s, e = m.lastgroup, m.start(), m.end()
        i = e
        if kind in ("ws", "lc", "bc"):
            continue
        val = m.group()
        if kind in ("int", "real") and e < n and (text[e].isascii() and (text[e].isalpha() or text[e] == "_")):
            raise SQLError("malformed number", *_pos(text, s))
        if kind == "int":
            val = int(val)
        elif kind == "real":
            val = float(val)
        elif kind == "str":
            val = val[1:-1].replace("''", "'")
        elif kind == "id" and val.upper() in KEYWORDS:
            kind, val = "kw", val.upper()
        tokens.append(Token(kind, val, *_pos(text, s), s, e))
    tokens.append(Token("eof", None, *_pos(text, n), n, n))
    return tokens
