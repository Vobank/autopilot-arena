"""Tokenizer. Tokens are tuples (kind, value, start, end)."""
import re
from bisect import bisect_right

from .errors import SQLError

KEYWORDS = frozenset("""SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP
HAVING LIMIT OFFSET DISTINCT ASC DESC JOIN INNER LEFT OUTER ON INSERT INTO VALUES UPDATE SET
DELETE CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT ROLLBACK TRANSACTION
INTEGER REAL TEXT""".split())

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUM = re.compile(r"(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?")
_TWO = ("<>", "!=", "<=", ">=", "||")
_ONE = "=<>+-*/%(),.;"


def tokenize(text):
    """Return (tokens, locate); the last token has kind 'eof'. ``locate(pos)`` -> (line, col)."""
    starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def locate(pos):
        k = bisect_right(starts, pos) - 1
        return k + 1, pos - starts[k] + 1

    def err(msg, pos):
        raise SQLError(msg, *locate(pos))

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
                err("unterminated comment", i)
            i = j + 2
        elif c == "'":
            j, parts = i + 1, []
            while True:
                k = text.find("'", j)
                if k < 0:
                    err("unterminated string", i)
                parts.append(text[j:k])
                if text.startswith("''", k):
                    parts.append("'")
                    j = k + 2
                else:
                    break
            toks.append(("str", "".join(parts), i, k + 1))
            i = k + 1
        elif c.isascii() and (c.isalpha() or c == "_"):
            m = _IDENT.match(text, i)
            word = m.group()
            up = word.upper()
            toks.append(("kw", up, i, m.end()) if up in KEYWORDS else ("id", word, i, m.end()))
            i = m.end()
        elif (c.isascii() and c.isdigit()) or (c == "." and text[i + 1:i + 2].isdigit()
                                               and text[i + 1].isascii()):
            m = _NUM.match(text, i)
            e = m.end()
            if e < n and text[e].isascii() and (text[e].isalpha() or text[e] == "_"):
                err("malformed number", i)
            s = m.group()
            if m.group(2) or "." in s:
                toks.append(("real", float(s), i, e))
            else:
                toks.append(("int", int(s), i, e))
            i = e
        elif text[i:i + 2] in _TWO:
            op = text[i:i + 2]
            toks.append(("op", "<>" if op == "!=" else op, i, i + 2))
            i += 2
        elif c in _ONE:
            toks.append(("op", c, i, i + 1))
            i += 1
        else:
            err(f"unexpected character {c!r}", i)
    toks.append(("eof", None, n, n))
    return toks, locate
