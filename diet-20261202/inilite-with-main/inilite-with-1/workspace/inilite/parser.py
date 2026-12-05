"""Line-level parser producing sections and entries with source positions."""

import re

from .errors import ParseError
from .quoted import WS, QuoteError, read_quoted

SECTION_RE = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*")
KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Entry:
    def __init__(self, section, key, first):
        self.section = section
        self.key = key
        self.first = first  # physical line indexes, inclusive
        self.last = first
        self.fragments = []

    @property
    def value(self):
        return "\n".join(self.fragments)


class Section:
    def __init__(self, name):
        self.name = name
        self.entries = {}  # lower-cased key -> Entry (file order)
        self.header_end = None  # physical index of the last header line


def _fragment(text, pos, lineno):
    """Parse the value fragment at ``text[pos:]`` -> (value, has_text)."""
    n = len(text)
    while pos < n and text[pos] in WS:
        pos += 1
    if pos < n and text[pos] == '"':
        try:
            value, end = read_quoted(text, pos)
        except QuoteError as e:
            raise ParseError(lineno, e.index + 1, str(e)) from None
        rest = text[end:]
        tail = rest.lstrip(WS)
        if tail and not (tail[0] in ";#" and len(tail) < len(rest)):
            raise ParseError(lineno, n - len(tail) + 1, "unexpected text after quoted value")
        return value, True
    stop = n
    for i in range(pos, n):
        if text[i] in ";#" and i > 0 and text[i - 1] in WS:
            stop = i
            break
    value = text[pos:stop].rstrip(WS)
    return value, bool(value)


def _header(text, lineno):
    close = text.find("]")
    if close < 0:
        raise ParseError(lineno, 1, "unterminated section header")
    name = text[1:close]
    if not SECTION_RE.fullmatch(name):
        raise ParseError(lineno, 2, "invalid section name")
    tail = text[close + 1:].lstrip(WS)
    if tail and tail[0] not in ";#":
        raise ParseError(lineno, len(text) - len(tail) + 1, "unexpected text after section header")
    return name


def parse(lines):
    """Parse physical ``lines`` -> dict of name -> Section (first-appearance order)."""
    sections = {}
    current = ""
    entry = None
    i, n = 0, len(lines)
    while i < n:
        lineno = i + 1
        first = i
        text = lines[i]
        probe = text.lstrip(WS)
        if not probe or probe[0] in ";#":
            entry = None
            i += 1
            continue
        while (len(text) - len(text.rstrip("\\"))) % 2:
            text = text[:-1]
            if i + 1 >= n:
                break
            i += 1
            text += lines[i].lstrip(WS)
        last = i
        i += 1
        if text[:1] in (" ", "\t", ""):
            pos = len(text) - len(text.lstrip(WS))
            if entry is None:
                raise ParseError(lineno, pos + 1, "unexpected indentation")
            entry.fragments.append(_fragment(text, pos, lineno)[0])
            entry.last = last
        elif text[0] == "[":
            current = _header(text, lineno)
            sec = sections.setdefault(current, Section(current))
            sec.header_end = last
            entry = None
        else:
            eq = text.find("=")
            key = text[:eq].rstrip(WS) if eq >= 0 else ""
            if eq < 0 or not KEY_RE.fullmatch(key):
                raise ParseError(lineno, 1, "invalid key line")
            sec = sections.setdefault(current, Section(current))
            if key.lower() in sec.entries:
                raise ParseError(lineno, 1, f"duplicate key {key!r}")
            entry = Entry(current, key, first)
            entry.last = last
            value, has_text = _fragment(text, eq + 1, lineno)
            if has_text:
                entry.fragments.append(value)
            sec.entries[key.lower()] = entry
    return sections
