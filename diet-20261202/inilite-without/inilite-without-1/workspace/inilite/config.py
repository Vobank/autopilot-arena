"""Core implementation: parsing, lookup, interpolation and editing."""
import re

WS = " \t"
_NAME_RE = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*")
_KEY_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_HEX = frozenset("0123456789abcdefABCDEF")
_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
_INT_RE = re.compile(r"[+-]?[0-9]+(_[0-9]+)*")
_HEXINT_RE = re.compile(r"([+-]?)0[xX]([0-9a-fA-F]+(_[0-9a-fA-F]+)*)")
_BOOLS = {"yes": True, "on": True, "true": True, "1": True,
          "no": False, "off": False, "false": False, "0": False}
_MISSING = object()


class ParseError(ValueError):
    def __init__(self, message, line, column):
        super().__init__("%d:%d: %s" % (line, column, message))
        self.message = message
        self.line = line
        self.column = column


class InterpolationError(Exception):
    pass


class _QuoteError(Exception):
    """Bad escape, unterminated quote or junk after a quote; `pos` indexes the text."""

    def __init__(self, pos, message):
        super().__init__(message)
        self.pos = pos
        self.message = message


def _hex4(s, i):
    h = s[i:i + 4]
    if len(h) == 4 and all(c in _HEX for c in h):
        return int(h, 16)
    return None


def _escape(s, i):
    """Decode the escape whose backslash is at s[i]; return (next_index, char)."""
    e = s[i + 1:i + 2]
    if e in _SIMPLE_ESCAPES:
        return i + 2, _SIMPLE_ESCAPES[e]
    if e == "u":
        cp = _hex4(s, i + 2)
        if cp is not None:
            if 0xD800 <= cp <= 0xDBFF:
                lo = _hex4(s, i + 8) if s[i + 6:i + 8] == "\\u" else None
                if lo is not None and 0xDC00 <= lo <= 0xDFFF:
                    return i + 12, chr(0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00))
            elif not 0xDC00 <= cp <= 0xDFFF:
                return i + 6, chr(cp)
    raise _QuoteError(i, "invalid escape sequence")


def _read_quoted(s, start):
    """Read a quoted string opening at s[start]; return (text, index_after)."""
    out = []
    i = start + 1
    while i < len(s):
        c = s[i]
        if c == '"':
            return "".join(out), i + 1
        if c == "\\":
            i, c = _escape(s, i)
        else:
            i += 1
        out.append(c)
    raise _QuoteError(start, "unterminated quoted string")


def _skip_ws(s, i):
    while i < len(s) and s[i] in WS:
        i += 1
    return i


def _parse_value(s, pos):
    """Parse a fragment starting at s[pos]; return (value, has_text)."""
    p = _skip_ws(s, pos)
    if p < len(s) and s[p] == '"':
        value, end = _read_quoted(s, p)
        q = _skip_ws(s, end)
        if q < len(s) and not (q > end and s[q] in ";#"):
            raise _QuoteError(q, "unexpected text after closing quote")
        return value, True
    k = p
    while k < len(s):
        if s[k] in ";#" and k > 0 and s[k - 1] in WS:
            break
        k += 1
    value = s[p:k].rstrip(WS)
    return value, value != ""


class _Entry:
    __slots__ = ("key", "fragments", "value", "start", "end")

    def __init__(self, key, start):
        self.key = key
        self.fragments = []
        self.value = ""
        self.start = start  # index of the first physical line
        self.end = start    # index of the last physical line


def _is_blank_or_comment(line):
    s = line.lstrip(WS)
    return s == "" or s[0] in ";#"


def _odd_backslashes(s):
    return (len(s) - len(s.rstrip("\\"))) % 2 == 1


