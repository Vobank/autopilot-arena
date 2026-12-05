"""Line-oriented parser producing the section/entry model."""

import re

from .errors import ParseError
from .quoting import WS, QuoteError, read_quoted

KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
SECTION_RE = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")


_ASCII_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def fold_key(key):
    """Case-fold a key: ASCII letters only (``str.lower`` also maps U+212A)."""
    return key.translate(_ASCII_LOWER)


class Entry:
    """One key with its value fragments and physical line span (inclusive)."""

    __slots__ = ("key", "fragments", "start", "end")

    def __init__(self, key, fragments, start, end):
        self.key = key
        self.fragments = fragments
        self.start = start
        self.end = end

    @property
    def raw(self):
        return "\n".join(self.fragments)


class Parsed:
    """Parse result: sections -> {lowercase key: Entry}, plus layout info."""

    def __init__(self):
        self.sections = {}
        self.header_end = {}
        self.eof_backslash = False


def split_lines(text):
    """Normalise text into physical lines; returns ``(lines, trailing_newline)``."""
    if text[:1] == "﻿":
        text = text[1:]
    if not text:
        return [], False
    parts = text.split("\n")
    for i in range(len(parts) - 1):
        if parts[i].endswith("\r"):
            parts[i] = parts[i][:-1]
    trailing = parts[-1] == ""
    if trailing:
        parts.pop()
    return parts, trailing


def _odd_backslashes(text):
    return (len(text) - len(text.rstrip("\\"))) % 2 == 1


def _first_non_ws(s, start=0):
    for i in range(start, len(s)):
        if s[i] not in WS:
            return i
    return None


def _parse_fragment(t, p, lineno):
    """Parse a value fragment of logical line ``t`` starting at index ``p``.

    Returns ``(value, has_text)``.
    """
    q = _first_non_ws(t, p)
    if q is None:
        return "", False
    if t[q] == '"':
        try:
            value, after = read_quoted(t, q)
        except QuoteError as e:
            raise ParseError(e.message, lineno, e.index + 1) from None
        k = _first_non_ws(t, after)
        if k is not None and (k == after or t[k] not in ";#"):
            raise ParseError("unexpected text after closing quote", lineno, k + 1)
        return value, True
    end = len(t)
    for j in range(q, len(t)):
        if t[j] in ";#" and j > 0 and t[j - 1] in WS:
            end = j
            break
    value = t[q:end].rstrip(WS)
    return value, bool(value)


def parse(lines):
    """Parse physical ``lines`` into a :class:`Parsed` model."""
    doc = Parsed()
    current = ""
    last = None
    n = len(lines)
    i = 0
    while i < n:
        first = lines[i].lstrip(WS)
        if not first or first[0] in ";#":
            last = None
            i += 1
            continue
        start = end = i
        text = lines[i]
        while _odd_backslashes(text):
            text = text[:-1]
            if end + 1 < n:
                end += 1
                text += lines[end].lstrip(WS)
            else:
                doc.eof_backslash = True
                break
        i = end + 1
        lineno = start + 1
        head = text[:1]
        if head and head in WS:
            if last is None:
                k = _first_non_ws(text)
                raise ParseError("unexpected indentation", lineno,
                                 (len(text) if k is None else k) + 1)
            value, _ = _parse_fragment(text, 0, lineno)
            last.fragments.append(value)
            last.end = end
        elif head == "[":
            close = text.find("]")
            if close < 0:
                raise ParseError("unterminated section header", lineno, 1)
            if not SECTION_RE.fullmatch(text[1:close]):
                raise ParseError("invalid section name", lineno, 2)
            k = _first_non_ws(text, close + 1)
            if k is not None and (k == close + 1 or text[k] not in ";#"):
                raise ParseError("unexpected text after section header",
                                 lineno, k + 1)
            current = text[1:close]
            doc.sections.setdefault(current, {})
            doc.header_end[current] = end
            last = None
        else:
            eq = text.find("=")
            if eq < 0:
                raise ParseError("expected 'key = value'", lineno, 1)
            key = text[:eq].rstrip(WS)
            if not KEY_RE.fullmatch(key):
                raise ParseError("invalid key", lineno, 1)
            entries = doc.sections.setdefault(current, {})
            if fold_key(key) in entries:
                raise ParseError(f"duplicate key {key!r}", lineno, 1)
            value, has_text = _parse_fragment(text, eq + 1, lineno)
            last = Entry(key, [value] if has_text else [], start, end)
            entries[fold_key(key)] = last
    return doc
