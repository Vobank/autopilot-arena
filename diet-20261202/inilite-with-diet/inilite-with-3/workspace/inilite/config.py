"""The Config document model: lookup, interpolation, conversion, editing."""

from . import _parser
from ._text import encode_value, to_bool, to_int, to_list
from .errors import InterpolationError

_MISSING = object()


class Config:
    def __init__(self, text=""):
        self._load(text)

    def _load(self, text):
        self._lines = _parser.split_lines(text)
        self._final_newline = text.endswith("\n")
        self._sections = _parser.parse(self._lines)

    # ---- inspection -------------------------------------------------

    def sections(self):
        return [name for name in self._sections if name != ""]

    def keys(self, section):
        return [e.key for e in self._sections[section].entries.values()]

    def has(self, section, key):
        sec = self._sections.get(section)
        return sec is not None and key.lower() in sec.entries

    # ---- lookup and interpolation ----------------------------------

    def _find(self, section, key):
        """Return ``(section name, Entry)`` using parent inheritance, or None."""
        lkey = key.lower()
        while True:
            sec = self._sections.get(section)
            if sec is not None and lkey in sec.entries:
                return section, sec.entries[lkey]
            if section == "" or "." not in section:
                return None
            section = section.rpartition(".")[0]

    @staticmethod
    def _ident(found):
        return found[0], found[1].key.lower()

    def _refs(self, s, ctx):
        """Yield literal text (str) and referenced entries (tuples) of ``s``."""
        i, n = 0, len(s)
        while i < n:
            j = s.find("$", i)
            if j < 0:
                yield s[i:]
                return
            if j > i:
                yield s[i:j]
            nxt = s[j + 1:j + 2]
            if nxt == "$":
                yield "$"
                i = j + 2
            elif nxt == "{":
                close = s.find("}", j + 2)
                if close < 0:
                    raise InterpolationError("unterminated '${'")
                ref = s[j + 2:close]
                sec, sep, key = ref.partition(":")
                if not sep:
                    sec, key = ctx, ref
                found = self._find(sec, key)
                if found is None:
                    raise InterpolationError(f"missing key in reference {ref!r}")
                yield found
                i = close + 1
            else:
                raise InterpolationError("'$' must be followed by '$' or '{'")

    def _expand(self, root):
        """Fully interpolate an entry, iteratively (no recursion limit)."""
        memo = {}
        root_id = self._ident(root)
        on_path = {root_id}
        stack = [(root, [p for p in self._refs(root[1].raw, root[0]) if isinstance(p, tuple)])]
        while stack:
            found, deps = stack[-1]
            while deps:
                dep = deps.pop()
                dep_id = self._ident(dep)
                if dep_id in memo:
                    continue
                if dep_id in on_path:
                    raise InterpolationError(f"cyclic reference at {dep[0]}:{dep[1].key}")
                on_path.add(dep_id)
                parts = self._refs(dep[1].raw, dep[0])
                stack.append((dep, [p for p in parts if isinstance(p, tuple)]))
                break
            else:
                stack.pop()
                ident = self._ident(found)
                on_path.discard(ident)
                memo[ident] = "".join(
                    memo[self._ident(p)] if isinstance(p, tuple) else p
                    for p in self._refs(found[1].raw, found[0])
                )
        return memo[root_id]

    def _lookup(self, section, key, default, convert=None):
        found = self._find(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError(key)
            return default
        value = self._expand(found)
        return value if convert is None else convert(value)

    def get(self, section, key, default=_MISSING, raw=False):
        if raw:
            found = self._find(section, key)
            if found is not None:
                return found[1].raw
            if default is _MISSING:
                raise KeyError(key)
            return default
        return self._lookup(section, key, default)

    def getint(self, section, key, default=_MISSING):
        return self._lookup(section, key, default, to_int)

    def getbool(self, section, key, default=_MISSING):
        return self._lookup(section, key, default, to_bool)

    def getlist(self, section, key, default=_MISSING):
        return self._lookup(section, key, default, to_list)

    # ---- editing ------------------------------------------------------

    def set(self, section, key, value):
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if section != "" and not _parser.SECTION_RE.fullmatch(section):
            raise ValueError(f"invalid section name: {section!r}")
        if not _parser.KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key name: {key!r}")
        sec = self._sections.get(section)
        entry = sec.entries.get(key.lower()) if sec else None
        encoded = encode_value(value)
        if entry is not None:
            line = f"{entry.key} = {encoded}" if encoded else f"{entry.key} ="
            self._lines[entry.start:entry.end] = [line]
        else:
            line = f"{key} = {encoded}" if encoded else f"{key} ="
            if sec is not None and sec.entries:
                self._insert(next(reversed(sec.entries.values())).end, [line])
            elif sec is not None:
                self._insert(sec.header_end, [line])
            elif section == "":
                self._insert(0, [line])
            else:
                blank = not self._lines or _parser.is_blank(self._lines[-1])
                self._insert(len(self._lines),
                             ([] if blank else [""]) + [f"[{section}]", line])
        self._load("\n".join(self._lines) + "\n")

    def _insert(self, index, new_lines):
        lines = self._lines
        if index == len(lines) and lines and not _parser.is_skippable(lines[-1]):
            # A dangling final backslash would otherwise join the new lines.
            if _parser.odd_backslashes(lines[-1]):
                lines[-1] = lines[-1][:-1]
        lines[index:index] = new_lines

    def dumps(self):
        return "\n".join(self._lines) + ("\n" if self._final_newline else "")