class Config:
    def __init__(self, text=""):
        if text.startswith("﻿"):
            text = text[1:]
        self._text = text.replace("\r\n", "\n")
        self._parse()

    # ---- parsing -------------------------------------------------------
    def _parse(self):
        lines = self._text.split("\n")
        n = len(lines)
        data = {}        # section -> {lowercase key: _Entry}
        header_end = {}  # section -> index of its last header line
        order = []
        section = ""
        prev = None
        i = 0
        while i < n:
            first = i
            logical = lines[i]
            if _is_blank_or_comment(logical):
                prev = None
                i += 1
                continue
            while _odd_backslashes(logical):
                logical = logical[:-1]
                if i + 1 >= n:
                    break
                i += 1
                logical += lines[i].lstrip(WS)
            lineno = first + 1
            try:
                if logical[0] in WS:
                    if prev is None:
                        raise ParseError("unexpected indentation", lineno,
                                         _skip_ws(logical, 0) + 1)
                    prev.fragments.append(_parse_value(logical, 0)[0])
                    prev.end = i
                elif logical[0] == "[":
                    section = self._parse_header(logical, lineno)
                    if section not in data:
                        data[section] = {}
                        order.append(section)
                    header_end[section] = i
                    prev = None
                else:
                    prev = self._parse_key(logical, lineno, first)
                    prev.end = i
                    store = data.setdefault(section, {})
                    if section not in order:
                        order.append(section)
                    if prev.key.lower() in store:
                        raise ParseError("duplicate key %r" % prev.key, lineno, 1)
                    store[prev.key.lower()] = prev
            except _QuoteError as e:
                raise ParseError(e.message, lineno, e.pos + 1) from None
            i += 1
        for d in data.values():
            for e in d.values():
                e.value = "\n".join(e.fragments)
        self._data = data
        self._header_end = header_end
        self._order = order

    @staticmethod
    def _parse_header(logical, lineno):
        j = logical.find("]")
        if j < 0:
            raise ParseError("unterminated section header", lineno, 1)
        if not _NAME_RE.fullmatch(logical[1:j]):
            raise ParseError("invalid section name", lineno, 2)
        k = _skip_ws(logical, j + 1)
        if k < len(logical) and logical[k] not in ";#":
            raise ParseError("unexpected text after section header", lineno, k + 1)
        return logical[1:j]

    @staticmethod
    def _parse_key(logical, lineno, start):
        eq = logical.find("=")
        if eq < 0:
            raise ParseError("expected 'key = value'", lineno, 1)
        key = logical[:eq].rstrip(WS)
        if not _KEY_RE.fullmatch(key):
            raise ParseError("invalid key", lineno, 1)
        entry = _Entry(key, start)
        value, has_text = _parse_value(logical, eq + 1)
        if has_text:
            entry.fragments.append(value)
        return entry

    # ---- inspection ----------------------------------------------------
    def sections(self):
        return [s for s in self._order if s != ""]

    def keys(self, section):
        return [e.key for e in self._data[section].values()]

    def has(self, section, key):
        return key.lower() in self._data.get(section, ())

    def _find(self, section, key):
        lk = key.lower()
        while True:
            entry = self._data.get(section, {}).get(lk)
            if entry is not None:
                return section, entry
            if "." not in section:
                return None
            section = section.rpartition(".")[0]

    # ---- interpolation -------------------------------------------------
    def _resolve(self, found, stack=()):
        section, entry = found
        ident = (section, entry.key.lower())
        if ident in stack:
            raise InterpolationError("cycle detected at %s:%s" % ident)
        stack += (ident,)
        text = entry.value
        out = []
        i = 0
        while i < len(text):
            c = text[i]
            i += 1
            if c != "$":
                out.append(c)
                continue
            nxt = text[i:i + 1]
            if nxt == "$":
                out.append("$")
                i += 1
            elif nxt == "{":
                j = text.find("}", i + 1)
                if j < 0:
                    raise InterpolationError("unterminated '${'")
                ref = text[i + 1:j]
                sec, sep, key = ref.partition(":")
                if not sep:
                    sec, key = section, ref
                target = self._find(sec, key)
                if target is None:
                    raise InterpolationError("unknown reference ${%s}" % ref)
                out.append(self._resolve(target, stack))
                i = j + 1
            else:
                raise InterpolationError("invalid '$' in value")
        return "".join(out)

    # ---- getters -------------------------------------------------------
    def get(self, section, key, default=_MISSING, raw=False):
        found = self._find(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError((section, key))
            return default
        return found[1].value if raw else self._resolve(found)

    def _convert(self, section, key, default, conv):
        found = self._find(section, key)
        if found is None:
            if default is _MISSING:
                raise KeyError((section, key))
            return default
        return conv(self._resolve(found))

    def getint(self, section, key, default=_MISSING):
        return self._convert(section, key, default, _to_int)

    def getbool(self, section, key, default=_MISSING):
        return self._convert(section, key, default, _to_bool)

    def getlist(self, section, key, default=_MISSING):
        return self._convert(section, key, default, _to_list)

    # ---- editing -------------------------------------------------------
    def set(self, section, key, value):
        if not isinstance(value, str):
            raise TypeError("value must be str")
        if section != "" and not _NAME_RE.fullmatch(section):
            raise ValueError("invalid section name %r" % (section,))
        if not _KEY_RE.fullmatch(key):
            raise ValueError("invalid key %r" % (key,))
        if self._text and not self._text.endswith("\n"):
            # Terminate the last line first so a dangling backslash cannot
            # join with what we insert.
            self._text += "\n"
            self._parse()
        lines = self._text.split("\n")
        existing = self._data.get(section, {}).get(key.lower())
        if existing is not None:
            lines[existing.start:existing.end + 1] = [_key_line(existing.key, value)]
        else:
            new = _key_line(key, value)
            entries = self._data.get(section)
            if entries:
                lines.insert(list(entries.values())[-1].end + 1, new)
            elif section in self._header_end:
                lines.insert(self._header_end[section] + 1, new)
            elif section == "":
                lines.insert(0, new)
            else:
                if self._text:
                    lines.pop()  # the empty piece after the final "\n"
                    if lines[-1].strip(WS) != "":
                        lines.append("")  # separating blank line
                else:
                    lines = []
                lines += ["[%s]" % section, new, ""]
        text = "\n".join(lines)
        if text and not text.endswith("\n"):
            text += "\n"
        self._text = text
        self._parse()


def _key_line(key, value):
    body = _encode(value)
    return "%s = %s" % (key, body) if body else "%s =" % key


def _encode(value):
    value = value.replace("$", "$$")
    needs_quotes = (value[:1] in WS or value[-1:] in WS) and value != "" or any(
        c in '"\\;#' or ord(c) < 0x20 or ord(c) == 0x7F for c in value)
    if not needs_quotes:
        return value
    out = []
    for c in value:
        if c in '\\"':
            out.append("\\" + c)
        elif c in "\n\t\r":
            out.append({"\n": "\\n", "\t": "\\t", "\r": "\\r"}[c])
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append("\\u%04x" % ord(c))
        else:
            out.append(c)
    return '"%s"' % "".join(out)


def _to_int(s):
    if _INT_RE.fullmatch(s):
        return int(s.replace("_", ""))
    m = _HEXINT_RE.fullmatch(s)
    if m:
        return int(m.group(1) + m.group(2).replace("_", ""), 16)
    raise ValueError("invalid integer: %r" % (s,))


def _to_bool(s):
    try:
        return _BOOLS[s.lower()]
    except KeyError:
        raise ValueError("invalid boolean: %r" % (s,)) from None


def _to_list(s):
    items = []
    parts = []  # (text, quoted) pieces of the current item
    buf = []

    def end_piece():
        if buf:
            parts.append(("".join(buf), False))
            buf.clear()

    def end_item():
        end_piece()
        for idx, strip in ((0, str.lstrip), (-1, str.rstrip)):
            while parts and not parts[idx][1]:
                t = strip(parts[idx][0], " \t\n")
                if t:
                    parts[idx] = (t, False)
                    break
                del parts[idx]
        if parts:
            items.append("".join(p[0] for p in parts))
        parts.clear()

    i = 0
    while i < len(s):
        c = s[i]
        if c == '"':
            end_piece()
            try:
                text, i = _read_quoted(s, i)
            except _QuoteError as e:
                raise ValueError(e.message) from None
            parts.append((text, True))
            continue
        if c == ",":
            end_item()
        else:
            buf.append(c)
        i += 1
    end_item()
    return items


def loads(text):
    return Config(text)


def dumps(cfg):
    return cfg._text
