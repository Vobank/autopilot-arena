"""The Config document: lookup, interpolation, typed getters and editing."""

import re

from ._scan import WS, ScanError, scan_quoted
from .errors import InterpolationError
from .parser import KEY_RE, SECTION_RE, normalize, parse

_MISSING = object()
_ABSENT = object()
_INT_RE = re.compile(
    r"[+-]?(?:[0-9]+(?:_[0-9]+)*|0[xX][0-9a-fA-F]+(?:_[0-9a-fA-F]+)*)")
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}
_LIST_WS = " \t\n"
_QUOTE_TRIGGERS = set('"\\;#')


def _needs_quotes(value):
    if value and (value[0] in WS or value[-1] in WS):
        return True
    return any(c in _QUOTE_TRIGGERS or ord(c) < 0x20 or ord(c) == 0x7F
               for c in value)


def _quote(value):
    escapes = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}
    out = []
    for c in value:
        if c in escapes:
            out.append(escapes[c])
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append(f"\\u{ord(c):04x}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


def _format_value(value):
    value = value.replace("$", "$$")
    return _quote(value) if _needs_quotes(value) else value


def _insert_after(lines, index, line):
    """Insert ``line`` after physical line ``index`` (clamped to the end).

    A join backslash dangling at end of input is ignored by the parser, but
    would swallow the new line, so it is stripped first.
    """
    index = min(index, len(lines) - 1)
    last = lines[index]
    if index == len(lines) - 1 and (len(last) - len(last.rstrip("\\"))) % 2:
        lines[index] = last[:-1]
    lines.insert(index + 1, line)


def _parse_list(text):
    items = []
    segs = []  # (text, quoted) pieces of the current item

    def flush():
        while segs and not segs[0][1]:
            stripped = segs[0][0].lstrip(_LIST_WS)
            if stripped:
                segs[0] = (stripped, False)
                break
            segs.pop(0)
        while segs and not segs[-1][1]:
            stripped = segs[-1][0].rstrip(_LIST_WS)
            if stripped:
                segs[-1] = (stripped, False)
                break
            segs.pop()
        if segs:
            items.append("".join(s for s, _ in segs))
        segs.clear()

    i = 0
    plain_start = 0
    while i < len(text):
        c = text[i]
        if c == ",":
            segs.append((text[plain_start:i], False))
            flush()
            i += 1
            plain_start = i
        elif c == '"':
            segs.append((text[plain_start:i], False))
            try:
                value, i = scan_quoted(text, i)
            except ScanError as e:
                raise ValueError(e.message) from None
            segs.append((value, True))
            plain_start = i
        else:
            i += 1
    segs.append((text[plain_start:], False))
    flush()
    return items


def _to_int(text):
    if not _INT_RE.fullmatch(text):
        raise ValueError(f"invalid integer {text!r}")
    sign = -1 if text[0] == "-" else 1
    digits = text.lstrip("+-").replace("_", "")
    if digits[:2] in ("0x", "0X"):
        return sign * int(digits[2:], 16)
    value = 0  # chunked: int() refuses very long decimal strings
    for i in range(0, len(digits), 1000):
        chunk = digits[i:i + 1000]
        value = value * 10 ** len(chunk) + int(chunk)
    return sign * value


def _to_bool(text):
    try:
        return _BOOLS[text.lower()]
    except KeyError:
        raise ValueError(f"invalid boolean {text!r}") from None


class Config:
    """A parsed document. Keys are case-insensitive, sections are not."""

    def __init__(self, text=""):
        self._load(normalize(text))

    def _load(self, text):
        self._sections = parse(text)
        self._text = text

    # -- inspection -------------------------------------------------------

    def sections(self):
        return [name for name in self._sections if name]

    def keys(self, section):
        return [e.key for e in self._sections[section].entries.values()]

    def has(self, section, key):
        sec = self._sections.get(section)
        return sec is not None and key.lower() in sec.entries

    def _find(self, section, key):
        """Entry lookup with inheritance: ``(section found in, Entry)``."""
        key = key.lower()
        name = section
        while True:
            sec = self._sections.get(name)
            if sec is not None and key in sec.entries:
                return name, sec.entries[key]
            if "." not in name:
                return None
            name = name.rpartition(".")[0]

    # -- reading ----------------------------------------------------------

    def _expand(self, name, entry, stack):
        ident = (name, entry.key.lower())
        if ident in stack:
            raise InterpolationError(f"reference cycle at ${{{name}:{entry.key}}}")
        stack = stack + (ident,)
        text = entry.value
        out = []
        i = 0
        while i < len(text):
            dollar = text.find("$", i)
            if dollar < 0:
                out.append(text[i:])
                break
            out.append(text[i:dollar])
            nxt = text[dollar + 1:dollar + 2]
            if nxt == "$":
                out.append("$")
                i = dollar + 2
            elif nxt == "{":
                close = text.find("}", dollar + 2)
                if close < 0:
                    raise InterpolationError("unterminated '${'")
                ref = text[dollar + 2:close]
                sec, sep, key = ref.partition(":")
                if not sep:
                    sec, key = name, ref
                found = self._find(sec, key)
                if found is None:
                    raise InterpolationError(f"unknown reference ${{{ref}}}")
                out.append(self._expand(*found, stack))
                i = close + 1
            else:
                raise InterpolationError("'$' must be '$$' or '${...}'")
        return "".join(out)

    def get(self, section, key, default=_MISSING, raw=False):
        found = self._find(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError(key)
            return default
        return found[1].value if raw else self._expand(*found, ())

    def _typed(self, section, key, default, convert):
        text = self.get(section, key, _ABSENT)
        if text is _ABSENT:
            if default is _MISSING:
                raise KeyError(key)
            return default
        return convert(text)

    def getint(self, section, key, default=_MISSING):
        return self._typed(section, key, default, _to_int)

    def getbool(self, section, key, default=_MISSING):
        return self._typed(section, key, default, _to_bool)

    def getlist(self, section, key, default=_MISSING):
        return self._typed(section, key, default, _parse_list)

    # -- editing ----------------------------------------------------------

    def set(self, section, key, value):
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if section and not SECTION_RE.fullmatch(section):
            raise ValueError(f"invalid section name {section!r}")
        if not KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key {key!r}")
        v = _format_value(value)
        line = f"{key} = {v}" if v else f"{key} ="
        lines = self._text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        sec = self._sections.get(section)
        entry = sec.entries.get(key.lower()) if sec else None
        if entry is not None:
            line = f"{entry.key} = {v}" if v else f"{entry.key} ="
            lines[entry.start:entry.end + 1] = [line]
        elif sec is not None and sec.entries:
            last = max(e.end for e in sec.entries.values())
            _insert_after(lines, last, line)
        elif sec is not None and sec.header_end is not None:
            _insert_after(lines, sec.header_end, line)
        elif section == "":
            lines.insert(0, line)
        else:
            if lines and lines[-1].strip(WS):
                _insert_after(lines, len(lines) - 1, "")
            lines += [f"[{section}]", line]
        self._load("\n".join(lines) + "\n")
