Implement a tiny in-memory SQL engine with optional file persistence in this repository, in Python 3 (standard library only).

Package `minisql` must export `connect`, `Database`, `SQLError`, `ExecutionError`.
`connect(path=None) -> Database`. `Database` has `execute(sql) -> list[tuple]`, `executescript(sql) -> list[tuple]`,
the attribute `columns` (list of str, initially `[]`), the bool attribute `in_transaction`, and `close()` (rolls back an open transaction).
`SQLError(ValueError)` has `line`, `column` (1-based) and `str(e) == "<line>:<column>: <message>"`; it is raised for every
lexical or syntax error. `ExecutionError(Exception)` (not an `SQLError`, not a `ValueError`) is raised for every other
failure. Messages marked *exact* below are exact (case and punctuation); for all others only the exception class matters.
Passing a non-`str` to `execute`/`executescript` is a `TypeError`.

## Lexical rules
- Whitespace is only space, tab, `\r`, `\n`. Comments: `-- ...` up to (not including) the next `\n`, and `/* ... */` (not nested).
  Any other character that is not part of a token is a lexical error. Columns count characters since the last `\n`;
  `line`/`column` point at the first character of the offending token (see below).
- Keywords and identifiers are case-insensitive. Identifier: `[A-Za-z_][A-Za-z0-9_]*`. Reserved words (never identifiers):
  SELECT FROM WHERE AND OR NOT NULL IS IN LIKE BETWEEN AS ORDER BY GROUP HAVING LIMIT OFFSET DISTINCT ASC DESC JOIN INNER
  LEFT OUTER ON INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE DROP IF EXISTS PRIMARY KEY UNIQUE DEFAULT BEGIN COMMIT
  ROLLBACK TRANSACTION INTEGER REAL TEXT. Function names (COUNT, UPPER, ...) are ordinary identifiers followed by `(`.
- Numbers: unsigned `[0-9]+` is an INTEGER (arbitrary precision); `[0-9]+.[0-9]*` or `.[0-9]+`, optionally followed by an
  exponent `[eE][+-]?[0-9]+`, or digits with an exponent, is a REAL (`1.`, `.5`, `1e3`, `2.5E-1`). A number immediately
  followed by an ASCII letter or `_` is an error at the number's first character. A sign is never part of a number
  (`1--2` is `1` followed by a comment).
- Strings: `'...'`, with `''` meaning one quote (`'it''s'` is `it's`); they may contain newlines. No other escapes.
  Unterminated string/comment: error at the opening `'` / `/*`.
- Operators: `= <> != < <= > >= || + - * / % ( ) , . ;` (`!=` is the same as `<>`).
- The whole text is tokenized first: a lexical error anywhere is reported (the first one by position) before any syntax error.
- Syntax errors are reported at the start of the first token that cannot continue the statement; at the end of input
  the position is just after the last character of the text (it counts comments and whitespace).

## Statements and scripts
`execute(sql)` accepts exactly one statement, optionally followed by `;`, and returns its rows (SELECT) or `[]`.
It parses the first statement; if after it (and optional `;`) any further token follows, that is an `SQLError`
at that token; text with no statement at all is an `SQLError` at the end of the input. Stray `;` are ignored.
`executescript(sql)` parses ALL statements first (any syntax error: nothing runs), then runs them in order and returns
the result of the last one (`[]` if there is none). A failing statement raises and stops the script; statements that
already succeeded stay applied (subject to transaction rules). Line/column refer to the whole text.
`db.columns` is set by each successful SELECT only (not by other statements, not by failed ones).

## DDL
- `CREATE TABLE [IF NOT EXISTS] t (col TYPE [constraints], ...)`; TYPE is INTEGER, REAL or TEXT; constraints, in any
  order: `PRIMARY KEY`, `NOT NULL`, `UNIQUE`, `DEFAULT <literal>` (literal: number with optional `+`/`-`, string, or NULL).
  PRIMARY KEY implies NOT NULL and UNIQUE; at most one primary key column, else `ExecutionError("multiple primary keys for table <t>")`.
  Table and column names are case-insensitive; the spelling of the CREATE statement is the *declared* name.
  Errors (exact): `table already exists: <t>` (name as written in the failing statement), `duplicate column name: <c>`.
  A DEFAULT must pass the column type check below (checked at CREATE).
- `DROP TABLE [IF EXISTS] t`. Error (exact): `no such table: <t>` (as written).

## Types and storage
Values are Python `int` (INTEGER), `float` (REAL), `str` (TEXT), `None` (NULL). Storing into a column (INSERT, UPDATE, DEFAULT):
NULL is allowed unless NOT NULL/PRIMARY KEY; INTEGER columns accept only integers (a REAL such as `3.0` is rejected);
REAL columns accept integers and reals and store a `float`; TEXT columns accept only text. Errors (exact):
`type mismatch for column <declared name>: expected <TYPE>, got <INTEGER|REAL|TEXT>`,
`NOT NULL constraint failed: <table>.<column>`, `UNIQUE constraint failed: <table>.<column>` (declared spellings).
UNIQUE: NULLs never collide with each other; text is compared exactly (case-sensitive); `1` and `1.0` collide.

