"""Recursive-descent parser producing tuple-based ASTs.

Expression nodes (tuples, first element is the kind):
  ('lit', v) ('col', qualifier, name, text) ('neg', e) ('pos', e) ('not', e)
  ('bin', op, l, r) ('isnull', e, negated) ('in', e, items, negated)
  ('between', e, lo, hi, negated) ('like', e, pattern, negated)
  ('func', NAME, written_name, args, star)

Statements: ('create', ...) ('drop', ...) ('insert', ...) ('update', ...)
('delete', ...) ('select', Select) ('begin',) ('commit',) ('rollback',).
"""

from collections import namedtuple

from .errors import SQLError
from .lexer import tokenize

ColumnDef = namedtuple("ColumnDef", "name type primary_key not_null unique default")
Select = namedtuple("Select", "distinct items sources where group having order limit offset")
# items: ('star', qualifier|None) or ('expr', node, alias|None, text)
# sources: list of (table, alias, join_kind|None, on|None); join_kind 'INNER'/'LEFT'
# order: list of (node, descending)

_COMPARE = ("=", "<>", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0
        self.last_end = 0

    # -- token helpers ----------------------------------------------------
    @property
    def tok(self):
        return self.toks[self.i]

    def peek(self, k=1):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.i]
        if t.kind != "EOF":
            self.i += 1
        self.last_end = t.end
        return t

    def error(self):
        tok = self.tok
        if tok.kind == "EOF":
            msg = "unexpected end of input"
        else:
            msg = f"unexpected token {self.text[tok.start:tok.end]!r}"
        return SQLError(msg, tok.line, tok.col)

    def at_kw(self, *kws):
        return self.tok.kind == "KW" and self.tok.val in kws

    def at_op(self, *ops):
        return self.tok.kind == "OP" and self.tok.val in ops

    def accept_kw(self, kw):
        if self.at_kw(kw):
            return self.next()
        return None

    def accept_op(self, op):
        if self.at_op(op):
            return self.next()
        return None

    def expect_kw(self, kw):
        if not self.at_kw(kw):
            raise self.error()
        return self.next()

    def expect_op(self, op):
        if not self.at_op(op):
            raise self.error()
        return self.next()

    def ident(self):
        if self.tok.kind != "ID":
            raise self.error()
        return self.next().val

    # -- scripts ----------------------------------------------------------
    def skip_semis(self):
        while self.accept_op(";"):
            pass

    def parse_single(self):
        self.skip_semis()
        if self.tok.kind == "EOF":
            raise self.error()
        stmt = self.statement()
        self.skip_semis()
        if self.tok.kind != "EOF":
            raise self.error()
        return stmt

    def parse_script(self):
        stmts = []
        self.skip_semis()
        while self.tok.kind != "EOF":
            stmts.append(self.statement())
            if self.tok.kind != "EOF" and not self.at_op(";"):
                raise self.error()
            self.skip_semis()
        return stmts

    # -- statements -------------------------------------------------------
    def statement(self):
        t = self.tok
        if t.kind == "KW":
            m = getattr(self, "st_" + t.val.lower(), None)
            if m is not None:
                self.next()
                return m()
        raise self.error()

    def st_begin(self):
        self.accept_kw("TRANSACTION")
        return ("begin",)

    def st_commit(self):
        self.accept_kw("TRANSACTION")
        return ("commit",)

    def st_rollback(self):
        self.accept_kw("TRANSACTION")
        return ("rollback",)

    def st_drop(self):
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return ("drop", self.ident(), if_exists)

    def st_create(self):
        self.expect_kw("TABLE")
        if_not_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            if_not_exists = True
        name = self.ident()
        self.expect_op("(")
        cols = [self.column_def()]
        while self.accept_op(","):
            cols.append(self.column_def())
        self.expect_op(")")
        return ("create", name, if_not_exists, cols)

    def column_def(self):
        name = self.ident()
        if not self.at_kw("INTEGER", "REAL", "TEXT"):
            raise self.error()
        typ = self.next().val
        pk = nn = uq = False
        default = None
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                pk = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                nn = True
            elif self.accept_kw("UNIQUE"):
                uq = True
            elif self.accept_kw("DEFAULT"):
                default = self.default_literal()
            else:
                break
        return ColumnDef(name, typ, pk, nn, uq, default)

    def default_literal(self):
        t = self.tok
        if t.kind == "STR":
            return self.next().val
        if t.kind == "KW" and t.val == "NULL":
            self.next()
            return None
        sign = 1
        if self.at_op("+", "-"):
            sign = -1 if self.next().val == "-" else 1
        if self.tok.kind not in ("INT", "REAL"):
            raise self.error()
        return sign * self.next().val

    def st_insert(self):
        self.expect_kw("INTO")
        table = self.ident()
        cols = None
        if self.accept_op("("):
            cols = [self.ident()]
            while self.accept_op(","):
                cols.append(self.ident())
            self.expect_op(")")
        self.expect_kw("VALUES")
        rows = [self.value_row()]
        while self.accept_op(","):
            rows.append(self.value_row())
        return ("insert", table, cols, rows)

    def value_row(self):
        self.expect_op("(")
        row = [self.expr()]
        while self.accept_op(","):
            row.append(self.expr())
        self.expect_op(")")
        return row

    def where_opt(self):
        return self.expr() if self.accept_kw("WHERE") else None

    def st_update(self):
        table = self.ident()
        self.expect_kw("SET")
        sets = []
        while True:
            col = self.ident()
            self.expect_op("=")
            sets.append((col, self.expr()))
            if not self.accept_op(","):
                break
        return ("update", table, sets, self.where_opt())

    def st_delete(self):
        self.expect_kw("FROM")
        table = self.ident()
        return ("delete", table, self.where_opt())

    # -- select -----------------------------------------------------------
    def alias_opt(self):
        if self.accept_kw("AS"):
            return self.ident()
        if self.tok.kind == "ID":
            return self.next().val
        return None

    def select_item(self):
        if self.accept_op("*"):
            return ("star", None)
        if (self.tok.kind == "ID" and self.peek().kind == "OP" and self.peek().val == "."
                and self.peek(2).kind == "OP" and self.peek(2).val == "*"):
            q = self.next().val
            self.next()
            self.next()
            return ("star", q)
        start = self.tok.start
        node = self.expr()
        text = self.text[start:self.last_end]
        return ("expr", node, self.alias_opt(), text)

    def st_select(self):
        distinct = bool(self.accept_kw("DISTINCT"))
        items = [self.select_item()]
        while self.accept_op(","):
            items.append(self.select_item())
        sources = []
        if self.accept_kw("FROM"):
            name = self.ident()
            sources.append((name, self.alias_opt(), None, None))
            while True:
                if self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    kind = "LEFT"
                elif self.accept_kw("INNER"):
                    kind = "INNER"
                else:
                    kind = "INNER" if self.at_kw("JOIN") else None
                if kind is None:
                    break
                self.expect_kw("JOIN")
                name = self.ident()
                alias = self.alias_opt()
                self.expect_kw("ON")
                sources.append((name, alias, kind, self.expr()))
        where = self.where_opt()
        group = []
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            group = [self.expr()]
            while self.accept_op(","):
                group.append(self.expr())
        having = self.expr() if self.accept_kw("HAVING") else None
        order = []
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                e = self.expr()
                desc = False
                if self.accept_kw("DESC"):
                    desc = True
                else:
                    self.accept_kw("ASC")
                order.append((e, desc))
                if not self.accept_op(","):
                    break
        limit = offset = None
        if self.accept_kw("LIMIT"):
            limit = self.uint()
            if self.accept_kw("OFFSET"):
                offset = self.uint()
        return ("select", Select(distinct, items, sources, where, group, having, order, limit, offset))

    def uint(self):
        if self.tok.kind != "INT":
            raise self.error()
        return self.next().val

    # -- expressions ------------------------------------------------------
    def expr(self):
        left = self.and_()
        while self.accept_kw("OR"):
            left = ("bin", "OR", left, self.and_())
        return left

    def and_(self):
        left = self.not_()
        while self.accept_kw("AND"):
            left = ("bin", "AND", left, self.not_())
        return left

    def not_(self):
        if self.accept_kw("NOT"):
            return ("not", self.not_())
        return self.comparison()

    def comparison(self):
        left = self.concat()
        while True:
            t = self.tok
            if t.kind == "OP" and t.val in _COMPARE:
                self.next()
                left = ("bin", t.val, left, self.concat())
            elif self.at_kw("IS"):
                self.next()
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.at_kw("IN", "BETWEEN", "LIKE") or (
                    self.at_kw("NOT") and self.peek().kind == "KW"
                    and self.peek().val in ("IN", "BETWEEN", "LIKE")):
                neg = bool(self.accept_kw("NOT"))
                kw = self.next().val
                if kw == "IN":
                    self.expect_op("(")
                    items = [self.expr()]
                    while self.accept_op(","):
                        items.append(self.expr())
                    self.expect_op(")")
                    left = ("in", left, items, neg)
                elif kw == "BETWEEN":
                    lo = self.concat()
                    self.expect_kw("AND")
                    left = ("between", left, lo, self.concat(), neg)
                else:
                    left = ("like", left, self.concat(), neg)
            else:
                return left

    def concat(self):
        left = self.additive()
        while self.accept_op("||"):
            left = ("bin", "||", left, self.additive())
        return left

    def additive(self):
        left = self.term()
        while self.at_op("+", "-"):
            op = self.next().val
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.at_op("*", "/", "%"):
            op = self.next().val
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.at_op("-", "+"):
            op = self.next().val
            return ("neg" if op == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        if t.kind in ("INT", "REAL", "STR"):
            self.next()
            return ("lit", t.val)
        if t.kind == "KW" and t.val == "NULL":
            self.next()
            return ("lit", None)
        if t.kind == "OP" and t.val == "(":
            self.next()
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "ID":
            self.next()
            if self.at_op("("):
                return self.func_call(t.val)
            if self.accept_op("."):
                name = self.ident()
                return ("col", t.val, name, f"{t.val}.{name}")
            return ("col", None, t.val, t.val)
        raise self.error()

    def func_call(self, written):
        self.expect_op("(")
        args, star = [], False
        if self.accept_op("*"):
            star = True
        elif not self.at_op(")"):
            args.append(self.expr())
            while self.accept_op(","):
                args.append(self.expr())
        self.expect_op(")")
        return ("func", written.upper(), written, args, star)


def parse_single(text):
    return Parser(text).parse_single()


def parse_script(text):
    return Parser(text).parse_script()
