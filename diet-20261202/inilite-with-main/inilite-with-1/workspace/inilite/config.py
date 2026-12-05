"""The Config document model."""

import re

from .errors import InterpolationError
from .parser import KEY_RE, SECTION_RE, parse
from .quoted import WS, QuoteError, quote, read_quoted

_MISSING = object()
_INT_DEC = re.compile(r"[+-]?[0-9]+(_[0-9]+)*")
_INT_HEX = re.compile(r"[+-]?0[xX][0-9a-fA-F]+(_[0-9a-fA-F]+)*")
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}


def _chain(section):
    """Section and its dotted ancestors, never the global section."""
    if not section:
        return [""]
    parts = section.split(".")
    return [".".join(parts[:k]) for k in range(len(parts), 0, -1)]


def _is_blank(line):
    return not line.strip(WS)


def _format_value(value):
    value = value.replace("$", "$$")
    needs = value != value.strip(WS) or any(
        c in '"\\;#' or ord(c) < 0x20 or ord(c) == 0x7F for c in value)
    return quote(value) if needs else value


def _split_list(text):
    items = []
    buf = []  # (char, protected-by-quotes)
    quoted = False

    def finish():
        nonlocal buf, quoted
        a, b = 0, len(buf)
        while a < b and not buf[a][1] and buf[a][0] in " \t\n":
            a += 1
        while b > a and not buf[b - 1][1] and buf[b - 1][0] in " \t\n":
            b -= 1
        if quoted or b > a:
            items.append("".join(c for c, _ in buf[a:b]))
        buf, quoted = [], False

    i = 0
    while i < len(text):
        c = text[i]
        if c == ",":
            finish()
            i += 1
        elif c == '"':
            try:
                value, i = read_quoted(text, i)
            except QuoteError as e:
                raise ValueError(f"invalid list value: {e}") from None
            buf += [(ch, True) for ch in value]
            quoted = True
        else:
            buf.append((c, False))
            i += 1
    finish()
    return items


class Config:
    def __init__(self, text=""):
        if text.startswith("﻿"):
            text = text[1:]
        self._nl = text.endswith("\n")
        lines = text.split("\n") if text else []
        if self._nl:
            lines.pop()
            lines = [ln[:-1] if ln.endswith("\r") else ln for ln in lines]
        elif lines:
            head = [ln[:-1] if ln.endswith("\r") else ln for ln in lines[:-1]]
            lines = head + lines[-1:]
        self._load(lines)

    def _load(self, lines):
        self._sections = parse(lines)
        self._lines = lines

    # -- structure ---------------------------------------------------
    def sections(self):
        return [name for name in self._sections if name]

    def keys(self, section):
        sec = self._sections.get(section)
        if sec is None or (not section and not sec.entries):
            raise KeyError(section)
        return [e.key for e in sec.entries.values()]

    def has(self, section, key):
        sec = self._sections.get(section)
        return sec is not None and key.lower() in sec.entries

    def _find(self, section, key):
        lk = key.lower()
        for name in _chain(section):
            sec = self._sections.get(name)
            if sec is not None and lk in sec.entries:
                return sec.entries[lk]
        return None

    # -- reading -----------------------------------------------------
    def get(self, section, key, default=_MISSING, raw=False):
        entry = self._find(section, key)
        if entry is None:
            if default is _MISSING:
                raise KeyError((section, key))
            return default
        if raw:
            return entry.value
        return self._interpolate(entry.value, entry.section, ((entry.section, entry.key.lower()),))

    def _interpolate(self, text, base, stack):
        out = []
        i, n = 0, len(text)
        while i < n:
            if text[i] != "$":
                j = text.find("$", i)
                j = n if j < 0 else j
                out.append(text[i:j])
                i = j
                continue
            nxt = text[i + 1:i + 2]
            if nxt == "$":
                out.append("$")
                i += 2
            elif nxt == "{":
                end = text.find("}", i + 2)
                if end < 0:
                    raise InterpolationError("unterminated '${'")
                sec, sep, key = text[i + 2:end].partition(":")
                if not sep:
                    sec, key = base, text[i + 2:end]
                out.append(self._resolve(sec, key, stack))
                i = end + 1
            else:
                raise InterpolationError(f"invalid '$' at offset {i}")
        return "".join(out)

    def _resolve(self, section, key, stack):
        entry = self._find(section, key)
        if entry is None:
            raise InterpolationError(f"missing key {section!r}:{key!r}")
        ident = (entry.section, entry.key.lower())
        if ident in stack:
            raise InterpolationError(f"reference cycle at {entry.section!r}:{entry.key!r}")
        return self._interpolate(entry.value, entry.section, stack + (ident,))

    def _typed(self, section, key, default, convert):
        value = self.get(section, key, _MISSING if default is _MISSING else None)
        if value is None and default is not _MISSING:
            return default
        return convert(value)

    def getint(self, section, key, default=_MISSING):
        return self._typed(section, key, default, _to_int)

    def getbool(self, section, key, default=_MISSING):
        return self._typed(section, key, default, _to_bool)

    def getlist(self, section, key, default=_MISSING):
        return self._typed(section, key, default, _split_list)

    # -- writing -----------------------------------------------------
    def set(self, section, key, value):
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if section and not SECTION_RE.fullmatch(section):
            raise ValueError(f"invalid section name: {section!r}")
        if not KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key: {key!r}")
        lines = list(self._lines)
        _close_dangling_join(lines)
        sec = self._sections.get(section)
        entry = sec.entries.get(key.lower()) if sec else None
        text = _format_value(value)

        def line(name):
            return f"{name} = {text}" if text else f"{name} ="

        if entry is not None:
            lines[entry.first:entry.last + 1] = [line(entry.key)]
        elif sec is not None and sec.entries:
            last = max(e.last for e in sec.entries.values())
            lines.insert(last + 1, line(key))
        elif sec is not None and sec.header_end is not None:
            lines.insert(sec.header_end + 1, line(key))
        elif not section:
            lines.insert(0, line(key))
        else:
            if lines and not _is_blank(lines[-1]):
                lines.append("")
            lines += [f"[{section}]", line(key)]
        self._nl = True
        self._load(lines)

    def dumps(self):
        return "\n".join(self._lines) + ("\n" if self._nl else "")


def _close_dangling_join(lines):
    """Drop a backslash join dangling at end of input, so appended text cannot join it.

    The parser already ignores such a backslash, so the meaning is unchanged.
    """
    if lines:
        last = lines[-1]
        probe = last.lstrip(WS)
        if probe and probe[0] not in ";#" and (len(last) - len(last.rstrip("\\"))) % 2:
            rest = last[:-1]
            # a whitespace-only remainder would become a blank line: keep its empty fragment
            lines[-1] = rest if rest.strip(WS) else rest + '""'


def _to_int(value):
    if _INT_DEC.fullmatch(value):
        return int(value.replace("_", ""), 10)
    if _INT_HEX.fullmatch(value):
        return int(value.replace("_", ""), 16)
    raise ValueError(f"invalid integer: {value!r}")


def _to_bool(value):
    try:
        return _BOOLS[value.lower()]
    except KeyError:
        raise ValueError(f"invalid boolean: {value!r}") from None
