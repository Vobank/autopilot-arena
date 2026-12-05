"""Document parser: text -> sections of entries with source line spans."""

import re

from ._scan import WS, ScanError, scan_quoted
from .errors import ParseError

SECTION_RE = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Entry:
    """One key with its value fragments and physical line span (0-based)."""

    def __init__(self, key, start):
        self.key = key
        self.start = start
        self.end = start
        self.frags = []

    @property
    def value(self):
        return "\n".join(self.frags)


class Section:
    def __init__(self):
        self.entries = {}  # lower-cased key -> Entry
        self.header_end = None  # last physical line of the last header


def normalize(text):
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n")


def _is_blank_or_comment(line):
    s = line.lstrip(WS)
    return not s or s[0] in ";#"


def _join(lines, i):
    """Logical line starting at physical index ``i``: (text, last index)."""
    parts = []
    j = i
    piece = lines[i]
    while True:
        backslashes = len(piece) - len(piece.rstrip("\\"))
        if backslashes % 2 == 0:
            parts.append(piece)
            break
        parts.append(piece[:-1])
        j += 1
        if j >= len(lines):
            j = len(lines) - 1
            break
        piece = lines[j].lstrip(WS)
    return "".join(parts), j


def _parse_value(text, pos, lineno):
    """Value of the fragment starting at ``text[pos]``; None if no value text."""
    n = len(text)
    while pos < n and text[pos] in WS:
        pos += 1
    if pos < n and text[pos] == '"':
        try:
            value, i = scan_quoted(text, pos)
        except ScanError as e:
            raise ParseError(e.message, lineno, e.index + 1) from None
        spaced = i < n and text[i] in WS
        while i < n and text[i] in WS:
            i += 1
        if i < n and not (spaced and text[i] in ";#"):
            raise ParseError("unexpected text after closing quote", lineno, i + 1)
        return value
    end = n
    for k in range(pos, n):
        if text[k] in ";#" and k > 0 and text[k - 1] in WS:
            end = k
            break
    value = text[pos:end].rstrip(WS)
    return value or None


def _parse_header(logical, lineno):
    close = logical.find("]")
    if close < 0:
        raise ParseError("unterminated section header", lineno, 1)
    name = logical[1:close]
    if not SECTION_RE.fullmatch(name):
        raise ParseError("invalid section name", lineno, 2)
    rest = logical[close + 1:]
    stripped = rest.lstrip(WS)
    if stripped and stripped[0] not in ";#":
        raise ParseError("unexpected text after section header", lineno,
                         close + 1 + len(rest) - len(stripped) + 1)
    return name


def parse(text):
    """Parse normalized ``text``; returns ``{section name: Section}``."""
    lines = text.split("\n")
    sections = {}
    current = ""
    open_entry = None
    i = 0
    while i < len(lines):
        if _is_blank_or_comment(lines[i]):
            open_entry = None
            i += 1
            continue
        lineno = i + 1
        logical, end = _join(lines, i)
        body = logical.lstrip(WS)
        indent = len(logical) - len(body)
        if not body:  # only backslash joins and whitespace: a blank line
            open_entry = None
            i = end + 1
            continue
        if indent:
            if open_entry is None:
                raise ParseError("unexpected indentation", lineno, indent + 1)
            value = _parse_value(logical, indent, lineno)
            open_entry.frags.append(value or "")
            open_entry.end = end
        elif logical[0] == "[":
            current = _parse_header(logical, lineno)
            sections.setdefault(current, Section()).header_end = end
            open_entry = None
        else:
            eq = logical.find("=")
            if eq < 0:
                raise ParseError("expected 'key = value'", lineno, 1)
            key = logical[:eq].rstrip(WS)
            if not KEY_RE.fullmatch(key):
                raise ParseError("invalid key", lineno, 1)
            value = _parse_value(logical, eq + 1, lineno)
            section = sections.setdefault(current, Section())
            if key.lower() in section.entries:
                raise ParseError(f"duplicate key {key!r}", lineno, 1)
            open_entry = Entry(key, i)
            open_entry.end = end
            if value is not None:
                open_entry.frags.append(value)
            section.entries[key.lower()] = open_entry
        i = end + 1
    return sections
