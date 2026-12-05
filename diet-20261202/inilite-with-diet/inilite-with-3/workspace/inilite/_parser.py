"""Document parser: physical lines -> logical lines -> sections and entries."""

import re

from ._text import WS, QuoteError, read_quoted
from .errors import ParseError

SECTION_RE = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Entry:
    """A key with its raw value and the physical lines [start, end) it covers."""

    __slots__ = ("key", "raw", "start", "end")

    def __init__(self, key, raw, start, end):
        self.key, self.raw, self.start, self.end = key, raw, start, end


class Section:
    __slots__ = ("entries", "header_end")

    def __init__(self):
        self.entries = {}       # lower-cased key -> Entry, in file order
        self.header_end = None  # end of the last header line, if any


def split_lines(text):
    """Normalise BOM/CRLF and return the real physical lines."""
    if text.startswith("﻿"):
        text = text[1:]
    lines = text.split("\n")
    for k in range(len(lines) - 1):
        if lines[k].endswith("\r"):
            lines[k] = lines[k][:-1]
    if lines[-1] == "":
        lines.pop()
    return lines


def is_blank(line):
    return not line.strip(WS)


def is_skippable(line):
    s = line.lstrip(WS)
    return not s or s[0] in ";#"


def odd_backslashes(line):
    return (len(line) - len(line.rstrip("\\"))) % 2 == 1


def logical_lines(lines):
    """Yield ``(start, end, text, skippable)`` for each logical line."""
    i, n = 0, len(lines)
    while i < n:
        start, text = i, lines[i]
        if is_skippable(text):
            yield start, i + 1, text, True
            i += 1
            continue
        while odd_backslashes(lines[i]):
            text = text[:-1]
            i += 1
            if i >= n:
                break
            text += lines[i].lstrip(WS)
        i = min(i + 1, n)
        yield start, i, text, False


def parse_fragment(s, start, lineno):
    """Parse the value fragment of logical line ``s`` beginning at ``start``.

    Returns ``(value, has_text)``.
    """
    n = len(s)
    i = start
    while i < n and s[i] in WS:
        i += 1
    if i >= n:
        return "", False
    if s[i] == '"':
        try:
            value, j = read_quoted(s, i)
        except QuoteError as e:
            raise ParseError(e.message, lineno, e.pos + 1) from None
        k = j
        while k < n and s[k] in WS:
            k += 1
        if k < n and not (k > j and s[k] in ";#"):
            raise ParseError("unexpected text after closing quote", lineno, k + 1)
        return value, True
    end = n
    for p in range(i, n):
        if s[p] in ";#" and p > 0 and s[p - 1] in WS:
            end = p
            break
    value = s[i:end].rstrip(WS)
    return value, value != ""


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
    if k < len(text) and not (k > close + 1 and text[k] in ";#"):
        raise ParseError("unexpected text after section header", lineno, k + 1)
    return name


def parse(lines):
    """Return ``{section name: Section}`` in order of first appearance."""
    sections = {}
    current = None
    last_entry = None  # entry that an indented line may continue
    frags = []

    def close_entry():
        nonlocal last_entry
        if last_entry is not None:
            last_entry.raw = "\n".join(frags)
        last_entry = None

    for start, end, text, skippable in logical_lines(lines):
        lineno = start + 1
        if skippable:
            close_entry()
            continue
        if text[:1] in tuple(WS):
            if last_entry is None:
                col = len(text) - len(text.lstrip(WS)) + 1
                raise ParseError("unexpected indentation", lineno, col)
            value, _ = parse_fragment(text, 0, lineno)
            frags.append(value)
            last_entry.end = end
            continue
        close_entry()
        if text[:1] == "[":
            name = _parse_header(text, lineno)
            current = sections.setdefault(name, Section())
            current.header_end = end
            continue
        eq = text.find("=")
        if eq < 0:
            raise ParseError("expected 'key = value'", lineno, 1)
        key = text[:eq].rstrip(WS)
        if not KEY_RE.fullmatch(key):
            raise ParseError("invalid key", lineno, 1)
        if current is None:
            current = sections.setdefault("", Section())
        if key.lower() in current.entries:
            raise ParseError(f"duplicate key {key!r}", lineno, 1)
        value, has_text = parse_fragment(text, eq + 1, lineno)
        frags = [value] if has_text else []
        last_entry = current.entries[key.lower()] = Entry(key, "", start, end)
    close_entry()
    return sections
