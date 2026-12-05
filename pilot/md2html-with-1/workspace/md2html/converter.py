"""Block and inline conversion for a small Markdown subset."""

import re

_HEADING = re.compile(r"(#{1,6}) (.*)")
_UL_ITEM = re.compile(r"[-*] (.*)")
_OL_ITEM = re.compile(r"\d+\. (.*)")
_FENCE_OPEN = "```"

# Alternatives are tried in order at each position.
_INLINE = re.compile(
    r"`(?P<code>[^`]+)`"
    r"|\[(?P<text>[^\]]*)\]\((?P<url>[^)]*)\)"
    r"|\*\*(?P<bold>.+?)\*\*"
    r"|\*(?P<em>[^*\s](?:[^*]*[^*\s])?)\*"
)


def _escape(text: str, quotes: bool = False) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return text.replace('"', "&quot;") if quotes else text


def _inline(text: str) -> str:
    out = []
    pos = 0
    for m in _INLINE.finditer(text):
        out.append(_escape(text[pos:m.start()]))
        if m.group("code") is not None:
            out.append(f"<code>{_escape(m.group('code'))}</code>")
        elif m.group("url") is not None:
            href = _escape(m.group("url"), quotes=True)
            out.append(f'<a href="{href}">{_inline(m.group("text"))}</a>')
        elif m.group("bold") is not None:
            out.append(f"<strong>{_inline(m.group('bold'))}</strong>")
        else:
            out.append(f"<em>{_inline(m.group('em'))}</em>")
        pos = m.end()
    out.append(_escape(text[pos:]))
    return "".join(out)


def _is_fence_open(line: str) -> bool:
    return line.startswith(_FENCE_OPEN)


def _is_fence_close(line: str) -> bool:
    return line.strip() == _FENCE_OPEN


def _render_text_block(lines: list) -> str:
    """Render a run of non-blank, non-fence lines."""
    if len(lines) == 1:
        m = _HEADING.fullmatch(lines[0])
        if m:
            level = len(m.group(1))
            return f"<h{level}>{_inline(m.group(2).rstrip(' #'))}</h{level}>"
    for item_re, tag in ((_UL_ITEM, "ul"), (_OL_ITEM, "ol")):
        matches = [item_re.fullmatch(line) for line in lines]
        if all(matches):
            items = "".join(f"<li>{_inline(m.group(1))}</li>" for m in matches)
            return f"<{tag}>{items}</{tag}>"
    return f"<p>{_inline(chr(10).join(lines))}</p>"


def convert(text: str) -> str:
    """Convert Markdown ``text`` to HTML; blocks are joined with newlines."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    current = []
    i = 0

    def flush():
        if current:
            blocks.append(_render_text_block(current))
            current.clear()

    while i < len(lines):
        line = lines[i]
        if _is_fence_open(line):
            flush()
            i += 1
            code = []
            while i < len(lines) and not _is_fence_close(lines[i]):
                code.append(lines[i])
                i += 1
            blocks.append(f"<pre><code>{_escape(chr(10).join(code))}</code></pre>")
        elif not line.strip():
            flush()
        else:
            current.append(line)
        i += 1
    flush()
    return "\n".join(blocks)
