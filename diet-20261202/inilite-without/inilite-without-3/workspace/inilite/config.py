"""Document model, parser, lookup, interpolation and editing."""

import re

from .errors import InterpolationError, ParseError
from .values import (WS, BadEscape, Unterminated, encode, is_comment_start,
                     read_quoted, split_list, unquoted)

_MISSING = object()
_SECTION_RE = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*")
_KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_DEC_RE = re.compile(r"[+-]?[0-9]+(_[0-9]+)*")
_HEX_RE = re.compile(r"([+-]?)0[xX]([0-9a-fA-F]+(?:_[0-9a-fA-F]+)*)")
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}


class _Entry:
    def __init__(self, key, start):
        self.key = key
        self.parts = []
        self.start = start  # physical line indices, inclusive
        self.end = start

    @property
    def value(self):
        return "\n".join(self.parts)


def _is_blank(line):
    return not line.strip(WS)


def _is_skippable(line):
    s = line.lstrip(WS)
    return not s or s[0] in ";#"


def _parse_value(t, p, line):
    """Parse a value fragment at index p; return (value, has_text)."""
    while p < len(t) and t[p] in WS:
        p += 1
    if p >= len(t):
        return "", False
    if t[p] != '"':
        text = unquoted(t, p)
        return text, bool(text)
    try:
        value, j = read_quoted(t, p)
    except Unterminated:
        raise ParseError("unterminated quoted string", line, p + 1) from None
    except BadEscape as e:
        raise ParseError("invalid escape sequence", line, e.index + 1) from None
    k = j
    while k < len(t) and t[k] in WS:
        k += 1
    if k < len(t) and not (k > j and is_comment_start(t, k)):
        raise ParseError("unexpected text after closing quote", line, k + 1)
    return value, True


def _logical_lines(lines):
    """Yield (text, first_index, last_index); text is None for blank/comment
    lines, otherwise the logical line with backslash joins applied."""
    i, n = 0, len(lines)
    while i < n:
        start = i
        if _is_skippable(lines[i]):
            yield None, i, i
            i += 1
            continue
        t = lines[i]
        while (len(t) - len(t.rstrip("\\"))) % 2 == 1:
            t = t[:-1]
            if i + 1 >= n:
                break
            i += 1
            t += lines[i].lstrip(WS)
        yield t, start, i
        i += 1


def _valid_section(name):
    return name == "" or _SECTION_RE.fullmatch(name) is not None


def _parse_header(t, line):
    close = t.find("]")
    if close < 0:
        raise ParseError("unterminated section header", line, 1)
    name = t[1:close]
    if not _SECTION_RE.fullmatch(name):
        raise ParseError("invalid section name", line, 2)
    k = close + 1
    while k < len(t) and t[k] in WS:
        k += 1
    if k < len(t) and not (k > close + 1 and is_comment_start(t, k)):
        raise ParseError("unexpected text after section header", line, k + 1)
    return name


def _to_int(text):
    if _DEC_RE.fullmatch(text):
        return int(text.replace("_", ""), 10)
    m = _HEX_RE.fullmatch(text)
    if m:
        n = int(m.group(2).replace("_", ""), 16)
        return -n if m.group(1) == "-" else n
    raise ValueError(f"invalid integer: {text!r}")


def _to_bool(text):
    try:
        return _BOOLS[text.lower()]
    except KeyError:
        raise ValueError(f"invalid boolean: {text!r}") from None


