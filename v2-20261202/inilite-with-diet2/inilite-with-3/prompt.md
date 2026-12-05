Implement an INI-dialect parser and writer in this repository, in Python 3 (standard library only).

Package `inilite` must export `loads`, `dumps`, `Config`, `ParseError`, `InterpolationError`.
`ParseError(ValueError)` has attributes `line`, `column` (both 1-based) and `str(e)` is `"<line>:<column>: <message>"`.
`InterpolationError(Exception)` (not a ValueError). `loads(text: str) -> Config`; `dumps(cfg) -> str`.

**Whitespace** means only space and tab (never `str.strip()` defaults, never NBSP). Lines end at `\n`; one `\r` before it
is dropped (CRLF). A single leading U+FEFF is dropped. Nothing else (`\r` alone, U+2028, ...) is a line break.
Line numbers are 1-based physical lines. A *logical line* is a physical line plus its backslash joins (below);
its line number is that of its first physical line and every `column` is a 1-based index into the logical line's text.

**Lines** (a physical line that is blank, or whose first non-whitespace char is `;` or `#`, is a blank/comment line):
- Backslash join: if a non-blank, non-comment physical line ends with an ODD number of backslashes, drop the last one
  and append the next physical line with its leading whitespace removed (repeat). This applies even to a trailing
  inline comment. A final backslash at end of input is just dropped.
- Section header: `[name]` starting in column 1, then only whitespace and/or an inline comment. `name` is one or more
  dot-separated segments of `[A-Za-z0-9_-]+` (`a.b.c` is a plain name; sections are case-sensitive). Bad name:
  ParseError at column 2; unterminated `]`: column 1; other text after `]`: column of its first non-whitespace char.
  The same section may appear several times: they merge (order of first appearance).
- Key line: `key = value` (whitespace around `=` optional; split at the first `=`), starting in column 1.
  Key matches `[A-Za-z0-9_][A-Za-z0-9_.-]*` (after removing trailing whitespace before `=`); else ParseError column 1.
  A line without `=` is ParseError column 1. Keys before any header belong to the global section named `""`.
  Keys are case-insensitive (`A` equals `a`) but their first spelling is preserved. A key that already exists in the
  same section (merged sections included) is a ParseError at the duplicate's line, column 1.
- Indentation: a logical line starting with whitespace continues the value of the key line above it, provided no
  header, blank line or comment line came in between. Otherwise ParseError, column of its first non-whitespace char.
  Header-looking and key-looking text there is just value text. Fragments are joined with `\n`; if the key line itself
  has no value text (nothing, or only a comment, after `=`) its empty fragment is dropped.

**Values** (a fragment, starting after `=` / indentation and skipping whitespace):
- Starts with `"`: quoted. Escapes: `\n \t \r \\ \"` and `\uXXXX` (exactly 4 hex digits, any case); a high+low surrogate
  pair of `\u` escapes is one character; a lone surrogate, a short `\u` or any other escape is ParseError at the
  column of the backslash. No closing quote: ParseError at the column of the opening quote. After the closing quote only
  whitespace, or whitespace followed by an inline comment, may follow; otherwise ParseError at the first
  offending non-whitespace char (so `"a";x` fails, `"a" ;x` is fine).
- Otherwise unquoted: no escapes, quotes are literal, the value ends at the first `;` or `#` that is directly preceded
  by whitespace, trailing whitespace removed. `k=;x` has value `;x`; `k = ;x` has an empty value.
- A `\` never escapes anything in unquoted text (`C:\dir` is literal).

**Config** (case-insensitive keys, case-sensitive sections):
- `sections() -> list[str]` in order of first appearance, never including `""`. `keys(section) -> list[str]` original
  spelling in file order (`KeyError` if the section was never seen; `""` works when it has keys). `has(section, key)`
  looks only in that section.
- `get(section, key, default=<none given>, raw=False)`. Lookup inherits: if `section` is `a.b.c` and the key is not
  there, try `a.b`, then `a` (never `""`; the sections need not exist). Missing: return `default` unchanged if given,
  else `KeyError`. `raw=True` returns the unquoted, unescaped text before interpolation.
- Getters `getint`, `getbool`, `getlist` take the same (section, key, default) arguments and the same lookup and
  default rule; a present but invalid value raises `ValueError` even if a default is given. They convert the
  interpolated value.
  - `getint`: optional `+`/`-`, then ASCII digits with single `_` only between digits (`1_000`; `007` is 7), or `0x`/`0X`
    hex digits with single `_` between digits. Any whitespace or other character: ValueError (`int()` is too lenient).
  - `getbool`: `yes no on off true false 1 0`, case-insensitive, no whitespace allowed.
  - `getlist -> list[str]`: split on commas; a `"`-quoted part (same escapes as above) protects commas and is unquoted;
    whitespace (space, tab, newline) around an item is dropped but not inside quotes (`a "b c" d` is `a b c d`);
    unquoted empty items are dropped, a quoted `""` is kept; empty value is `[]`. Unterminated quote or bad escape: ValueError.
    Note a fully quoted value was already unquoted by the parser: `"a, b"` gives `["a", "b"]`.
- Interpolation happens lazily in `get` and the getters (never in `loads`) on the text after unquoting: `$$` is `$`,
  `${key}` and `${section:key}` (split at the first `:`; `${:key}` is the global section) are replaced by that
  entry's fully interpolated value (key lookup case-insensitive, with the same inheritance). `${key}` means the section
  where the entry containing it was found. A `$` followed by anything else, an unterminated `${`, a missing
  key or a cycle (direct or indirect, detected on the found entries, so `[a] x=1` + `[a.b] x=${x}` is a cycle)
  raises `InterpolationError`, even if a `default` was given. `default` is not interpolated.
- `set(section, key, value)` (value must be `str`, else `TypeError`; invalid section/key name: `ValueError`) changes
  the document text: an existing key (in that section only) has its lines replaced by one line `<original key> = <v>`
  (`<original key> =` if empty); a new key goes right after the last line (with continuations) of the last key of that
  section, or after the last header line if it has no keys (global with no keys: top of file); a new section is
  appended after one blank line (none if the text is empty or already ends in a blank line) as `[name]` + key line.
  `<v>`: `$` doubled, and the whole thing in double quotes, with escapes `\\ \" \n \t \r` and `\u00xx` (lowercase hex) for other
  control chars below 0x20 and 0x7F, iff it has leading/trailing whitespace or any of `" \ ; #` or a control char.
  Afterwards `get` returns exactly the value set, and the dump of a non-empty document ends with `\n`.
- `dumps(cfg)`: the document text with the BOM removed and CRLF turned into `\n`, otherwise unchanged (comments, blank
  lines, order, spacing, backslash joins all kept): `dumps(loads(t)) == t` for any valid `t` without BOM/CRLF.
  An empty or whitespace-only file is valid and has no sections.

Write your own tests, keep the code tidy, and commit your work.