## INSERT / UPDATE / DELETE
- `INSERT INTO t [(c1, c2, ...)] VALUES (e, ...), (e, ...)`. Without a column list all columns in declared order. Omitted
  columns get their DEFAULT (else NULL). Value expressions have no columns. A row with the wrong number of values:
  `expected <N> values, got <M>` (exact). Unknown column: `no such column: <c>` (as written); a column listed twice:
  `duplicate column name: <c>`. Names/functions in all value expressions are resolved before any row is processed;
  then rows are processed in order, each completely (value count, then for each column in table order the type check
  then NOT NULL, then UNIQUE per column in table order, against existing rows and earlier rows of the same statement).
- `UPDATE t SET c = e [, c = e ...] [WHERE e]`: for every row the right sides are evaluated against the OLD row
  (`SET a = b, b = a` swaps). Type/NOT NULL checks per row; UNIQUE is checked once at the end, against the final table
  (so `UPDATE t SET id = id + 1` over ids 1,2,3 succeeds), reporting the first violating column in table order.
  `no such column` / `duplicate column name` as for INSERT.
- `DELETE FROM t [WHERE e]`.
- Every statement is atomic: if it raises, the database is exactly as before it. Rows keep insertion order; UPDATE keeps
  a row's position.
- WHERE/ON/HAVING keep a row only if the condition is TRUE: a nonzero number. NULL and zero drop it; TEXT is an ExecutionError.

## Expressions
Precedence, lowest first: `OR`; `AND`; `NOT`; comparison level (`= <> != < <= > >=`, `IS [NOT] NULL`, `[NOT] IN (list)`,
`[NOT] BETWEEN a AND b`, `[NOT] LIKE`; chains such as `a = b = c` associate left); `||`; `+ -`; `* / %`; unary `- +`;
primary (literal, NULL, `col`, `table.col`, function call, parenthesised expression). BETWEEN's bounds and LIKE's pattern
bind at the `||` level.
- Booleans are INTEGER `1`/`0` or NULL (`SELECT 1 = 1` gives `[(1,)]`). Three-valued logic: NULL propagates through
  comparisons, arithmetic, `||`, LIKE, BETWEEN; `NULL = NULL` is NULL; `x IS NULL` is always 1/0.
  AND: 0 if either side is 0, else NULL if either is NULL, else 1. OR: 1 if either is 1, else NULL if either is NULL, else 0.
  NOT NULL is NULL. AND/OR/NOT operands must be NULL or numbers (nonzero is true); TEXT is an ExecutionError.
  Nothing short-circuits: both operands are always evaluated, so `0 AND 'a' < 1` is an ExecutionError.
- Comparison: numbers compare numerically (`1 = 1.0` is 1); text by code point; number versus text is an ExecutionError.
- `x IN (a, b, ...)`: NULL if x is NULL; else 1 if some element equals x; else NULL if some element is NULL; else 0.
  Every element is evaluated and compared. `NOT IN` is the NOT of that. `BETWEEN` means `x >= a AND x <= b`.
- LIKE: `%` matches any sequence (also empty, also newlines), `_` exactly one character, all else literally;
  the whole string must match; case-sensitive; both operands must be TEXT (or NULL).
- Arithmetic needs numbers (TEXT is an ExecutionError). INTEGER op INTEGER is INTEGER, otherwise REAL. `/` on two integers
  truncates toward zero (`7/2` = 3, `-7/2` = -3). `%` on two integers gives the remainder with the sign of the left
  operand (`-7 % 3` = -1); on reals it is `math.fmod`. Division or modulo by zero (`0` or `0.0`) is NULL, not an error.
- `||` concatenates two TEXT values (anything else but NULL is an ExecutionError).
- Scalar functions (name case-insensitive; a wrong argument count is `wrong number of arguments to <NAME>`, NAME upper-case;
  an unknown name is `no such function: <name>` as written; all checked before execution): `UPPER(s)`, `LOWER(s)`
  (only ASCII letters change), `LENGTH(s)` (code points), `ABS(n)`, `TYPEOF(x)` (`'integer'`, `'real'`, `'text'`, `'null'`),
  `COALESCE(a, b, ...)` (first non-NULL; all arguments are evaluated). All but TYPEOF/COALESCE return NULL for NULL and raise
  ExecutionError for the wrong type.
