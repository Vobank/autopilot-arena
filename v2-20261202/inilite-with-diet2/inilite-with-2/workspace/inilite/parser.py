"""Parser: text -> document model (sections, entries, line spans)."""

import re

from ._quoted import ScanError, scan_quoted
from .errors import ParseError

WS = " \t"
NAME_RE = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*")
KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Entry:
    """One key with its value and the physical line span it occupies."""

    __slots__ = ("key", "value", "start", "end")

    def __init__(self, key, value, start, end):
        self.key, self.value, self.start, self.end = key, value, start, end


class Section:
    """Merged section: entries by lowercase key, last header span end."""

    __slots__ = ("entries", "header_end")

    def __init__(self):
        self.entries = {}
        self.header_end = None


class Document:
    """Result of a parse."""

    def __init__(self):
        self.sections = {}      # name -> Section, first-appearance order
        self.dangling = False   # input ends with a dropped backslash join


def normalize(text):
    """Drop a leading BOM and turn CRLF into LF."""
    if text.startswith("﻿"):
        text = text[1:]
    return text.replace("\r\n", "\n")


def _is_blank_or_comment(line):
    s = line.lstrip(WS)
    return not s or s[0] in ";#"


def _first_nonws(text):
    return len(text) - len(text.lstrip(WS))


def _join(lines, i, doc):
    """Build the logical line starting at physical index ``i``."""
    text = lines[i]
    end = i
    while True:
        bs = len(text) - len(text.rstrip("\\"))
        if bs % 2 == 0:
            return text, end
        text = text[:-1]
        if end + 1 >= len(lines):
            doc.dangling = True
            return text, end
        if end + 2 == len(lines) and lines[end + 1] == "":
            doc.dangling = True  # joins only the empty piece after final "\n"
        end += 1
        text += lines[end].lstrip(WS)


def _parse_fragment(text, pos, lineno):
    """Parse a value fragment starting at ``pos``; returns (value, has_text)."""
    n = len(text)
    while pos < n and text[pos] in WS:
        pos += 1
    if pos < n and text[pos] == '"':
        try:
            value, i = scan_quoted(text, pos)
        except ScanError as e:
            raise ParseError(e.message, lineno, e.index + 1) from None
        j = i
        while j < n and text[j] in WS:
            j += 1
        if j < n and not (j > i and text[j] in ";#"):
            raise ParseError("unexpected text after closing quote", lineno, j + 1)
        return value, True
    i = pos
    while i < n:
        if text[i] in ";#" and i > 0 and text[i - 1] in WS:
            break
        i += 1
    value = text[pos:i].rstrip(WS)
    return value, bool(value)


def _parse_header(text, lineno):
    close = text.find("]")
    if close < 0:
        raise ParseError("unterminated section header", lineno, 1)
    name = text[1:close]
    if not NAME_RE.fullmatch(name):
        raise ParseError("invalid section name", lineno, 2)
    rest = text[close + 1:]
    k = _first_nonws(rest)
    if k < len(rest) and not (k > 0 and rest[k] in ";#"):
        raise ParseError("unexpected text after section header",
                         lineno, close + 1 + k + 1)
    return name


def parse(text):
    """Parse normalized ``text`` into a :class:`Document`."""
    doc = Document()
    lines = text.split("\n")
    sections = doc.sections
    current = None          # Section receiving keys
    last = None             # entry that indented lines may continue
    last_empty = False      # key line had no value text
    i = 0
    while i < len(lines):
        lineno = i + 1
        if _is_blank_or_comment(lines[i]):
            last = None
            i += 1
            continue
        logical, end = _join(lines, i, doc)
        start = i
        i = end + 1
        if not logical:
            raise ParseError("expected 'key = value'", lineno, 1)
        if logical[0] in WS:
            col = _first_nonws(logical)
            if last is None:
                raise ParseError("unexpected indentation", lineno, col + 1)
            value, _ = _parse_fragment(logical, col, lineno)
            last.value = value if last_empty else last.value + "\n" + value
            last_empty = False
            last.end = end
            continue
        if logical[0] == "[":
            name = _parse_header(logical, lineno)
            current = sections.setdefault(name, Section())
            current.header_end = end
            last = None
            continue
        eq = logical.find("=")
        if eq < 0:
            raise ParseError("expected 'key = value'", lineno, 1)
        key = logical[:eq].rstrip(WS)
        if not KEY_RE.fullmatch(key):
            raise ParseError("invalid key", lineno, 1)
        if current is None:
            current = sections.setdefault("", Section())
        if key.lower() in current.entries:
            raise ParseError(f"duplicate key {key!r}", lineno, 1)
        value, has_text = _parse_fragment(logical, eq + 1, lineno)
        last_empty = not has_text
        last = Entry(key, value, start, end)
        current.entries[key.lower()] = last
    return doc
