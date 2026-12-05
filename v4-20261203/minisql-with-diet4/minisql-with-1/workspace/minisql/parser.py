"""Recursive-descent parser producing plain-tuple expressions and SimpleNamespace statements.

Expression nodes: ('lit', v) ('col', qual, name) ('func', name, args, star) ('neg'|'pos', e)
('bin', op, a, b) ('cmp', op, a, b) ('and'|'or', a, b) ('not', e) ('isnull', e, neg)
('in', e, items, neg) ('between', e, a, b, neg) ('like', e, p, neg).
"""
from types import SimpleNamespace as NS

from .errors import SQLError
from .lexer import position

_CMP = frozenset(["=", "<>", "!=", "<", "<=", ">", ">="])
_TYPES = ("INTEGER", "REAL", "TEXT")


class Parser:
    def __init__(self, text, toks):
        self.text, self.toks, self.i = text, toks, 0

    # -- token helpers -------------------------------------------------
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def error(self, tok=None, what=None):
        tok = tok or self.peek()
        if tok.kind == "eof":
            msg = "unexpected end of input"
        else:
            msg = f"syntax error near {self.text[tok.start:tok.end]!r}"
        if what:
            msg += f" (expected {what})"
        return SQLError(msg, *position(self.text, tok.start))

    def kw(self, *names):
        t = self.peek()
        return t.kind == "kw" and t.val in names

    def op(self, s):
        t = self.peek()
        return t.kind == "op" and t.val == s

    def accept_kw(self, name):
        if self.kw(name):
            return self.next()

    def accept_op(self, s):
        if self.op(s):
            return self.next()

    def expect_kw(self, name):
        if not self.kw(name):
            raise self.error(what=name)
        return self.next()

    def expect_op(self, s):
        if not self.op(s):
            raise self.error(what=repr(s))
        return self.next()

    def ident(self):
        t = self.peek()
        if t.kind != "id":
            raise self.error(what="identifier")
        return self.next().val

    # -- scripts -------------------------------------------------------
    def skip_semis(self):
        while self.accept_op(";"):
            pass

    def parse_one(self):
        return self._guard(self._parse_one)

    def parse_all(self):
        return self._guard(self._parse_all)

    def _guard(self, f):
        try:
            return f()
        except RecursionError:
            raise self.error(what="less deeply nested input") from None

    def _parse_one(self):
        self.skip_semis()
        stmt = self.statement()
        self.accept_op(";")
        if self.peek().kind != "eof":
            raise self.error()
        return stmt

    def _parse_all(self):
        stmts = []
        while True:
            self.skip_semis()
            if self.peek().kind == "eof":
                return stmts
            stmts.append(self.statement())
            if not self.op(";") and self.peek().kind != "eof":
                raise self.error()

    # -- statements ----------------------------------------------------
    def statement(self):
        t = self.peek()
        if t.kind == "kw":
            m = getattr(self, "st_" + t.val.lower(), None)
            if m:
                self.next()
                return m()
        raise self.error()

    def _txn(self, kind):
        self.accept_kw("TRANSACTION")
        return NS(kind=kind)

    def st_begin(self):
        return self._txn("begin")

    def st_commit(self):
        return self._txn("commit")

    def st_rollback(self):
        return self._txn("rollback")

    def st_drop(self):
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return NS(kind="drop", name=self.ident(), if_exists=if_exists)

    def st_create(self):
        self.expect_kw("TABLE")
        not_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            not_exists = True
        name = self.ident()
        self.expect_op("(")
        cols = [self.column_def()]
        while self.accept_op(","):
            cols.append(self.column_def())
        self.expect_op(")")
        return NS(kind="create", name=name, cols=cols, if_not_exists=not_exists)

    def column_def(self):
        c = NS(name=self.ident(), type=None, pk=False, not_null=False, unique=False, default=None)
        if not self.kw(*_TYPES):
            raise self.error(what="column type")
        c.type = self.next().val
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                c.pk = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                c.not_null = True
            elif self.accept_kw("UNIQUE"):
                c.unique = True
            elif self.accept_kw("DEFAULT"):
                c.default = self.default_literal()
            else:
                return c

    def default_literal(self):
        t = self.peek()
        if t.kind == "str":
            return self.next().val
        if t.kind == "kw" and t.val == "NULL":
            self.next()
            return None
        sign = 1
        if t.kind == "op" and t.val in ("+", "-"):
            sign = -1 if t.val == "-" else 1
            self.next()
            t = self.peek()
        if t.kind not in ("int", "real"):
            raise self.error(what="literal")
        return sign * self.next().val

    def st_insert(self):
        self.expect_kw("INTO")
        name = self.ident()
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
        return NS(kind="insert", name=name, cols=cols, rows=rows)

    def value_row(self):
        self.expect_op("(")
        row = [self.expr()]
        while self.accept_op(","):
            row.append(self.expr())
        self.expect_op(")")
        return row

    def st_update(self):
        name = self.ident()
        self.expect_kw("SET")
        sets = []
        while True:
            col = self.ident()
            self.expect_op("=")
            sets.append((col, self.expr()))
            if not self.accept_op(","):
                break
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="update", name=name, sets=sets, where=where)

    def st_delete(self):
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="delete", name=name, where=where)

    def st_select(self):
        s = NS(kind="select", distinct=False, items=[], tables=[], where=None, group=[],
               having=None, order=[], limit=None, offset=None)
        s.distinct = bool(self.accept_kw("DISTINCT"))
        s.items.append(self.select_item())
        while self.accept_op(","):
            s.items.append(self.select_item())
        if self.accept_kw("FROM"):
            s.tables.append(self.table_ref(None))
            while True:
                if self.accept_kw("INNER"):
                    jt = "inner"
                    self.expect_kw("JOIN")
                elif self.accept_kw("LEFT"):
                    jt = "left"
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                elif self.accept_kw("JOIN"):
                    jt = "inner"
                else:
                    break
                s.tables.append(self.table_ref(jt))
        if self.accept_kw("WHERE"):
            s.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            s.group = self.expr_list()
        if self.accept_kw("HAVING"):
            s.having = self.expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                e = self.expr()
                desc = False
                if self.accept_kw("DESC"):
                    desc = True
                else:
                    self.accept_kw("ASC")
                s.order.append((e, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            s.limit = self.unsigned()
            if self.accept_kw("OFFSET"):
                s.offset = self.unsigned()
        return s

    def unsigned(self):
        if self.peek().kind != "int":
            raise self.error(what="integer")
        return self.next().val

    def alias(self):
        if self.accept_kw("AS"):
            return self.ident()
        if self.peek().kind == "id":
            return self.next().val
        return None

    def table_ref(self, jtype):
        name = self.ident()
        alias = self.alias()
        on = None
        if jtype:
            self.expect_kw("ON")
            on = self.expr()
        return NS(name=name, alias=alias, join=jtype, on=on)

    def select_item(self):
        if self.accept_op("*"):
            return NS(star=True, qual=None)
        if self.peek().kind == "id" and self.peek(1).kind == "op" and self.peek(1).val == "." \
                and self.peek(2).kind == "op" and self.peek(2).val == "*":
            q = self.next().val
            self.next()
            self.next()
            return NS(star=True, qual=q)
        first = self.peek()
        e = self.expr()
        text = self.text[first.start:self.toks[self.i - 1].end]
        return NS(star=False, expr=e, alias=self.alias(), text=text)

    def expr_list(self):
        out = [self.expr()]
        while self.accept_op(","):
            out.append(self.expr())
        return out

    # -- expressions ---------------------------------------------------
    def expr(self):
        left = self.and_expr()
        while self.accept_kw("OR"):
            left = ("or", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.accept_kw("AND"):
            left = ("and", left, self.not_expr())
        return left

    def not_expr(self):
        if self.accept_kw("NOT"):
            return ("not", self.not_expr())
        return self.cmp_expr()

    def cmp_expr(self):
        left = self.concat()
        while True:
            t = self.peek()
            if t.kind == "op" and t.val in _CMP:
                self.next()
                left = ("cmp", "<>" if t.val == "!=" else t.val, left, self.concat())
            elif self.kw("IS"):
                self.next()
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.kw("NOT", "IN", "BETWEEN", "LIKE"):
                neg = bool(self.accept_kw("NOT"))
                if not self.kw("IN", "BETWEEN", "LIKE"):
                    raise self.error(what="IN, BETWEEN or LIKE")
                k = self.next().val
                if k == "IN":
                    self.expect_op("(")
                    items = self.expr_list()
                    self.expect_op(")")
                    left = ("in", left, items, neg)
                elif k == "BETWEEN":
                    a = self.concat()
                    self.expect_kw("AND")
                    left = ("between", left, a, self.concat(), neg)
                else:
                    left = ("like", left, self.concat(), neg)
            else:
                return left

    def _binary(self, sub, ops):
        left = sub()
        while self.peek().kind == "op" and self.peek().val in ops:
            op = self.next().val
            left = ("bin", op, left, sub())
        return left

    def concat(self):
        return self._binary(self.additive, ("||",))

    def additive(self):
        return self._binary(self.term, ("+", "-"))

    def term(self):
        return self._binary(self.unary, ("*", "/", "%"))

    def unary(self):
        t = self.peek()
        if t.kind == "op" and t.val in ("-", "+"):
            self.next()
            return ("neg" if t.val == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.peek()
        if t.kind in ("int", "real", "str"):
            self.next()
            return ("lit", t.val)
        if t.kind == "kw" and t.val == "NULL":
            self.next()
            return ("lit", None)
        if t.kind == "op" and t.val == "(":
            self.next()
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "id":
            self.next()
            if self.accept_op("("):
                args, star = [], False
                if self.accept_op("*"):
                    star = True
                elif not self.op(")"):
                    args = self.expr_list()
                self.expect_op(")")
                return ("func", t.val, args, star)
            if self.accept_op("."):
                return ("col", t.val, self.ident())
            return ("col", None, t.val)
        raise self.error()
