"""Parsing of link labels, destinations, titles and reference definitions."""
import re
from .utils import normalize_label, unescape_string, ASCII_PUNCT

LABEL_RE = re.compile(r"\[(?:[^\\\[\]]|\\.){0,1000}\]", re.S)
TITLE_RE = re.compile(
    r'"(?:\\.|[^"\\\x00])*"|\'(?:\\.|[^\'\\\x00])*\'|\((?:\\.|[^()\\\x00])*\)', re.S)
ANGLE_RE = re.compile(r"<(?:[^<>\n\\\x00]|\\.)*>", re.S)


def skip_spnl(s, i):
    n = len(s)
    while i < n and s[i] in " \t":
        i += 1
    if i < n and s[i] == "\n":
        i += 1
        while i < n and s[i] in " \t":
            i += 1
    return i


def parse_destination(s, i):
    """Return (raw_destination_unescaped, end) or (None, i). Empty raw allowed."""
    n = len(s)
    if i < n and s[i] == "<":
        m = ANGLE_RE.match(s, i)
        if not m:
            return None, i
        return unescape_string(s[i + 1:m.end() - 1]), m.end()
    depth = 0
    j = i
    while j < n:
        c = s[j]
        if c == "\\" and j + 1 < n and s[j + 1] in ASCII_PUNCT:
            j += 2
        elif c == "(":
            depth += 1
            j += 1
            if depth > 32:
                return None, i
        elif c == ")":
            if depth == 0:
                break
            depth -= 1
            j += 1
        elif c <= " " or c == "\x7f":
            break
        else:
            j += 1
    if depth != 0:
        return None, i
    return unescape_string(s[i:j]), j


def parse_title(s, i):
    m = TITLE_RE.match(s, i)
    if not m:
        return None, i
    return unescape_string(s[i + 1:m.end() - 1]), m.end()


def parse_reference(s, refmap):
    """Parse one reference definition at start of s. Return chars consumed (0 if none)."""
    m = LABEL_RE.match(s, 0)
    if not m:
        return 0
    label = s[1:m.end() - 1]
    if len(label) > 999 or not label.strip(" \t\r\n"):
        return 0
    n = len(s)
    i = m.end()
    if i >= n or s[i] != ":":
        return 0
    i = skip_spnl(s, i + 1)
    if i >= n:
        return 0
    angle = s[i] == "<"
    dest, i2 = parse_destination(s, i)
    if dest is None or (not angle and i2 == i):
        return 0
    title = None
    j = skip_spnl(s, i2)
    end = None
    if j > i2:
        t, j2 = parse_title(s, j)
        if t is not None:
            k = j2
            while k < n and s[k] in " \t":
                k += 1
            if k >= n or s[k] == "\n":
                title = t
                end = min(k + 1, n)
    if end is None:
        k = i2
        while k < n and s[k] in " \t":
            k += 1
        if k >= n or s[k] == "\n":
            end = min(k + 1, n)
        else:
            return 0
    key = normalize_label(label)
    if key not in refmap:
        refmap[key] = (dest, title)
    return end