- Aggregates `COUNT(*)`, `COUNT(e)`, `SUM(e)`, `AVG(e)`, `MIN(e)`, `MAX(e)` take exactly one argument (only COUNT takes `*`).
  They ignore NULL inputs. COUNT(*) counts rows, COUNT(e) non-NULL values (0 for no rows). SUM: INTEGER if all inputs are
  integers, else REAL (added in row order); NULL if there are no non-NULL inputs. AVG: always REAL, NULL if none.
  MIN/MAX: all numbers or all text (mixed is an ExecutionError); NULL if none. Aggregates are only allowed in the select
  list, HAVING and ORDER BY and cannot be nested; elsewhere `misuse of aggregate function <NAME>`.

## SELECT
`SELECT [DISTINCT] item, ... [FROM t [[AS] alias] {[INNER] JOIN | LEFT [OUTER] JOIN} t2 [[AS] alias] ON e ...]
[WHERE e] [GROUP BY e, ...] [HAVING e] [ORDER BY e [ASC|DESC], ...] [LIMIT n [OFFSET m]]`. `FROM` is optional (one empty row).
`n`, `m` are unsigned integer literals; OFFSET requires LIMIT. An item is `*`, `q.*`, or `expr [[AS] alias]`.
- Without ORDER BY, rows come in natural order: table order; joins are nested loops with the left row outermost and the
  right table in table order; for LEFT JOIN a left row with no match yields one row with NULLs for the right table.
  The ON expression may use all tables up to and including the joined one. WHERE is applied after all joins.
- Name resolution (all done before any row is processed, so errors occur even for empty tables): `col` must match exactly
  one column of all FROM tables, else `no such column: <col>` / `ambiguous column name: <col>` (exact, as written;
  `q.col` as `q.col`). `q` is the alias if one was given (then the table name is hidden), else the table name. Using
  the same name twice in FROM is an ExecutionError. Unknown table: `no such table: <name>`.
- `db.columns` (after a SELECT): alias as written if present; else the declared name for a plain column reference (however
  it was spelled in the query); else the exact source text of the expression from its first to its last token (inner
  whitespace and comments kept, e.g. `count(*)`, `a +  1`). `*` expands to declared names, in FROM order.
- Aggregate query: it has GROUP BY, or HAVING, or an aggregate in the select list or ORDER BY. Rows are grouped by the
  tuple of GROUP BY values (NULLs form one group; `1` and `1.0` the same group); groups in order of first appearance. Without GROUP BY
  there is exactly one group, even over zero rows (so `SELECT COUNT(*) FROM empty` gives `[(0,)]`); with GROUP BY and no rows
  the result is empty. Every column reference outside an aggregate (select list, HAVING, ORDER BY) must be a column
  that appears as a bare column reference in GROUP BY, else ExecutionError (checked before execution). HAVING filters groups.
- Pipeline: rows, WHERE, grouping, HAVING, output values, DISTINCT (keeps the first of equal output rows; NULLs equal),
  ORDER BY, OFFSET, LIMIT.
- ORDER BY item: an integer literal `k` means output column k (1-based; out of range: `ORDER BY position <k> out of range`);
  a bare identifier equal (case-insensitively) to an explicit alias of an output column means that column; otherwise it is an
  expression over the source row (or group). NULL sorts before every value (so DESC puts NULLs last). The sort is stable
  (equal keys keep their previous order, also for DESC); keys are compared like `<` (numbers numerically, text by
  code point); if one key position holds both numbers and text it is an ExecutionError.

## Transactions
`BEGIN [TRANSACTION]`, `COMMIT [TRANSACTION]`, `ROLLBACK [TRANSACTION]`. `in_transaction` reflects the state. `BEGIN` inside a
transaction: `cannot start a transaction within a transaction`; COMMIT/ROLLBACK outside: `no transaction is active`
(both ExecutionError). ROLLBACK restores all tables, schemas included (CREATE/DROP are undone too). A failing statement
inside a transaction undoes only itself; the transaction stays open.

## Persistence
`connect(path)` (str or path-like) opens the file if it exists (empty file = empty database; a missing file is not
created until the first write). Without a transaction every successful non-SELECT statement writes the whole database
right after it; `COMMIT` writes it; statements inside a transaction do not write. Writing: serialize to a temporary file in the
same directory, then `os.replace(tmp, path)` (call it as `os.replace`). If writing fails (`OSError`) the temporary file is removed,
the old file is untouched, `ExecutionError` is raised, and the statement is undone (a failed COMMIT leaves the transaction open).
Format (UTF-8, lines end with `\n`, file ends with `\n`): line 1 `MINISQL 1`; then for each table in creation order one JSON line
`{"table": <declared name>, "columns": [...], "rows": <N>}` where each column is an object with the keys `name`, `type`,
`primary_key`, `not_null`, `unique`, `default` (JSON null if none), followed by N lines, each a JSON array with one value
per column (ASCII-only JSON via `json.dumps`; readers accept any JSON whitespace). An empty database is just line 1.
Reading restores everything exactly (types, declared names, constraints, defaults, row order, `1.0` stays a float);
a bad header, bad JSON or a wrong row count is `ExecutionError("corrupt database file...")`.

Write your own tests, keep the code tidy, and commit your work.
