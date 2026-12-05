"""Text -> document model (physical lines plus keys per section)."""
import re

from ._quoting import WS, QuoteError, read_quoted
from .errors import ParseError

NAME_RE = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Entry:
    """One key with its value fragments and physical line span (0-based)."""

    def __init__(self, key, start, end):
        self.key = key
        self.start = start
        self.end = end
        self.fragments = []

    @property
    def value(self):
        return "\n".join(self.fragments)


class Section:
    def __init__(self):
        self.entries = {}  # lower-cased key -> Entry, in file order
        self.header_end = None  # last physical line of the latest header


def split_lines(text):
    """Normalise BOM/CRLF; return (physical lines, ends with newline)."""
    if text.startswith("﻿"):
        text = text[1:]
    if text == "":
        return [], False
    segs = text.split("\n")
    for k in range(len(segs) - 1):
        if segs[k].endswith("\r"):
            segs[k] = segs[k][:-1]
    final_nl = segs[-1] == ""
    if final_nl:
        segs.pop()
    return segs, final_nl


def _skip_ws(t, p):
    while p < len(t) and t[p] in WS:
        p += 1
    return p


def _odd_backslashes(s):
    return (len(s) - len(s.rstrip("\\"))) % 2 == 1


def _parse_fragment(t, p, lineno):
    """Parse a value starting at t[p] (non-ws or end) -> (value, has_text)."""
    if p >= len(t):
        return "", False
    if t[p] == '"':
        try:
            value, end = read_quoted(t, p)
        except QuoteError as e:
            raise ParseError(e.message, lineno, e.index + 1) from None
        q = _skip_ws(t, end)
        if q < len(t) and not (q > end and t[q] in ";#"):
            raise ParseError("unexpected text after closing quote", lineno, q + 1)
        return value, True
    i = p
    while i < len(t) and not (t[i] in ";#" and t[i - 1] in WS):
        i += 1
    value = t[p:i].rstrip(WS)
    return value, bool(value)


def _logical_lines(lines):
    """Yield (start, end, text) per logical line; text is None for blank/comment."""
    n, i = len(lines), 0
    while i < n:
        line = lines[i]
        s = line.lstrip(WS)
        if not s or s[0] in ";#":
            yield i, i, None
            i += 1
            continue
        start, piece, t = i, line, line
        while _odd_backslashes(piece):
            t = t[:-1]
            if i + 1 >= n:
                break
            i += 1
            piece = lines[i].lstrip(WS)
            t += piece
        yield start, i, t
        i += 1


def _parse_header(t, lineno):
    close = t.find("]")
    if close < 0:
        raise ParseError("unterminated section header", lineno, 1)
    name = t[1:close]
    if not NAME_RE.fullmatch(name):
        raise ParseError("invalid section name", lineno, 2)
    q = _skip_ws(t, close + 1)
    if q < len(t) and t[q] not in ";#":
        raise ParseError("unexpected text after section header", lineno, q + 1)
    return name


def parse(text):
    """Return (lines, final_newline, {section name: Section})."""
    lines, final_nl = split_lines(text)
    sections = {}
    section = None
    entry = None
    for start, end, t in _logical_lines(lines):
        lineno = start + 1
        if t is None:
            entry = None
        elif t[:1] and t[0] in WS:
            p = _skip_ws(t, 0)
            if entry is None:
                raise ParseError("unexpected indentation", lineno, p + 1)
            entry.fragments.append(_parse_fragment(t, p, lineno)[0])
            entry.end = end
        elif t[:1] == "[":
            section = sections.setdefault(_parse_header(t, lineno), Section())
            section.header_end = end
            entry = None
        else:
            eq = t.find("=")
            if eq < 0:
                raise ParseError("expected 'key = value'", lineno, 1)
            key = t[:eq].rstrip(WS)
            if not KEY_RE.fullmatch(key):
                raise ParseError("invalid key", lineno, 1)
            if section is None:
                section = sections.setdefault("", Section())
            if key.lower() in section.entries:
                raise ParseError(f"duplicate key {key!r}", lineno, 1)
            value, has_text = _parse_fragment(t, _skip_ws(t, eq + 1), lineno)
            entry = Entry(key, start, end)
            if has_text:
                entry.fragments.append(value)
            section.entries[key.lower()] = entry
    return lines, final_nl, sections
