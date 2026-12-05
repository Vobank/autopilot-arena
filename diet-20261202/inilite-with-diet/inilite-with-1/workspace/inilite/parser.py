"""Line-oriented parser producing sections and entries with source spans."""

import re

from .errors import ParseError
from .quoting import WS, QuoteError, read_quoted

SECTION_NAME = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*")
KEY_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Entry:
    """A key; ``start``/``end`` are its inclusive physical line indexes."""

    def __init__(self, key, section, start):
        self.key = key
        self.section = section
        self.start = self.end = start
        self.fragments = []

    @property
    def value(self):
        return "\n".join(self.fragments)


class Section:
    def __init__(self, name):
        self.name = name
        self.entries = {}  # lower-cased key -> Entry, in file order
        self.header_end = None  # physical index of the last header line


def split_lines(text):
    """Normalise BOM and CRLF, returning physical lines (no ``\\n``)."""
    if text.startswith("﻿"):
        text = text[1:]
    lines = text.split("\n")
    last = len(lines) - 1
    return [ln[:-1] if i < last and ln.endswith("\r") else ln
            for i, ln in enumerate(lines)]


def is_skippable(line):
    s = line.lstrip(WS)
    return not s or s[0] in ";#"


def _logical_lines(lines):
    """Yield ``(first physical index, last physical index, text)``."""
    i, n = 0, len(lines)
    while i < n:
        start, text = i, lines[i]
        if not is_skippable(text):
            while (len(text) - len(text.rstrip("\\"))) % 2 == 1:
                text = text[:-1]
                if i + 1 >= n:
                    break
                i += 1
                text += lines[i].lstrip(WS)
        yield start, i, text
        i += 1


def _fragment(text, start, lineno):
    """Parse the value fragment at ``text[start:]``.

    Returns ``(value, has_text)``; ``has_text`` is False for an empty
    fragment (nothing, or only a comment).
    """
    n = len(text)
    while start < n and text[start] in WS:
        start += 1
    if start < n and text[start] == '"':
        try:
            value, end = read_quoted(text, start)
        except QuoteError as e:
            raise ParseError(lineno, e.pos + 1, str(e)) from None
        j = end
        while j < n and text[j] in WS:
            j += 1
        if j < n and (j == end or text[j] not in ";#"):
            raise ParseError(lineno, j + 1, "unexpected text after closing quote")
        return value, True
    end = n
    for p in range(start, n):
        if text[p] in ";#" and text[p - 1] in WS:
            end = p
            break
    return text[start:end].rstrip(WS), end > start


def parse(lines):
    """Parse physical ``lines`` into an ordered ``{name: Section}`` dict."""
    sections = {}
    current = None  # section being filled
    entry = None  # key line that indentation may continue
    for start, end, text in _logical_lines(lines):
        lineno = start + 1
        if is_skippable(lines[start]):
            entry = None
        elif not text:
            raise ParseError(lineno, 1, "expected 'key = value'")
        elif text[0] in WS:
            if entry is None:
                col = len(text) - len(text.lstrip(WS)) + 1
                raise ParseError(lineno, col, "unexpected indentation")
            value, _ = _fragment(text, 0, lineno)
            entry.fragments.append(value)
            entry.end = end
        elif text[0] == "[":
            entry = None
            current = _header(text, lineno, end, sections)
        else:
            if current is None:
                current = sections.setdefault("", Section(""))
            entry = _key_line(text, lineno, start, end, current)
    return sections


def _header(text, lineno, end, sections):
    close = text.find("]")
    if close < 0:
        raise ParseError(lineno, 1, "unterminated section header")
    name = text[1:close]
    if not SECTION_NAME.fullmatch(name):
        raise ParseError(lineno, 2, "invalid section name")
    rest = text[close + 1:].lstrip(WS)
    if rest and rest[0] not in ";#":
        raise ParseError(lineno, len(text) - len(rest) + 1,
                         "unexpected text after section header")
    section = sections.setdefault(name, Section(name))
    section.header_end = end
    return section


def _key_line(text, lineno, start, end, section):
    eq = text.find("=")
    if eq < 0:
        raise ParseError(lineno, 1, "expected 'key = value'")
    key = text[:eq].rstrip(WS)
    if not KEY_NAME.fullmatch(key):
        raise ParseError(lineno, 1, "invalid key")
    if key.lower() in section.entries:
        raise ParseError(lineno, 1, f"duplicate key {key!r}")
    entry = Entry(key, section.name, start)
    entry.end = end
    value, has_text = _fragment(text, eq + 1, lineno)
    if has_text:
        entry.fragments.append(value)
    section.entries[key.lower()] = entry
    return entry
