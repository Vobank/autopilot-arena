"""Line-oriented parser producing the document model."""

import re

from .errors import ParseError
from .quoting import WS, QuoteError, read_quoted

SECTION_RE = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Entry:
    """A key with its decoded value and the physical lines (0-based) it spans."""

    def __init__(self, key, first, last):
        self.key = key
        self.first = first
        self.last = last
        self.parts = []

    @property
    def value(self):
        return "\n".join(self.parts)


class Document:
    def __init__(self):
        self.data = {}      # section -> {lowercase key: Entry}, in order of appearance
        self.headers = {}   # section -> last physical line of its latest header


def normalize(text):
    if text.startswith("﻿"):
        text = text[1:]
    return text.replace("\r\n", "\n")


def split_lines(text):
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def _odd_backslashes(s):
    return (len(s) - len(s.rstrip("\\"))) % 2 == 1


def _logical_lines(lines):
    """Yield ``(first, last, text)`` per logical line, or ``None`` per blank/comment line."""
    n = len(lines)
    i = 0
    while i < n:
        line = lines[i]
        stripped = line.lstrip(WS)
        if not stripped or stripped[0] in ";#":
            yield None
            i += 1
            continue
        first, text, piece = i, line, line
        while _odd_backslashes(piece):
            text = text[:-1]
            if i + 1 >= n:
                break
            i += 1
            piece = lines[i].lstrip(WS)
            text += piece
        yield first, i, text
        i += 1


def _parse_value(text, pos, lineno):
    """Parse a value fragment from ``text[pos:]``; returns ``(value, has_text)``."""
    n = len(text)
    while pos < n and text[pos] in WS:
        pos += 1
    if pos >= n:
        return "", False
    if text[pos] == '"':
        try:
            value, end = read_quoted(text, pos)
        except QuoteError as e:
            raise ParseError(e.message, lineno, e.index + 1) from None
        k = end
        while k < n and text[k] in WS:
            k += 1
        if k < n and not (text[k] in ";#" and k > end):
            raise ParseError("unexpected text after quoted value", lineno, k + 1)
        return value, True
    end = n
    for k in range(pos, n):
        if text[k] in ";#" and text[k - 1] in WS:
            end = k
            break
    value = text[pos:end].rstrip(WS)
    return value, bool(value)


def _parse_header(text, lineno):
    close = text.find("]")
    if close < 0:
        raise ParseError("unterminated section header", lineno, 1)
    name = text[1:close]
    if not SECTION_RE.fullmatch(name):
        raise ParseError("invalid section name", lineno, 2)
    k = close + 1
    while k < len(text) and text[k] in WS:
        k += 1
    if k < len(text) and not (text[k] in ";#" and k > close + 1):
        raise ParseError("unexpected text after section header", lineno, k + 1)
    return name


def parse(lines):
    doc = Document()
    section = ""
    current = None
    for item in _logical_lines(lines):
        if item is None:
            current = None
            continue
        first, last, text = item
        lineno = first + 1
        if text[0] in WS:
            if current is None:
                indent = len(text) - len(text.lstrip(WS))
                raise ParseError("unexpected indentation", lineno, indent + 1)
            value, _ = _parse_value(text, 0, lineno)
            current.parts.append(value)
            current.last = last
        elif text[0] == "[":
            section = _parse_header(text, lineno)
            doc.data.setdefault(section, {})
            doc.headers[section] = last
            current = None
        else:
            eq = text.find("=")
            if eq < 0:
                raise ParseError("expected 'key = value'", lineno, 1)
            key = text[:eq].rstrip(WS)
            if not KEY_RE.fullmatch(key):
                raise ParseError("invalid key", lineno, 1)
            entries = doc.data.setdefault(section, {})
            if key.lower() in entries:
                raise ParseError(f"duplicate key {key!r}", lineno, 1)
            value, has_text = _parse_value(text, eq + 1, lineno)
            current = Entry(key, first, last)
            if has_text:
                current.parts.append(value)
            entries[key.lower()] = current
    return doc
