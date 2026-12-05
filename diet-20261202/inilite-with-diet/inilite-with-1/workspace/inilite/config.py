"""The ``Config`` document: lookup, interpolation, getters and editing."""

import re
import sys

from .errors import InterpolationError
from .parser import KEY_NAME, SECTION_NAME, is_skippable, parse
from .quoting import WS, QuoteError, encode_value, read_quoted

_MISSING = object()
_INT = re.compile(
    r"[+-]?(?:([0-9]+(?:_[0-9]+)*)|0[xX]([0-9a-fA-F]+(?:_[0-9a-fA-F]+)*))")
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}
_LIST_WS = " \t\n"


class Config:
    """A parsed INI document that remembers its source text."""

    def __init__(self, lines):
        self._set_lines(lines)

    def _set_lines(self, lines):
        self._sections = parse(lines)  # raises ParseError before any change
        self._lines = lines

    # -- structure -------------------------------------------------------
    def sections(self):
        return [name for name in self._sections if name]

    def keys(self, section):
        return [e.key for e in self._sections[section].entries.values()]

    def has(self, section, key):
        sec = self._sections.get(section)
        return sec is not None and key.lower() in sec.entries

    # -- lookup ----------------------------------------------------------
    def _find(self, section, key):
        """Find the entry, inheriting from parent sections; None if absent."""
        key = key.lower()
        while True:
            sec = self._sections.get(section)
            if sec is not None and key in sec.entries:
                return sec.entries[key]
            section = section.rpartition(".")[0]
            if not section:
                return None

    def _expand(self, entry):
        """Interpolate ``entry``; chains can be as deep as the entry count."""
        old = sys.getrecursionlimit()
        need = 4 * sum(len(s.entries) for s in self._sections.values()) + 200
        sys.setrecursionlimit(max(old, need))
        try:
            return self._interpolate(entry)
        finally:
            sys.setrecursionlimit(old)

    def _interpolate(self, entry, stack=()):
        if entry in stack:
            raise InterpolationError(f"cycle at {entry.section}:{entry.key}")
        stack += (entry,)
        text, out, i = entry.value, [], 0
        while i < len(text):
            j = text.find("$", i)
            if j < 0:
                out.append(text[i:])
                break
            out.append(text[i:j])
            nxt = text[j + 1:j + 2]
            if nxt == "$":
                out.append("$")
                i = j + 2
            elif nxt == "{":
                close = text.find("}", j + 2)
                if close < 0:
                    raise InterpolationError("unterminated '${'")
                out.append(self._reference(text[j + 2:close], entry, stack))
                i = close + 1
            else:
                raise InterpolationError("'$' must be followed by '$' or '{'")
        return "".join(out)

    def _reference(self, ref, entry, stack):
        section, sep, key = ref.partition(":")
        if not sep:
            section, key = entry.section, ref
        target = self._find(section, key)
        if target is None:
            raise InterpolationError(f"unknown reference ${{{ref}}}")
        return self._interpolate(target, stack)

    # -- getters ---------------------------------------------------------
    def get(self, section, key, default=_MISSING, raw=False):
        entry = self._find(section, key)
        if entry is None:
            if default is _MISSING:
                raise KeyError(key)
            return default
        return entry.value if raw else self._expand(entry)

    def _convert(self, section, key, default, convert):
        entry = self._find(section, key)
        if entry is None:
            if default is _MISSING:
                raise KeyError(key)
            return default
        return convert(self._expand(entry))

    def getint(self, section, key, default=_MISSING):
        return self._convert(section, key, default, _to_int)

    def getbool(self, section, key, default=_MISSING):
        return self._convert(section, key, default, _to_bool)

    def getlist(self, section, key, default=_MISSING):
        return self._convert(section, key, default, _to_list)

    # -- editing ---------------------------------------------------------
    def set(self, section, key, value):
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if section and not SECTION_NAME.fullmatch(section):
            raise ValueError(f"invalid section name {section!r}")
        if not KEY_NAME.fullmatch(key):
            raise ValueError(f"invalid key {key!r}")
        encoded = encode_value(value)
        sec = self._sections.get(section)
        existing = sec.entries.get(key.lower()) if sec else None
        name = existing.key if existing else key
        line = f"{name} = {encoded}" if encoded else f"{name} ="
        lines = list(self._lines)
        if existing is not None:
            lines[existing.start:existing.end + 1] = [line]
        else:
            if lines[-1] != "":
                lines.append("")  # make the text end with a newline
            if sec is None and not section:
                lines.insert(0, line)
            elif sec is None:
                body = lines[:-1]
                if body and body[-1].strip(WS):
                    body.append("")
                lines = body + [f"[{section}]", line, ""]
            else:
                if sec.entries:
                    after = max(e.end for e in sec.entries.values())
                elif sec.header_end is not None:
                    after = sec.header_end
                else:
                    after = -1
                prev = lines[after] if after >= 0 else ""
                if after + 2 == len(lines) and not is_skippable(prev):
                    # A dangling backslash at EOF would join the new line.
                    if (len(prev) - len(prev.rstrip("\\"))) % 2:
                        lines[after] = prev[:-1]
                lines.insert(after + 1, line)
        if lines[-1] != "":
            lines.append("")
        self._set_lines(lines)

    def dumps(self):
        return "\n".join(self._lines)


def _to_int(text):
    m = _INT.fullmatch(text)
    if not m:
        raise ValueError(f"invalid integer {text!r}")
    sign = -1 if text.startswith("-") else 1
    if m.group(1) is not None:
        return sign * _big_decimal(m.group(1).replace("_", ""))
    return sign * int(m.group(2).replace("_", ""), 16)


def _big_decimal(digits):
    # int(str) refuses more than 4300 digits by default; convert in chunks.
    n = 0
    for i in range(0, len(digits), 1000):
        chunk = digits[i:i + 1000]
        n = n * 10 ** len(chunk) + int(chunk)
    return n


def _to_bool(text):
    if text.isascii() and text.lower() in _BOOLS:
        return _BOOLS[text.lower()]
    raise ValueError(f"invalid boolean {text!r}")


def _to_list(text):
    items, cur, i, n = [], [], 0, len(text)  # cur: [(char, protected)]

    def finish():
        lo, hi = 0, len(cur)
        while lo < hi and not cur[lo][1] and cur[lo][0] in _LIST_WS:
            lo += 1
        while hi > lo and not cur[hi - 1][1] and cur[hi - 1][0] in _LIST_WS:
            hi -= 1
        if hi > lo or any(p for _, p in cur):
            items.append("".join(c for c, _ in cur[lo:hi]))
        cur.clear()

    while i < n:
        c = text[i]
        if c == '"':
            try:
                value, i = read_quoted(text, i)
            except QuoteError as e:
                raise ValueError(str(e)) from None
            cur.extend((ch, True) for ch in value)
            cur.append(("", True))  # marks a quoted (possibly empty) piece
        elif c == ",":
            finish()
            i += 1
        else:
            cur.append((c, False))
            i += 1
    finish()
    return items