class Config:
    """A parsed document with case-insensitive keys and editing support."""

    def __init__(self, text=""):
        if text.startswith("﻿"):
            text = text[1:]
        self._lines = text.replace("\r\n", "\n").split("\n")
        self._parse()

    # -- parsing ---------------------------------------------------------
    def _parse(self):
        data = {}      # section -> {lower key: _Entry}
        headers = {}   # section -> last physical index of its header
        order = []
        current = ""
        entry = None
        for t, first, last in _logical_lines(self._lines):
            line = first + 1
            if t is None:
                entry = None
            elif t[0] in WS:
                if entry is None:
                    body = t.lstrip(WS)
                    raise ParseError("unexpected indentation", line,
                                     len(t) - len(body) + 1 if body else len(t) + 1)
                value, _ = _parse_value(t, 0, line)
                entry.parts.append(value)
                entry.end = last
            elif t[0] == "[":
                current = _parse_header(t, line)
                if current not in headers:
                    order.append(current)
                data.setdefault(current, {})
                headers[current] = last
                entry = None
            else:
                eq = t.find("=")
                if eq < 0:
                    raise ParseError("expected 'key = value'", line, 1)
                key = t[:eq].rstrip(WS)
                if not _KEY_RE.fullmatch(key):
                    raise ParseError("invalid key", line, 1)
                section = data.setdefault(current, {})
                if key.lower() in section:
                    raise ParseError(f"duplicate key {key!r}", line, 1)
                value, has_text = _parse_value(t, eq + 1, line)
                entry = _Entry(key, first)
                entry.end = last
                if has_text:
                    entry.parts.append(value)
                section[key.lower()] = entry
        if "" in data and not data[""] and "" not in headers:
            del data[""]
        self._data, self._headers, self._order = data, headers, order

    # -- queries ---------------------------------------------------------
    def sections(self):
        return [s for s in self._order if s != ""]

    def keys(self, section):
        return [e.key for e in self._data[section].values()]

    def has(self, section, key):
        return key.lower() in self._data.get(section, ())

    def _find(self, section, key):
        """Return (section_found, entry) using parent-section inheritance."""
        key = key.lower()
        while True:
            entry = self._data.get(section, {}).get(key)
            if entry is not None:
                return section, entry
            if "." not in section:
                return None
            section = section.rsplit(".", 1)[0]

    def _interpolate(self, section, entry, stack):
        node = (section, entry.key.lower())
        if node in stack:
            raise InterpolationError(f"cyclic reference at {section}:{entry.key}")
        stack = stack + [node]
        s = entry.value
        out = []
        i = 0
        while i < len(s):
            c = s[i]
            if c != "$":
                out.append(c)
                i += 1
                continue
            nxt = s[i + 1:i + 2]
            if nxt == "$":
                out.append("$")
                i += 2
            elif nxt == "{":
                close = s.find("}", i + 2)
                if close < 0:
                    raise InterpolationError("unterminated '${'")
                ref = s[i + 2:close]
                sec, sep, key = ref.partition(":")
                if not sep:
                    sec, key = section, ref
                found = self._find(sec, key)
                if found is None:
                    raise InterpolationError(f"unknown reference {ref!r}")
                out.append(self._interpolate(found[0], found[1], stack))
                i = close + 1
            else:
                raise InterpolationError("invalid '$' in value")
        return "".join(out)

    def _text(self, section, key, raw=False):
        found = self._find(section, key)
        if found is None:
            raise KeyError(key)
        if raw:
            return found[1].value
        return self._interpolate(found[0], found[1], [])

    def get(self, section, key, default=_MISSING, raw=False):
        try:
            return self._text(section, key, raw)
        except KeyError:
            if default is _MISSING:
                raise
            return default

    def _convert(self, convert, section, key, default):
        try:
            text = self._text(section, key)
        except KeyError:
            if default is _MISSING:
                raise
            return default
        return convert(text)

    def getint(self, section, key, default=_MISSING):
        return self._convert(_to_int, section, key, default)

    def getbool(self, section, key, default=_MISSING):
        return self._convert(_to_bool, section, key, default)

    def getlist(self, section, key, default=_MISSING):
        return self._convert(split_list, section, key, default)

    # -- editing ---------------------------------------------------------
    def set(self, section, key, value):
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if not _valid_section(section):
            raise ValueError(f"invalid section name {section!r}")
        if not _KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key {key!r}")
        sec = self._data.get(section, {})
        existing = sec.get(key.lower())
        if existing is not None:
            line = self._key_line(existing.key, value)
            self._lines[existing.start:existing.end + 1] = [line]
        else:
            line = self._key_line(key, value)
            if sec:
                self._lines.insert(list(sec.values())[-1].end + 1, line)
            elif section in self._headers:
                self._lines.insert(self._headers[section] + 1, line)
            elif section == "":
                self._lines.insert(0, line)
            else:
                self._append_section(section, line)
        if self._lines[-1] != "":
            self._lines.append("")
        self._parse()

    @staticmethod
    def _key_line(key, value):
        return f"{key} = {encode(value)}" if value else f"{key} ="

    def _append_section(self, name, key_line):
        if self._lines[-1] == "":
            self._lines.pop()  # terminator slot; restored by set()
        if self._lines and not _is_blank(self._lines[-1]):
            self._lines.append("")
        self._lines += [f"[{name}]", key_line]

    def dumps(self):
        return "\n".join(self._lines)
