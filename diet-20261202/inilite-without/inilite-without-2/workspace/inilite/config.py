"""The Config document: lookup, interpolation, typed getters and editing."""

import re

from .errors import InterpolationError
from .parser import KEY_RE, SECTION_RE, normalize, parse, split_lines
from .quoting import WS, QuoteError, encode_value, read_quoted

_MISSING = object()
_INT_RE = re.compile(
    r"[+-]?(?:[0-9]+(?:_[0-9]+)*|0[xX][0-9a-fA-F]+(?:_[0-9a-fA-F]+)*)"
)
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}
_LIST_WS = " \t\n"


def _parent_chain(section):
    """``a.b.c`` -> ``a.b.c``, ``a.b``, ``a`` (never the global section)."""
    yield section
    while "." in section:
        section = section.rsplit(".", 1)[0]
        yield section


def _split_list(text):
    items = []
    n = len(text)
    i = 0
    while i <= n:
        while i < n and text[i] in _LIST_WS:
            i += 1
        buf = []
        protected = 0
        quoted = False
        while i < n and text[i] != ",":
            if text[i] == '"':
                try:
                    value, i = read_quoted(text, i)
                except QuoteError as e:
                    raise ValueError(e.message) from None
                buf.append(value)
                quoted = True
                protected = len(buf)
            else:
                buf.append(text[i])
                i += 1
        # Quoted parts occupy one buffer slot each, so trimming stops at them.
        while len(buf) > protected and buf[-1] in _LIST_WS:
            buf.pop()
        if buf or quoted:
            items.append("".join(buf))
        i += 1
    return items


class Config:
    def __init__(self, text=""):
        self._text = normalize(text)
        self._doc = parse(split_lines(self._text))

    # -- structure -------------------------------------------------------
    def sections(self):
        return [s for s in self._doc.data if s != ""]

    def keys(self, section):
        return [e.key for e in self._doc.data[section].values()]

    def has(self, section, key):
        return key.lower() in self._doc.data.get(section, {})

    # -- lookup ----------------------------------------------------------
    def _find(self, section, key):
        chain = [section] if section == "" else _parent_chain(section)
        for name in chain:
            entry = self._doc.data.get(name, {}).get(key.lower())
            if entry is not None:
                return name, entry
        return None

    def _expand(self, section, entry, stack):
        ident = (section, entry.key.lower())
        if ident in stack:
            raise InterpolationError(f"cycle at {section}:{entry.key}")
        stack = stack | {ident}
        text = entry.value
        out = []
        i = 0
        while i < len(text):
            c = text[i]
            if c != "$":
                out.append(c)
                i += 1
                continue
            nxt = text[i + 1:i + 2]
            if nxt == "$":
                out.append("$")
                i += 2
            elif nxt == "{":
                close = text.find("}", i + 2)
                if close < 0:
                    raise InterpolationError("unterminated '${'")
                ref = text[i + 2:close]
                sec, _, key = ref.partition(":") if ":" in ref else (section, "", ref)
                found = self._find(sec, key)
                if found is None:
                    raise InterpolationError(f"unknown reference ${{{ref}}}")
                out.append(self._expand(found[0], found[1], stack))
                i = close + 1
            else:
                raise InterpolationError("invalid '$' escape")
        return "".join(out)

    def _lookup(self, section, key, default, raw):
        found = self._find(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError(key)
            return default, False
        if raw:
            return found[1].value, True
        return self._expand(found[0], found[1], frozenset()), True

    def get(self, section, key, default=_MISSING, raw=False):
        return self._lookup(section, key, default, raw)[0]

    def _typed(self, convert, section, key, default):
        value, found = self._lookup(section, key, default, False)
        return convert(value) if found else value

    def getint(self, section, key, default=_MISSING):
        return self._typed(_to_int, section, key, default)

    def getbool(self, section, key, default=_MISSING):
        return self._typed(_to_bool, section, key, default)

    def getlist(self, section, key, default=_MISSING):
        return self._typed(_split_list, section, key, default)

    # -- editing ---------------------------------------------------------
    def set(self, section, key, value):
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if section != "" and not SECTION_RE.fullmatch(section):
            raise ValueError(f"invalid section name {section!r}")
        if not KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key {key!r}")
        doc = self._doc
        lines = split_lines(self._text)
        entries = doc.data.get(section, {})
        existing = entries.get(key.lower())
        line = f"{existing.key if existing else key} = {encode_value(value)}".rstrip(" ")
        if existing:
            lines[existing.first:existing.last + 1] = [line]
        elif entries:
            lines.insert(max(e.last for e in entries.values()) + 1, line)
        elif section in doc.headers:
            lines.insert(doc.headers[section] + 1, line)
        elif section == "":
            lines.insert(0, line)
        else:
            if lines and lines[-1].strip(WS):
                lines.append("")
            lines += [f"[{section}]", line]
        self._text = "\n".join(lines) + "\n"
        self._doc = parse(split_lines(self._text))

    def dumps(self):
        return self._text


def _to_int(text):
    if not _INT_RE.fullmatch(text):
        raise ValueError(f"invalid integer {text!r}")
    return int(text.replace("_", ""), 16 if "x" in text.lower() else 10)


def _to_bool(text):
    try:
        return _BOOLS[text.lower()]
    except KeyError:
        raise ValueError(f"invalid boolean {text!r}") from None
