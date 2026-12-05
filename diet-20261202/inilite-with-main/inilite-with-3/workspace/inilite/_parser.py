"""Line-oriented parser producing the section/entry model."""

import re

from ._quote import WS, QuoteError, read_quoted
from .errors import ParseError

SECTION_RE = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Entry:
    """One key; ``start``/``end`` are inclusive physical line indexes."""

    def __init__(self, key, start, end):
        self.key = key
        self.start = start
        self.end = end
        self.fragments = []

    @property
    def value(self):
        return "\n".join(self.fragments)

    def add(self, fragment):
        self.fragments.append(fragment)


class Section:
    def __init__(self):
        self.entries = {}  # lower-cased key -> Entry, in file order
        self.header_end = None  # last physical line of the latest header


def split_lines(text):
    """Physical lines of ``text`` (a final newline does not start a line)."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def is_blank_or_comment(line):
    stripped = line.lstrip(WS)
    return not stripped or stripped[0] in ";#"


def odd_backslashes(line):
    return (len(line) - len(line.rstrip("\\"))) % 2 == 1


def _skip_ws(s, pos=0):
    while pos < len(s) and s[pos] in WS:
        pos += 1
    return pos


def _parse_fragment(s, pos):
    """Parse a value fragment of logical line ``s`` starting at ``pos``.

    Returns ``(value, has_text)``; raises QuoteError (index into ``s``).
    """
    pos = _skip_ws(s, pos)
    if s[pos:pos + 1] == '"':
        value, end = read_quoted(s, pos)
        rest = _skip_ws(s, end)
        if rest < len(s) and not (rest > end and s[rest] in ";#"):
            raise QuoteError("unexpected text after closing quote", rest)
        return value, True
    for j in range(pos, len(s)):
        if s[j] in ";#" and j > 0 and s[j - 1] in WS:
            s = s[:j]
            break
    value = s[pos:].rstrip(WS)
    return value, value != ""


def _parse_header(s, lineno):
    close = s.find("]")
    if close < 0:
        raise ParseError("unterminated section header", lineno, 1)
    name = s[1:close]
    if not SECTION_RE.fullmatch(name):
        raise ParseError("invalid section name", lineno, 2)
    rest = _skip_ws(s, close + 1)
    if rest < len(s) and s[rest] not in ";#":
        raise ParseError("unexpected text after section header", lineno, rest + 1)
    return name


def _parse_key_line(line, lineno, first, last, doc, section):
    eq = line.find("=")
    if eq < 0:
        raise ParseError("expected 'key = value'", lineno, 1)
    key = line[:eq].rstrip(WS)
    if not KEY_RE.fullmatch(key):
        raise ParseError("invalid key", lineno, 1)
    sec = doc.setdefault(section, Section())
    if key.lower() in sec.entries:
        raise ParseError(f"duplicate key {key!r}", lineno, 1)
    value, has_text = _parse_fragment(line, eq + 1)
    entry = Entry(key, first, last)
    if has_text:
        entry.add(value)
    sec.entries[key.lower()] = entry
    return entry


def parse(text):
    """Parse normalized ``text`` into ``{section name: Section}``.

    The global section ``""`` is present only when it has keys.
    """
    lines = split_lines(text)
    doc = {}
    section = ""
    current = None  # key entry that indented lines would continue
    i = 0
    while i < len(lines):
        first = i
        line = lines[i]
        i += 1
        if is_blank_or_comment(line):
            current = None
            continue
        while odd_backslashes(line):
            line = line[:-1]
            if i >= len(lines):
                break
            line += lines[i].lstrip(WS)
            i += 1
        lineno = first + 1
        if not line.strip(WS):
            current = None
            continue
        try:
            if line[0] in WS:
                if current is None:
                    raise ParseError(
                        "unexpected indentation", lineno, _skip_ws(line) + 1)
                current.add(_parse_fragment(line, 0)[0])
                current.end = i - 1
            elif line[0] == "[":
                section = _parse_header(line, lineno)
                doc.setdefault(section, Section()).header_end = i - 1
                current = None
            else:
                current = _parse_key_line(line, lineno, first, i - 1, doc, section)
        except QuoteError as exc:
            raise ParseError(exc.message, lineno, exc.pos + 1) from None
    return doc
