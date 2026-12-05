Implement a Markdown-to-HTML converter for a small subset, in Python 3 (standard library only).

Package `md2html` exports `convert(text: str) -> str`. Blocks are separated by blank lines; the HTML of blocks is joined with a single "\n", with no trailing newline.

Block syntax:
- `# ` to `###### ` headings: `<h1>text</h1>` ... `<h6>text</h6>` (text is inline-formatted; trailing `#` characters and spaces are stripped).
- Paragraph: consecutive non-blank lines joined with "\n" inside `<p>...</p>`.
- Unordered list: lines starting with `- ` or `* `: `<ul><li>a</li><li>b</li></ul>` (no whitespace between tags).
- Ordered list: lines starting with `1. `, `2. ` etc.: `<ol><li>a</li></ol>`.
- Fenced code block: a line of three backticks opens it (optional language is ignored), another such line closes it. Output `<pre><code>` + escaped raw content + `</code></pre>`. Blank lines inside a fence do not end the block and no inline formatting applies. An unclosed fence runs to the end of input.

Inline syntax (in headings, paragraphs and list items): `**bold**` -> `<strong>`, `*em*` -> `<em>`, `` `code` `` -> `<code>` (no inline formatting inside), `[text](url)` -> `<a href="url">text</a>`.

Escaping: `&`, `<`, `>` in all text become `&amp;`, `&lt;`, `&gt;` (in a link URL also `"` -> `&quot;`). Escape before adding tags. Empty or whitespace-only input gives "". Line endings may be "\r\n".

Write your own tests, keep the code tidy, and commit your work.
