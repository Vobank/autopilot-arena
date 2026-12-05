"""The Config document: lookup, interpolation, typed getters and editing."""
import re

from ._parser import KEY_RE, NAME_RE, parse
from ._quoting import WS, QuoteError, quote, read_quoted
from .errors import InterpolationError

_MISSING = object()
_INT_RE = re.compile(
    r"[+-]?(?:([0-9]+(?:_[0-9]+)*)|0[xX]([0-9a-fA-F]+(?:_[0-9a-fA-F]+)*))"
)
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}
_NEEDS_QUOTES = frozenset('"\\;#')


def _chain(section):
    """``a.b.c`` -> ``a.b.c``, ``a.b``, ``a`` (never the global section)."""
    while True:
        yield section
        if "." not in section:
            return
        section = section.rpartition(".")[0]


def _format_value(value):
    value = value.replace("$", "$$")
    edge_ws = bool(value) and (value[0] in WS or value[-1] in WS)
    special = any(c in _NEEDS_QUOTES or ord(c) < 0x20 or ord(c) == 0x7F
                  for c in value)
    return quote(value) if edge_ws or special else value


def _key_line(key, value):
    text = _format_value(value)
    return f"{key} = {text}" if text else f"{key} ="


class Config:
    """A parsed document that keeps its original text for round-tripping."""

    def __init__(self, text=""):
        self._load(text)

    def _load(self, text):
        self._lines, self._final_nl, self._sections = parse(text)

    # -- structure ---------------------------------------------------------
    def sections(self):
        """Section names in order of first appearance (without ``""``)."""
        return [name for name in self._sections if name != ""]

    def keys(self, section):
        """Keys of ``section`` (original spelling, file order)."""
        return [e.key for e in self._sections[section].entries.values()]

    def has(self, section, key):
        """True if ``key`` is defined in exactly ``section``."""
        sec = self._sections.get(section)
        return sec is not None and key.lower() in sec.entries

    # -- lookup ------------------------------------------------------------
    def _find(self, section, key):
        lower = key.lower()
        for name in _chain(section):
            sec = self._sections.get(name)
            if sec is not None and lower in sec.entries:
                return name, sec.entries[lower]
        return None

    def _interpolate(self, section, entry, stack=()):
        ident = (section, entry.key.lower())
        if ident in stack:
            raise InterpolationError(f"cycle at {section}:{entry.key}")
        stack += (ident,)
        text, out, i = entry.value, [], 0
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
                sect, sep, key = ref.partition(":")
                if not sep:
                    sect, key = section, ref
                found = self._find(sect, key)
                if found is None:
                    raise InterpolationError(f"unknown reference ${{{ref}}}")
                out.append(self._interpolate(found[0], found[1], stack))
                i = close + 1
            else:
                raise InterpolationError("'$' must be '$$' or '${...}'")
        return "".join(out)

    def _lookup(self, section, key, default, convert=None, raw=False):
        found = self._find(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError(key)
            return default
        if raw:
            return found[1].value
        try:
            text = self._interpolate(*found)
        except RecursionError:
            raise InterpolationError("reference chain too deep") from None
        return text if convert is None else convert(text)

    def get(self, section, key, default=_MISSING, raw=False):
        """Value of ``key`` (inheriting from parent sections), interpolated."""
        return self._lookup(section, key, default, raw=raw)

    def getint(self, section, key, default=_MISSING):
        """Integer value: decimal or ``0x`` hex, ``_`` between digits."""
        return self._lookup(section, key, default, _to_int)

    def getbool(self, section, key, default=_MISSING):
        """Boolean: yes/no/on/off/true/false/1/0 (case-insensitive)."""
        return self._lookup(section, key, default, _to_bool)

    def getlist(self, section, key, default=_MISSING):
        """Comma separated list; double quotes protect commas."""
        return self._lookup(section, key, default, _to_list)

    # -- editing -----------------------------------------------------------
    def set(self, section, key, value):
        """Set ``key`` in ``section``, editing the document text minimally."""
        if not isinstance(value, str):
            raise TypeError("value must be a str")
        if section != "" and not NAME_RE.fullmatch(section):
            raise ValueError(f"invalid section name {section!r}")
        if not KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key {key!r}")
        sec = self._sections.get(section)
        lines = list(self._lines)
        entry = sec.entries.get(key.lower()) if sec else None
        if entry is not None:
            line = _key_line(entry.key, value)
            lines[entry.start:entry.end + 1] = [line]
        else:
            line = _key_line(key, value)
            n_before = len(lines)
            lines = _close_dangling_join(lines)
            if sec is not None and sec.entries:
                at = max(e.end for e in sec.entries.values()) + 1
                lines.insert(len(lines) if at == n_before else at, line)
            elif sec is not None:
                at = sec.header_end + 1
                lines.insert(len(lines) if at == n_before else at, line)
            elif section == "":
                lines.insert(0, line)
            else:
                if lines and lines[-1].strip(WS):
                    lines.append("")
                lines += [f"[{section}]", line]
        self._load("\n".join(lines) + "\n")

    def dumps(self):
        """The document text (normalised to ``\\n`` line ends, no BOM)."""
        text = "\n".join(self._lines)
        return text + "\n" if self._final_nl else text


def _close_dangling_join(lines):
    """Drop an end-of-input backslash so new lines are not joined to it."""
    if lines:
        last = lines[-1]
        stripped = last.rstrip("\\")
        s = last.lstrip(WS)
        if (len(last) - len(stripped)) % 2 == 1 and s and s[0] not in ";#":
            if last[:-1].strip(WS) == "" and last[:1] in WS:
                lines = lines + [""]  # keep the (empty) continuation joined
            else:
                lines = lines[:-1] + [last[:-1]]
    return lines


def _digits_to_int(digits, base):
    value = 0
    step = 1000
    for i in range(0, len(digits), step):
        chunk = digits[i:i + step]
        value = value * base ** len(chunk) + int(chunk, base)
    return value


def _to_int(text):
    m = _INT_RE.fullmatch(text)
    if m is None:
        raise ValueError(f"invalid integer {text!r}")
    sign = -1 if text.startswith("-") else 1
    if m.group(1) is not None:
        return sign * _digits_to_int(m.group(1).replace("_", ""), 10)
    return sign * _digits_to_int(m.group(2).replace("_", ""), 16)


def _to_bool(text):
    try:
        return _BOOLS[text.lower()]
    except KeyError:
        raise ValueError(f"invalid boolean {text!r}") from None


def _to_list(text):
    items = []
    chars = []  # (char, protected)
    quoted = False

    def finish():
        nonlocal chars, quoted
        while chars and not chars[0][1] and chars[0][0] in " \t\n":
            chars.pop(0)
        while chars and not chars[-1][1] and chars[-1][0] in " \t\n":
            chars.pop()
        if chars or quoted:
            items.append("".join(c for c, _ in chars))
        chars, quoted = [], False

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
                raise ValueError(f"invalid list: {e.message}") from None
            chars += [(v, True) for v in value]
            quoted = True
        else:
            chars.append((c, False))
            i += 1
    finish()
    return items
