"""Tokenizer."""
import re
from collections import namedtuple

from .errors import SQLError

KEYWORDS = frozenset("""
SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT OFFSET
DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE
DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION INTEGER REAL TEXT
""".split())

# kind: int | real | str | id | kw | op | eof ; value: parsed value (ids lower-cased,
# keywords upper-cased); text: source text; start/end: offsets into the source.
Token = namedtuple("Token", "kind value text line col start end")

_NUM = re.compile(r"(?:[0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)(?:[eE][+-]?[0-9]+)?")
_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TWO = ("<>", "!=", "<=", ">=", "||")
_ONE = "=<>+-*/%(),.;"


def tokenize(sql):
    """Return the token list (ending with an ``eof`` token) or raise SQLError."""
    toks = []
    i, n, line, ls = 0, len(sql), 1, 0
    while i < n:
        c = sql[i]
        if c in " \t\r":
            i += 1
            continue
        if c == "\n":
            i += 1
            line += 1
            ls = i
            continue
        col = i - ls + 1
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            continue
        if sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            if j < 0:
                raise SQLError("unterminated comment", line, col)
            seg = sql[i:j + 2]
            if "\n" in seg:
                line += seg.count("\n")
                ls = i + seg.rfind("\n") + 1
            i = j + 2
            continue
        if c == "'":
            j, buf = i + 1, []
            while True:
                k = sql.find("'", j)
                if k < 0:
                    raise SQLError("unterminated string", line, col)
                buf.append(sql[j:k])
                if sql.startswith("''", k):
                    buf.append("'")
                    j = k + 2
                else:
                    break
            val = "".join(buf)
            toks.append(Token("str", val, sql[i:k + 1], line, col, i, k + 1))
            seg = sql[i:k + 1]
            if "\n" in seg:
                line += seg.count("\n")
                ls = i + seg.rfind("\n") + 1
            i = k + 1
            continue
        if c in "0123456789" or (c == "." and sql[i + 1:i + 2] in tuple("0123456789")):
            m = _NUM.match(sql, i)
            e = m.end()
            if e < n and (sql[e] == "_" or ("a" <= sql[e].lower() <= "z" and sql[e].isascii())):
                raise SQLError("malformed number", line, col)
            text = m.group()
            if "." in text or "e" in text or "E" in text:
                toks.append(Token("real", float(text), text, line, col, i, e))
            else:
                try:
                    toks.append(Token("int", int(text), text, line, col, i, e))
                except ValueError:
                    raise SQLError("integer literal too large", line, col) from None
            i = e
            continue
        m = _ID.match(sql, i)
        if m:
            text = m.group()
            up = text.upper()
            if up in KEYWORDS:
                toks.append(Token("kw", up, text, line, col, i, m.end()))
            else:
                toks.append(Token("id", text.lower(), text, line, col, i, m.end()))
            i = m.end()
            continue
        two = sql[i:i + 2]
        if two in _TWO:
            toks.append(Token("op", "<>" if two == "!=" else two, two, line, col, i, i + 2))
            i += 2
            continue
        if c in _ONE:
            toks.append(Token("op", c, c, line, col, i, i + 1))
            i += 1
            continue
        raise SQLError(f"unexpected character {c!r}", line, col)
    toks.append(Token("eof", None, "", line, n - ls + 1, n, n))
    return toks
