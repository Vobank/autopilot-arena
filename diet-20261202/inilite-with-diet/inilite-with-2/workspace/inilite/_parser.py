"""Parser: physical lines -> sections and entries with their line spans."""

from dataclasses import dataclass, field

from ._text import (KEY_RE, SECTION_RE, WS, QuoteError, read_quoted,
                    read_unquoted, skip_ws)
from .errors import ParseError


@dataclass
class Entry:
    key: str
    start: int  # physical line index of the key line
    end: int  # exclusive physical line index (continuations included)
    fragments: list = field(default_factory=list)

    @property
    def value(self):
        return "\n".join(self.fragments)


@dataclass
class Section:
    name: str
    header_end: int = -1  # exclusive end of the last header occurrence
    entries: dict = field(default_factory=dict)  # lower-case key -> Entry


def split_lines(text):
    """Physical lines of normalised text (no terminator, no phantom last line)."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def normalize(text):
    if text.startswith("﻿"):
        text = text[1:]
    return text.replace("\r\n", "\n")


def is_blank_or_comment(line):
    s = line.lstrip(WS)
    return not s or s[0] in ";#"


def ends_with_join(line):
    return (len(line) - len(line.rstrip("\\"))) % 2 == 1


def _fragment(text, pos, lineno):
    """Parse a value fragment starting at ``pos``; returns (value, has_text)."""
    pos = skip_ws(text, pos)
    if pos < len(text) and text[pos] == '"':
        try:
            value, after = read_quoted(text, pos)
        except QuoteError as e:
            raise ParseError(e.message, lineno, e.index + 1) from None
        rest = skip_ws(text, after)
        if rest < len(text) and (rest == after or text[rest] not in ";#"):
            raise ParseError("unexpected text after closing quote", lineno, rest + 1)
        return value, True
    value = read_unquoted(text, pos)
    return value, bool(value)


def _header(text, lineno):
    close = text.find("]")
    if close < 0:
        raise ParseError("unterminated section header", lineno, 1)
    name = text[1:close]
    if not SECTION_RE.fullmatch(name):
        raise ParseError("invalid section name", lineno, 2)
    rest = skip_ws(text, close + 1)
    if rest < len(text) and text[rest] not in ";#":
        raise ParseError("unexpected text after section header", lineno, rest + 1)
    return name


def parse(lines):
    sections = {}
    section = None
    cur = None
    i, n = 0, len(lines)
    while i < n:
        if is_blank_or_comment(lines[i]):
            cur = None
            i += 1
            continue
        first = i
        text = lines[i]
        while ends_with_join(text):
            text = text[:-1]
            i += 1
            if i >= n:
                break
            text += lines[i].lstrip(WS)
        i = min(i + 1, n)
        lineno = first + 1
        stripped = text.lstrip(WS)
        indent = len(text) - len(stripped)

        if indent:
            if cur is None:
                raise ParseError("unexpected indentation", lineno, indent + 1)
            value, _ = _fragment(text, indent, lineno)
            cur.fragments.append(value)
            cur.end = i
        elif text[:1] == "[":
            name = _header(text, lineno)
            section = sections.setdefault(name, Section(name))
            section.header_end = i
            cur = None
        else:
            eq = text.find("=")
            if eq < 0:
                raise ParseError("expected 'key = value'", lineno, 1)
            key = text[:eq].rstrip(WS)
            if not KEY_RE.fullmatch(key):
                raise ParseError("invalid key", lineno, 1)
            if section is None:
                section = sections.setdefault("", Section(""))
            if key.lower() in section.entries:
                raise ParseError(f"duplicate key {key!r}", lineno, 1)
            value, has_text = _fragment(text, eq + 1, lineno)
            cur = Entry(key, first, i, [value] if has_text else [])
            section.entries[key.lower()] = cur
    return sections
