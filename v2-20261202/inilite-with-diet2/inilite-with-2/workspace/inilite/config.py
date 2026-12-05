"""Config: lookup, interpolation, typed getters and text-preserving edits."""

import re

from ._quoted import ScanError, scan_quoted
from .errors import InterpolationError
from .parser import KEY_RE, NAME_RE, WS, normalize, parse

_MISSING = object()
_INT_RE = re.compile(
    r"[+-]?(?:[0-9]+(?:_[0-9]+)*|0[xX][0-9a-fA-F]+(?:_[0-9a-fA-F]+)*)")
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}
_ESC = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}


def _is_control(c):
    return ord(c) < 0x20 or ord(c) == 0x7F


def _encode(value):
    """Encode ``value`` as the right-hand side of ``key = ...``."""
    v = value.replace("$", "$$")
    if not (v != v.strip(WS) or any(c in '"\\;#' or _is_control(c) for c in v)):
        return v
    out = []
    for c in v:
        if c in _ESC:
            out.append(_ESC[c])
        elif _is_control(c):
            out.append(f"\\u{ord(c):04x}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


def _split_list(s):
    """Split ``s`` into list items; raises ValueError on bad quoting."""
    items = []
    cur = []        # (char, protected) pairs
    quoted = False

    def finish():
        nonlocal cur, quoted
        while cur and not cur[0][1] and cur[0][0] in " \t\n":
            cur.pop(0)
        while cur and not cur[-1][1] and cur[-1][0] in " \t\n":
            cur.pop()
        if cur or quoted:
            items.append("".join(c for c, _ in cur))
        cur, quoted = [], False

    i = 0
    while i < len(s):
        c = s[i]
        if c == ",":
            finish()
            i += 1
        elif c == '"':
            try:
                value, i = scan_quoted(s, i)
            except ScanError as e:
                raise ValueError(e.message) from None
            cur.extend((ch, True) for ch in value)
            quoted = True
        else:
            cur.append((c, False))
            i += 1
    finish()
    return items


class Config:
    """A parsed document; edits via :meth:`set` rewrite the document text."""

    def __init__(self, text=""):
        self._text = normalize(text)
        self._doc = parse(self._text)

    # -- structure ---------------------------------------------------
    def sections(self):
        """Section names in order of first appearance (never ``""``)."""
        return [n for n in self._doc.sections if n != ""]

    def keys(self, section):
        """Keys of ``section`` (original spelling, file order)."""
        return [e.key for e in self._doc.sections[section].entries.values()]

    def has(self, section, key):
        """True if ``key`` is defined in exactly ``section``."""
        sec = self._doc.sections.get(section)
        return sec is not None and key.lower() in sec.entries

    # -- lookup / interpolation --------------------------------------
    def _find(self, section, key):
        """Return ``(found_section, entry)`` using parent inheritance."""
        lk = key.lower()
        while True:
            sec = self._doc.sections.get(section)
            if sec is not None and lk in sec.entries:
                return section, sec.entries[lk]
            if "." not in section:
                return None
            section = section.rpartition(".")[0]

    def _expand(self, fsec, entry, stack, memo):
        ident = (fsec, entry.key.lower())
        if ident in memo:
            return memo[ident]
        if ident in stack:
            raise InterpolationError(f"cycle at {fsec}:{entry.key}")
        stack.append(ident)
        text, out, i = entry.value, [], 0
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
                sec, sep, k = ref.partition(":")
                if not sep:
                    sec, k = fsec, ref
                hit = self._find(sec, k)
                if hit is None:
                    raise InterpolationError(f"missing key {ref!r}")
                out.append(self._expand(hit[0], hit[1], stack, memo))
                i = close + 1
            else:
                raise InterpolationError("'$' must be '$$' or '${...}'")
        stack.pop()
        memo[ident] = "".join(out)
        return memo[ident]

    def get(self, section, key, default=_MISSING, raw=False):
        """Return the value (interpolated unless ``raw``) or ``default``."""
        hit = self._find(section, key)
        if hit is None:
            if default is _MISSING:
                raise KeyError((section, key))
            return default
        if raw:
            return hit[1].value
        return self._interpolate(hit)

    def _interpolate(self, hit):
        try:
            return self._expand(hit[0], hit[1], [], {})
        except RecursionError:
            raise InterpolationError("reference chain too deep") from None

    def _convert(self, section, key, default, convert):
        hit = self._find(section, key)
        if hit is None:
            if default is _MISSING:
                raise KeyError((section, key))
            return default
        return convert(self._interpolate(hit))

    def getint(self, section, key, default=_MISSING):
        """Integer value: decimal or 0x hex, ``_`` between digits."""
        def conv(s):
            if not _INT_RE.fullmatch(s):
                raise ValueError(f"invalid integer: {s!r}")
            s = s.replace("_", "")
            return int(s, 16 if s.lstrip("+-")[:2] in ("0x", "0X") else 10)
        return self._convert(section, key, default, conv)

    def getbool(self, section, key, default=_MISSING):
        """Boolean: yes/no, on/off, true/false, 1/0 (any case)."""
        def conv(s):
            try:
                return _BOOLS[s.lower()]
            except KeyError:
                raise ValueError(f"invalid boolean: {s!r}") from None
        return self._convert(section, key, default, conv)

    def getlist(self, section, key, default=_MISSING):
        """Comma-separated list with optional quoted items."""
        return self._convert(section, key, default, _split_list)

    # -- editing -----------------------------------------------------
    def set(self, section, key, value):
        """Set ``key`` in ``section``, editing the document text."""
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if section != "" and not NAME_RE.fullmatch(section):
            raise ValueError(f"invalid section name: {section!r}")
        if not KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key: {key!r}")
        lines = self._text.split("\n")
        if lines[-1] == "":
            lines.pop()
        ends_blank = not lines or not lines[-1].strip(WS)
        if self._doc.dangling and lines:
            lines[-1] = lines[-1][:-1]  # drop the join that would eat our line
        sec = self._doc.sections.get(section)
        entry = sec.entries.get(key.lower()) if sec else None
        enc = _encode(value)
        if entry is not None:
            new = f"{entry.key} = {enc}" if value else f"{entry.key} ="
            lines[entry.start:entry.end + 1] = [new]
        else:
            new = f"{key} = {enc}" if value else f"{key} ="
            if sec is not None and sec.entries:
                lines.insert(list(sec.entries.values())[-1].end + 1, new)
            elif section == "":
                lines.insert(0, new)
            elif sec is not None:
                lines.insert(sec.header_end + 1, new)
            else:
                if not ends_blank:
                    lines.append("")
                lines += [f"[{section}]", new]
        self._text = "\n".join(lines) + "\n"
        self._doc = parse(self._text)

    def dumps(self):
        """The document text."""
        return self._text
