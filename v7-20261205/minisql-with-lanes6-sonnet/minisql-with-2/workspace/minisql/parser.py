"""Recursive-descent parser producing statement namespaces and expression tuples.

Expression nodes (tuples): ('lit', v) ('col', qualifier, name, written) ('neg', op, e)
('arith', op, a, b) ('cat', a, b) ('cmp', op, a, b) ('and', a, b) ('or', a, b)
('not', e) ('isnull', e, negated) ('in', e, items, negated) ('between', e, lo, hi, neg)
('like', e, pattern, neg) ('func', NAME, written, args, star).
"""
from types import SimpleNamespace as NS

from .errors import SQLError
from .lexer import error_at, tokenize

_CMP = {"=", "<>", "<", "<=", ">", ">="}
_TYPES = {"INTEGER", "REAL", "TEXT"}


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0

    # -- helpers ---------------------------------------------------------
    @property
    def tok(self):
        return self.toks[self.i]

    def peek(self, k=1):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def advance(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def fail(self, tok=None, expected=None):
        tok = tok or self.tok
        what = "end of input" if tok.kind == "eof" else repr(self.text[tok.pos:tok.end])
        msg = f"unexpected {what}" + (f", expected {expected}" if expected else "")
        return error_at(self.text, tok.pos, msg)

    def is_kw(self, *names):
        return self.tok.kind == "kw" and self.tok.value in names

    def is_op(self, *ops):
        return self.tok.kind == "op" and self.tok.value in ops

    def accept_kw(self, name):
        if self.is_kw(name):
            return self.advance()

    def accept_op(self, op):
        if self.is_op(op):
            return self.advance()

    def expect_kw(self, name):
        if not self.is_kw(name):
            raise self.fail(expected=name)
        return self.advance()

    def expect_op(self, op):
        if not self.is_op(op):
            raise self.fail(expected=repr(op))
        return self.advance()

    def ident(self):
        if self.tok.kind != "id":
            raise self.fail(expected="identifier")
        return self.advance().value

    # -- scripts ---------------------------------------------------------
    def skip_semis(self):
        while self.accept_op(";"):
            pass

    def parse_one(self):
        self.skip_semis()
        if self.tok.kind == "eof":
            raise self.fail(expected="statement")
        st = self.statement()
        self.accept_op(";")
        if self.tok.kind != "eof":
            raise self.fail()
        return st

    def parse_script(self):
        out = []
        while True:
            self.skip_semis()
            if self.tok.kind == "eof":
                return out
            out.append(self.statement())
            if self.tok.kind != "eof" and not self.is_op(";"):
                raise self.fail()

    # -- statements ------------------------------------------------------
    def statement(self):
        t = self.tok
        if t.kind == "kw":
            m = getattr(self, "st_" + t.value.lower(), None)
            if m:
                self.advance()
                return m()
        raise self.fail(expected="statement")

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
        cols = [self.coldef()]
        while self.accept_op(","):
            cols.append(self.coldef())
        self.expect_op(")")
        return NS(kind="create", name=name, if_not_exists=not_exists, columns=cols)

    def coldef(self):
        name = self.ident()
        if not (self.tok.kind == "kw" and self.tok.value in _TYPES):
            raise self.fail(expected="column type")
        c = NS(name=name, type=self.advance().value, primary_key=False, not_null=False,
               unique=False, default=None, has_default=False)
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                c.primary_key = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                c.not_null = True
            elif self.accept_kw("UNIQUE"):
                c.unique = True
            elif self.accept_kw("DEFAULT"):
                c.default, c.has_default = self.default_literal(), True
            else:
                return c

    def default_literal(self):
        t = self.tok
        if t.kind == "str" or t.kind == "kw" and t.value == "NULL":
            self.advance()
            return t.value if t.kind == "str" else None
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.advance().value == "-" else 1
        if self.tok.kind not in ("int", "real"):
            raise self.fail(expected="literal")
        return sign * self.advance().value

    def st_insert(self):
        self.expect_kw("INTO")
        name = self.ident()
        cols = None
        if self.accept_op("("):
            cols = [(self.ident(), self.toks[self.i - 1].pos)]
            while self.accept_op(","):
                cols.append((self.ident(), self.toks[self.i - 1].pos))
            self.expect_op(")")
        self.expect_kw("VALUES")
        rows = [self.value_row()]
        while self.accept_op(","):
            rows.append(self.value_row())
        return NS(kind="insert", name=name, columns=[c[0] for c in cols] if cols else None, rows=rows)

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
            c = self.ident()
            self.expect_op("=")
            sets.append((c, self.expr()))
            if not self.accept_op(","):
                break
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="update", name=name, sets=sets, where=where)

    def st_delete(self):
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="delete", name=name, where=where)

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.advance().value
        return NS(name=name, alias=alias)

    def st_select(self):
        st = NS(kind="select", distinct=bool(self.accept_kw("DISTINCT")), items=[], source=None,
                joins=[], where=None, group=[], having=None, order=[], limit=None, offset=None)
        while True:
            st.items.append(self.select_item())
            if not self.accept_op(","):
                break
        if self.accept_kw("FROM"):
            st.source = self.table_ref()
            while True:
                left = False
                if self.accept_kw("INNER"):
                    self.expect_kw("JOIN")
                elif self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    left = True
                elif not self.accept_kw("JOIN"):
                    break
                ref = self.table_ref()
                self.expect_kw("ON")
                st.joins.append(NS(ref=ref, left=left, on=self.expr()))
        if self.accept_kw("WHERE"):
            st.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            st.group.append(self.expr())
            while self.accept_op(","):
                st.group.append(self.expr())
        if self.accept_kw("HAVING"):
            st.having = self.expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                e = self.expr()
                desc = False
                if self.accept_kw("DESC"):
                    desc = True
                else:
                    self.accept_kw("ASC")
                st.order.append((e, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            st.limit = self.uint()
            if self.accept_kw("OFFSET"):
                st.offset = self.uint()
        return st

    def uint(self):
        if self.tok.kind != "int":
            raise self.fail(expected="integer")
        return self.advance().value

    def select_item(self):
        if self.accept_op("*"):
            return NS(star=True, qual=None)
        if self.tok.kind == "id" and self.peek().kind == "op" and self.peek().value == "." \
                and self.peek(2).kind == "op" and self.peek(2).value == "*":
            q = self.advance().value
            self.advance()
            self.advance()
            return NS(star=True, qual=q)
        start = self.tok.pos
        e = self.expr()
        text = self.text[start:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.advance().value
        return NS(star=False, expr=e, alias=alias, text=text)

    # -- expressions -----------------------------------------------------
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
        return self.comparison()

    def comparison(self):
        left = self.concat()
        while True:
            t = self.tok
            if t.kind == "op" and t.value in _CMP:
                self.advance()
                left = ("cmp", t.value, left, self.concat())
            elif self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif t.kind == "kw" and t.value in ("NOT", "IN", "BETWEEN", "LIKE"):
                neg = bool(self.accept_kw("NOT"))
                if self.accept_kw("IN"):
                    self.expect_op("(")
                    items = [self.expr()]
                    while self.accept_op(","):
                        items.append(self.expr())
                    self.expect_op(")")
                    left = ("in", left, items, neg)
                elif self.accept_kw("BETWEEN"):
                    lo = self.concat()
                    self.expect_kw("AND")
                    left = ("between", left, lo, self.concat(), neg)
                elif self.accept_kw("LIKE"):
                    left = ("like", left, self.concat(), neg)
                else:
                    raise self.fail(expected="IN, BETWEEN or LIKE")
            else:
                return left

    def concat(self):
        left = self.additive()
        while self.accept_op("||"):
            left = ("cat", left, self.additive())
        return left

    def additive(self):
        left = self.term()
        while self.is_op("+", "-"):
            op = self.advance().value
            left = ("arith", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.advance().value
            left = ("arith", op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-", "+"):
            op = self.advance().value
            return ("neg", op, self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        if t.kind in ("int", "real", "str"):
            self.advance()
            return ("lit", t.value)
        if t.kind == "kw" and t.value == "NULL":
            self.advance()
            return ("lit", None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "id":
            self.advance()
            if self.is_op("("):
                return self.call(t)
            if self.accept_op("."):
                name = self.ident()
                return ("col", t.value, name, f"{t.value}.{name}")
            return ("col", None, t.value, t.value)
        raise self.fail(expected="expression")

    def call(self, t):
        self.expect_op("(")
        args, star = [], False
        if self.accept_op("*"):
            star = True
        elif not self.is_op(")"):
            args.append(self.expr())
            while self.accept_op(","):
                args.append(self.expr())
        self.expect_op(")")
        return ("func", t.value.upper(), t.value, args, star)


def _guarded(method, text):
    p = Parser(text)
    try:
        return getattr(p, method)()
    except RecursionError:
        raise error_at(text, p.tok.pos, "statement nested too deeply") from None


def parse_one(text):
    return _guarded("parse_one", text)


def parse_script(text):
    return _guarded("parse_script", text)
