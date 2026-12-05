"""The Config document: lookup, interpolation, typed getters and editing."""

import re
import sys

from . import _parser
from ._text import KEY_RE, SECTION_RE, WS, split_list
from .errors import InterpolationError

_MISSING = object()
_INT_RE = re.compile(r"[+-]?(?:[0-9]+(?:_[0-9]+)*|0[xX][0-9a-fA-F]+(?:_[0-9a-fA-F]+)*)")
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}
_CONTROL_ESCAPES = {"\\": "\\\\", '"': '\\"',
                    "\n": "\\n", "\t": "\\t", "\r": "\\r"}


def _fold(key):
    """Case-fold a key; keys are ASCII, so other text must never match."""
    return key.lower() if key.isascii() else key


def _format_value(value):
    v = value.replace("$", "$$")
    needs_quotes = v != v.strip(WS) or any(
        c in '";#\\' or ord(c) < 0x20 or ord(c) == 0x7F for c in v)
    if not needs_quotes:
        return v
    out = []
    for c in v:
        if c in _CONTROL_ESCAPES:
            out.append(_CONTROL_ESCAPES[c])
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append("\\u%04x" % ord(c))
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


class Config:
    def __init__(self, text=""):
        self._load(_parser.normalize(text))

    def _load(self, text):
        self._sections = _parser.parse(_parser.split_lines(text))
        self._text = text

    # -- structure ---------------------------------------------------------
    def sections(self):
        return [name for name in self._sections if name != ""]

    def keys(self, section):
        return [e.key for e in self._sections[section].entries.values()]

    def has(self, section, key):
        sec = self._sections.get(section)
        return sec is not None and _fold(key) in sec.entries

    # -- lookup ------------------------------------------------------------
    def _find(self, section, key):
        """Entry lookup with section inheritance; returns (section, entry) or None."""
        key = _fold(key)
        while True:
            sec = self._sections.get(section)
            if sec is not None and key in sec.entries:
                return section, sec.entries[key]
            if "." not in section:
                return None
            section = section.rsplit(".", 1)[0]

    def _interpolate(self, text, section, stack):
        out = []
        i = 0
        while i < len(text):
            c = text[i]
            if c != "$":
                out.append(c)
                i += 1
            elif text.startswith("$$", i):
                out.append("$")
                i += 2
            elif text.startswith("${", i):
                close = text.find("}", i)
                if close < 0:
                    raise InterpolationError("unterminated '${'")
                ref = text[i + 2:close]
                sec, colon, key = ref.partition(":")
                if not colon:
                    sec, key = section, ref
                out.append(self._resolve(sec, key, stack))
                i = close + 1
            else:
                raise InterpolationError(f"invalid '$' at offset {i}")
        return "".join(out)

    def _resolve(self, section, key, stack):
        try:
            return self._resolve_entry(section, key, stack)
        except RecursionError:
            raise InterpolationError("interpolation nested too deeply") from None

    def _resolve_entry(self, section, key, stack):
        found = self._find(section, key)
        if found is None:
            raise InterpolationError(f"unknown reference {section}:{key}")
        sec, entry = found
        ident = (sec, _fold(entry.key))
        if ident in stack:
            raise InterpolationError(f"interpolation cycle at {sec}:{entry.key}")
        return self._interpolate(entry.value, sec, stack + (ident,))

    def get(self, section, key, default=_MISSING, raw=False):
        found = self._find(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError(f"{section}:{key}")
            return default
        sec, entry = found
        if raw:
            return entry.value
        return self._interpolate(entry.value, sec, ((sec, entry.key.lower()),))

    # -- typed getters -----------------------------------------------------
    def _typed(self, convert, section, key, default):
        try:
            value = self.get(section, key)
        except KeyError:
            if default is _MISSING:
                raise
            return default
        return convert(value)

    def getint(self, section, key, default=_MISSING):
        def convert(s):
            if not _INT_RE.fullmatch(s):
                raise ValueError(f"invalid integer: {s!r}")
            s = s.replace("_", "")
            digits = s.lstrip("+-")
            if digits[:2] in ("0x", "0X"):
                return int(s, 16)
            limit = sys.get_int_max_str_digits()
            sys.set_int_max_str_digits(0)  # grammar-valid decimals may be arbitrarily long
            try:
                return int(s, 10)
            finally:
                sys.set_int_max_str_digits(limit)
        return self._typed(convert, section, key, default)

    def getbool(self, section, key, default=_MISSING):
        def convert(s):
            try:
                return _BOOLS[s.lower()]
            except KeyError:
                raise ValueError(f"invalid boolean: {s!r}") from None
        return self._typed(convert, section, key, default)

    def getlist(self, section, key, default=_MISSING):
        return self._typed(split_list, section, key, default)

    # -- editing -----------------------------------------------------------
    def set(self, section, key, value):
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if section != "" and not SECTION_RE.fullmatch(section):
            raise ValueError(f"invalid section name: {section!r}")
        if not KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key: {key!r}")
        v = _format_value(value)
        sec = self._sections.get(section)
        entry = sec.entries.get(key.lower()) if sec else None
        lines = _parser.split_lines(self._text)
        if entry is not None:
            lines[entry.start:entry.end] = [f"{entry.key} = {v}" if v else f"{entry.key} ="]
        else:
            new = f"{key} = {v}" if v else f"{key} ="
            if sec is None and section != "":
                if lines and lines[-1].strip(WS):
                    lines.append("")
                lines.extend([f"[{section}]", new])
            else:
                if sec is not None and sec.entries:
                    at = list(sec.entries.values())[-1].end
                elif sec is not None:
                    at = sec.header_end
                else:
                    at = 0
                if at == len(lines) and lines and _parser.ends_with_join(lines[-1]):
                    lines[-1] = lines[-1][:-1]  # keep end-of-input join from eating the new line
                lines.insert(at, new)
        self._load("\n".join(lines) + "\n")

    def dumps(self):
        return self._text
