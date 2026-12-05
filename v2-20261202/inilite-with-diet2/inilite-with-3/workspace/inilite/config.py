"""The :class:`Config` document model."""

import re

from .errors import InterpolationError
from .parser import KEY_RE, SECTION_RE, fold_key, parse, split_lines
from .quoting import WS, QuoteError, format_value, read_quoted

_MISSING = object()
_MAX_DEPTH = 200  # interpolation nesting limit (avoids RecursionError)
_INT_RE = re.compile(r"[+-]?(?:[0-9]+(?:_[0-9]+)*|0[xX][0-9a-fA-F]+(?:_[0-9a-fA-F]+)*)")
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}
_LIST_WS = " \t\n"


class Config:
    """An INI document: case-insensitive keys, case-sensitive sections."""

    def __init__(self, text=""):
        self._load(*split_lines(text))

    def _load(self, lines, trailing):
        parsed = parse(lines)  # may raise ParseError
        self._lines = lines
        self._trailing = trailing
        self._secs = parsed.sections
        self._header_end = parsed.header_end
        self._eof_backslash = parsed.eof_backslash

    # -- structure ---------------------------------------------------------

    def sections(self):
        """Section names in order of first appearance (never the global one)."""
        return [s for s in self._secs if s != ""]

    def keys(self, section):
        """Keys of ``section`` (original spelling, file order); KeyError if unseen."""
        return [e.key for e in self._secs[section].values()]

    def has(self, section, key):
        """True if ``key`` exists in exactly ``section`` (no inheritance)."""
        return fold_key(key) in self._secs.get(section, ())

    # -- lookup and interpolation -----------------------------------------

    def _find(self, section, key):
        """Find ``(found_section, entry)`` with parent-section inheritance."""
        low = fold_key(key)
        while True:
            entry = self._secs.get(section, {}).get(low)
            if entry is not None:
                return section, entry
            if "." not in section:
                return None
            section = section.rsplit(".", 1)[0]

    def _expand(self, text, section, stack):
        out = []
        i = 0
        n = len(text)
        while i < n:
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
                ref = text[j + 2:close]
                sec, key = ref.split(":", 1) if ":" in ref else (section, ref)
                found = self._find(sec, key)
                if found is None:
                    raise InterpolationError(f"unknown reference ${{{ref}}}")
                found_sec, entry = found
                if entry in stack:
                    raise InterpolationError(f"reference cycle at ${{{ref}}}")
                if len(stack) > _MAX_DEPTH:
                    raise InterpolationError("references nested too deeply")
                out.append(self._expand(entry.raw, found_sec, stack + (entry,)))
                i = close + 1
            else:
                raise InterpolationError("'$' must be followed by '$' or '{'")
        return "".join(out)

    def get(self, section, key, default=_MISSING, raw=False):
        """Value of ``key`` (inheriting from parent sections), interpolated."""
        return self._convert(section, key, default, str, raw)

    def _convert(self, section, key, default, convert, raw=False):
        found = self._find(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError(f"{section}:{key}" if section else key)
            return default
        found_sec, entry = found
        if raw:
            return entry.raw
        return convert(self._expand(entry.raw, found_sec, (entry,)))

    def getint(self, section, key, default=_MISSING):
        """Value as int (decimal or 0x hex, single underscores between digits)."""
        return self._convert(section, key, default, _to_int)

    def getbool(self, section, key, default=_MISSING):
        """Value as bool (yes/no/on/off/true/false/1/0, case-insensitive)."""
        return self._convert(section, key, default, _to_bool)

    def getlist(self, section, key, default=_MISSING):
        """Value as a list of strings (comma separated, quotes protect commas)."""
        return self._convert(section, key, default, _to_list)

    # -- mutation ------------------------------------------------------------

    def set(self, section, key, value):
        """Set ``key`` in ``section``, editing the document text minimally."""
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if section != "" and not SECTION_RE.fullmatch(section):
            raise ValueError(f"invalid section name {section!r}")
        if not KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key {key!r}")
        lines = list(self._lines)
        rendered = format_value(value)
        entries = self._secs.get(section)
        existing = entries.get(fold_key(key)) if entries else None

        def key_line(name):
            return f"{name} = {rendered}" if rendered else f"{name} ="

        def insert(at, new):
            if self._eof_backslash and at == len(lines):
                lines.append("")  # absorbs the dangling join, which would eat `new`
                at += 1
            lines.insert(at, new)

        if existing is not None:
            lines[existing.start:existing.end + 1] = [key_line(existing.key)]
        elif entries:
            insert(list(entries.values())[-1].end + 1, key_line(key))
        elif section in self._secs:
            insert(self._header_end[section] + 1, key_line(key))
        elif section == "":
            lines.insert(0, key_line(key))
        else:
            if self._eof_backslash:
                lines.append("")
            if lines and lines[-1].strip(WS):
                lines.append("")
            lines += [f"[{section}]", key_line(key)]
        self._load(lines, True)

    def _text(self):
        text = "\n".join(self._lines)
        return text + "\n" if self._trailing else text


def _to_int(text):
    if not _INT_RE.fullmatch(text):
        raise ValueError(f"invalid integer {text!r}")
    digits = text.replace("_", "")
    sign = -1 if digits[0] == "-" else 1
    digits = digits.lstrip("+-")
    if digits[:2] in ("0x", "0X"):
        return sign * int(digits[2:], 16)
    value = 0  # chunked: int() refuses more than 4300 digits at once
    for i in range(0, len(digits), 1000):
        chunk = digits[i:i + 1000]
        value = value * 10 ** len(chunk) + int(chunk)
    return sign * value


def _to_bool(text):
    try:
        return _BOOLS[text.lower()]
    except KeyError:
        raise ValueError(f"invalid boolean {text!r}") from None


def _to_list(text):
    items = []
    chars = []  # (char, protected) pairs of the current item
    quoted = False
    i = 0

    def finish():
        nonlocal chars, quoted
        lo, hi = 0, len(chars)
        while lo < hi and not chars[lo][1] and chars[lo][0] in _LIST_WS:
            lo += 1
        while hi > lo and not chars[hi - 1][1] and chars[hi - 1][0] in _LIST_WS:
            hi -= 1
        if hi > lo or quoted:
            items.append("".join(c for c, _ in chars[lo:hi]))
        chars, quoted = [], False

    while i < len(text):
        c = text[i]
        if c == ",":
            finish()
            i += 1
        elif c == '"':
            try:
                value, i = read_quoted(text, i)
            except QuoteError as e:
                raise ValueError(e.message) from None
            chars.extend((v, True) for v in value)
            quoted = True
        else:
            chars.append((c, False))
            i += 1
    finish()
    return items
