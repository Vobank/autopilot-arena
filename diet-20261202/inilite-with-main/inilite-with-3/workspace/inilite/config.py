"""The Config document: lookup, interpolation, typed getters and editing."""

import re
import sys

from . import _parser
from ._quote import WS, QuoteError, format_value, read_quoted
from .errors import InterpolationError

_MISSING = object()
_MAX_DEPTH = 20000  # recursion limit while resolving long reference chains
_MAX_LENGTH = 1 << 22  # cap on an interpolated value, against expansion bombs
_INT_RE = re.compile(
    r"[+-]?(?:[0-9]+(?:_[0-9]+)*|0[xX][0-9a-fA-F]+(?:_[0-9a-fA-F]+)*)")
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}


def normalize(text):
    """Drop one leading BOM and turn CRLF into LF."""
    if text.startswith("﻿"):
        text = text[1:]
    return text.replace("\r\n", "\n")


class Config:
    """A parsed document; ``dumps`` returns its (possibly edited) text."""

    def __init__(self, text=""):
        self._load(normalize(text))

    def _load(self, text):
        self._doc = _parser.parse(text)
        self._text = text

    # -- inspection ------------------------------------------------------

    def sections(self):
        return [name for name in self._doc if name != ""]

    def keys(self, section):
        return [e.key for e in self._doc[section].entries.values()]

    def has(self, section, key):
        sec = self._doc.get(section)
        return sec is not None and key.lower() in sec.entries

    def _lookup(self, section, key):
        """Find ``(entry, section it was found in)`` walking up parents."""
        key = key.lower()
        while True:
            sec = self._doc.get(section)
            if sec is not None and key in sec.entries:
                return sec.entries[key], section
            if "." not in section:
                return None
            section = section.rpartition(".")[0]

    # -- values ----------------------------------------------------------

    def get(self, section, key, default=_MISSING, raw=False):
        found = self._lookup(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError((section, key))
            return default
        if raw:
            return found[0].value
        return self._resolve(*found)

    def _resolve(self, entry, section):
        """Fully interpolated value of ``entry`` (found in ``section``)."""
        limit = sys.getrecursionlimit()
        sys.setrecursionlimit(max(limit, _MAX_DEPTH))
        try:
            return self._interpolate(entry, section, (), {"size": 0})
        except RecursionError:
            raise InterpolationError("references nested too deeply") from None
        finally:
            sys.setrecursionlimit(limit)

    def _interpolate(self, entry, section, stack, memo):
        if id(entry) in memo:
            return memo[id(entry)]
        if entry in stack:
            raise InterpolationError(f"cycle at {section!r}:{entry.key}")
        stack += (entry,)
        text = entry.value
        out = []
        i = 0
        while True:
            j = text.find("$", i)
            if j < 0:
                out.append(text[i:])
                result = "".join(out)
                memo[id(entry)] = result
                return result
            out.append(text[i:j])
            nxt = text[j + 1:j + 2]
            if nxt == "$":
                out.append("$")
                i = j + 2
            elif nxt == "{":
                end = text.find("}", j + 2)
                if end < 0:
                    raise InterpolationError("unterminated '${'")
                piece = self._reference(text[j + 2:end], section, stack, memo)
                memo["size"] += len(piece)
                if memo["size"] > _MAX_LENGTH:
                    raise InterpolationError("interpolated value too large")
                out.append(piece)
                i = end + 1
            else:
                raise InterpolationError(f"invalid '$' in {entry.key!r}")

    def _reference(self, ref, section, stack, memo):
        if ":" in ref:
            section, ref = ref.split(":", 1)
        found = self._lookup(section, ref)
        if found is None:
            raise InterpolationError(f"missing reference {section!r}:{ref}")
        found_entry, found_section = found
        return self._interpolate(found_entry, found_section, stack, memo)

    def _convert(self, convert, section, key, default):
        found = self._lookup(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError((section, key))
            return default
        return convert(self._resolve(*found))

    def getint(self, section, key, default=_MISSING):
        return self._convert(_to_int, section, key, default)

    def getbool(self, section, key, default=_MISSING):
        return self._convert(_to_bool, section, key, default)

    def getlist(self, section, key, default=_MISSING):
        return self._convert(_to_list, section, key, default)

    # -- editing ---------------------------------------------------------

    def set(self, section, key, value):
        if not isinstance(value, str):
            raise TypeError("value must be a str")
        if section != "" and not _parser.SECTION_RE.fullmatch(section):
            raise ValueError(f"invalid section name {section!r}")
        if not _parser.KEY_RE.fullmatch(key):
            raise ValueError(f"invalid key {key!r}")
        lines = _parser.split_lines(self._text)
        sec = self._doc.get(section)
        entry = sec.entries.get(key.lower()) if sec else None
        if entry is not None:
            new = _key_line(entry.key, value)
            lines[entry.start:entry.end + 1] = [new]
        else:
            new = _key_line(key, value)
            if sec is None and section != "":
                if lines and lines[-1].strip(WS):
                    lines.append("")
                lines += [f"[{section}]", new]
            else:
                _insert_after(lines, _last_line(sec), new)
        self._load("\n".join(lines) + "\n")


def _last_line(sec):
    """Index of the line after which a new key of ``sec`` goes (-1: top)."""
    if sec is None:
        return -1
    if sec.entries:
        return max(e.end for e in sec.entries.values())
    return sec.header_end if sec.header_end is not None else -1


def _insert_after(lines, index, new):
    # A dropped end-of-input backslash must not join the inserted line.
    if lines and index == len(lines) - 1 and _parser.odd_backslashes(lines[index]):
        lines[index] = lines[index][:-1]
    lines.insert(index + 1, new)


def _key_line(key, value):
    return f"{key} = {format_value(value)}" if value else f"{key} ="


def _to_int(text):
    if not _INT_RE.fullmatch(text):
        raise ValueError(f"invalid integer {text!r}")
    digits = text.replace("_", "")
    return int(digits, 16 if "x" in digits.lower() else 10)


def _to_bool(text):
    try:
        return _BOOLS[text.lower()]
    except KeyError:
        raise ValueError(f"invalid boolean {text!r}") from None


def _to_list(text):
    items = []
    cur = []  # pieces of the current item
    started = False  # item has content or a quoted part
    pending = ""  # whitespace seen since the last piece
    i = 0
    while i < len(text):
        c = text[i]
        if c == ",":
            if started:
                items.append("".join(cur))
            cur, started, pending = [], False, ""
            i += 1
        elif c in " \t\n":
            pending += c
            i += 1
        else:
            if started:
                cur.append(pending)
            pending = ""
            started = True
            if c == '"':
                try:
                    piece, i = read_quoted(text, i)
                except QuoteError as exc:
                    raise ValueError(exc.message) from None
            else:
                piece, i = c, i + 1
            cur.append(piece)
    if started:
        items.append("".join(cur))
    return items
