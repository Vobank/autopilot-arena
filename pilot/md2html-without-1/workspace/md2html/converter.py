import re

_HEADING = re.compile(r"(#{1,6}) (.*)")
_UL = re.compile(r"[-*] (.*)")
_OL = re.compile(r"\d+\. (.*)")
_FENCE = "```"

_INLINE = re.compile(
    r"`(?P<code>[^`]+)`"
    r"|\[(?P<text>[^\]]+)\]\((?P<url>[^)\s]+)\)"
)
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_EM = re.compile(r"\*(.+?)\*")


def _escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _emphasis(s: str) -> str:
    return _EM.sub(r"<em>\1</em>", _BOLD.sub(r"<strong>\1</strong>", s))


def _inline_escaped(s: str) -> str:
    """Format already-escaped text."""
    out = []
    pos = 0
    for m in _INLINE.finditer(s):
        out.append(_emphasis(s[pos:m.start()]))
        if m.group("code") is not None:
            out.append(f"<code>{m.group('code')}</code>")
        else:
            url = m.group("url").replace('"', "&quot;")
            out.append(f'<a href="{url}">{_inline_escaped(m.group("text"))}</a>')
        pos = m.end()
    out.append(_emphasis(s[pos:]))
    return "".join(out)


def _inline(s: str) -> str:
    return _inline_escaped(_escape(s))


def _list(lines, pattern, tag):
    items = []
    while lines and (m := pattern.fullmatch(lines[0])):
        items.append(f"<li>{_inline(m.group(1))}</li>")
        lines.pop(0)
    return f"<{tag}>{''.join(items)}</{tag}>"


def convert(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif line.strip().startswith(_FENCE):
            i += 1
            start = i
            while i < len(lines) and lines[i].strip() != _FENCE:
                i += 1
            code = _escape("\n".join(lines[start:i]))
            blocks.append(f"<pre><code>{code}</code></pre>")
            i += 1  # skip closing fence
        elif m := _HEADING.fullmatch(line):
            level = len(m.group(1))
            blocks.append(f"<h{level}>{_inline(m.group(2).rstrip(' #'))}</h{level}>")
            i += 1
        elif _UL.fullmatch(line) or _OL.fullmatch(line):
            pattern, tag = (_UL, "ul") if _UL.fullmatch(line) else (_OL, "ol")
            rest = lines[i:]
            n = len(rest)
            blocks.append(_list(rest, pattern, tag))
            i += n - len(rest)
        else:
            start = i
            while i < len(lines) and lines[i].strip():
                i += 1
            blocks.append(f"<p>{_inline(chr(10).join(lines[start:i]))}</p>")
    return "\n".join(blocks)
