"""Recursive-descent parser producing statement namespaces and expression tuples.

Expression nodes (tuples): ('lit', v) ('col', qualifier, name) ('neg', e) ('pos', e)
('not', e) ('bin', op, a, b) ('isnull', e, negated) ('in', e, items, negated)
('between', e, lo, hi, negated) ('like', e, pattern, negated)
('func', name, args, star).
"""
from types import SimpleNamespace as NS

from .errors import SQLError
from .lexer import tokenize

_COMPARE = {"=", "<>", "<", "<=", ">", ">="}
_TYPES = ("INTEGER", "REAL", "TEXT")


class Parser:
    def __init__(self, text, tokens):
        self.text = text
        self.toks = tokens
        self.i = 0

    # -- token helpers -------------------------------------------------
    @property
    def tok(self):
        return self.toks[self.i]

    def peek(self, k=1):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def advance(self):
        t = self.toks[self.i]
        if t.kind != "EOF":
            self.i += 1
        return t

    def fail(self, tok=None, msg=None):
        tok = tok or self.tok
        what = "end of input" if tok.kind == "EOF" else repr(self.text[tok.start:tok.end])
        raise SQLError(msg or f"unexpected {what}", tok.line, tok.col)

    def is_kw(self, *names):
        t = self.tok
        return t.kind == "KW" and t.val in names

    def accept_kw(self, name):
        if self.is_kw(name):
            self.advance()
            return True
        return False

    def expect_kw(self, name):
        if not self.accept_kw(name):
            self.fail(msg=f"expected {name}")

    def is_op(self, op):
        t = self.tok
        return t.kind == "OP" and t.val == op

    def accept_op(self, op):
        if self.is_op(op):
            self.advance()
            return True
        return False

    def expect_op(self, op):
        if not self.accept_op(op):
            self.fail(msg=f"expected {op!r}")

    def ident(self):
        if self.tok.kind != "ID":
            self.fail(msg="expected identifier")
        return self.advance().val

    # -- statements ----------------------------------------------------
    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    def statement(self):
        t = self.tok
        handler = {
            "SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
            "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
            "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn,
        }.get(t.val if t.kind == "KW" else None)
        if handler is None:
            self.fail()
        stmt = handler()
        if self.tok.kind != "EOF" and not self.is_op(";"):
            self.fail()
        return stmt

    def txn(self):
        kind = self.advance().val.lower()
        self.accept_kw("TRANSACTION")
        return NS(kind=kind)

    def create(self):
        self.advance()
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
        return NS(kind="create", name=name, columns=cols, if_not_exists=if_not_exists)

    def column_def(self):
        col = NS(name=self.ident(), type=None, pk=False, not_null=False, unique=False,
                 default=None)
        if not self.is_kw(*_TYPES):
            self.fail(msg="expected column type")
        col.type = self.advance().val
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                col.pk = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                col.not_null = True
            elif self.accept_kw("UNIQUE"):
                col.unique = True
            elif self.accept_kw("DEFAULT"):
                col.default = self.default_literal()
            else:
                return col

    def default_literal(self):
        t = self.tok
        if t.kind == "STR":
            return self.advance().val
        if t.kind == "KW" and t.val == "NULL":
            self.advance()
            return None
        sign = 1
        if self.is_op("-") or self.is_op("+"):
            sign = -1 if self.advance().val == "-" else 1
        if self.tok.kind not in ("INT", "REAL"):
            self.fail(msg="expected literal")
        return sign * self.advance().val

    def drop(self):
        self.advance()
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return NS(kind="drop", name=self.ident(), if_exists=if_exists)

    def insert(self):
        self.advance()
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
        return NS(kind="insert", table=table, columns=cols, rows=rows)

    def value_row(self):
        self.expect_op("(")
        vals = [self.expr()]
        while self.accept_op(","):
            vals.append(self.expr())
        self.expect_op(")")
        return vals

    def update(self):
        self.advance()
        table = self.ident()
        self.expect_kw("SET")
        sets = []
        while True:
            col = self.ident()
            self.expect_op("=")
            sets.append((col, self.expr()))
            if not self.accept_op(","):
                break
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="update", table=table, sets=sets, where=where)

    def delete(self):
        self.advance()
        self.expect_kw("FROM")
        table = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="delete", table=table, where=where)

    # -- SELECT --------------------------------------------------------
    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "ID":
            alias = self.advance().val
        return NS(name=name, alias=alias, left=False, on=None)

    def select_item(self):
        if self.accept_op("*"):
            return NS(kind="star", qualifier=None)
        if self.tok.kind == "ID" and self.peek().kind == "OP" and self.peek().val == "." \
                and self.peek(2).kind == "OP" and self.peek(2).val == "*":
            q = self.advance().val
            self.advance()
            self.advance()
            return NS(kind="star", qualifier=q)
        first = self.i
        expr = self.expr()
        text = self.text[self.toks[first].start:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "ID":
            alias = self.advance().val
        return NS(kind="expr", expr=expr, text=text, alias=alias)

    def select(self):
        self.advance()
        sel = NS(kind="select", distinct=self.accept_kw("DISTINCT"), items=[], tables=[],
                 where=None, group=[], having=None, order=[], limit=None, offset=None)
        sel.items.append(self.select_item())
        while self.accept_op(","):
            sel.items.append(self.select_item())
        if self.accept_kw("FROM"):
            sel.tables.append(self.table_ref())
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
                ref.left = left
                self.expect_kw("ON")
                ref.on = self.expr()
                sel.tables.append(ref)
        if self.accept_kw("WHERE"):
            sel.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            sel.group = [self.expr()]
            while self.accept_op(","):
                sel.group.append(self.expr())
        if self.accept_kw("HAVING"):
            sel.having = self.expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                e = self.expr()
                desc = False
                if self.accept_kw("DESC"):
                    desc = True
                else:
                    self.accept_kw("ASC")
                sel.order.append((e, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            sel.limit = self.unsigned_int()
            if self.accept_kw("OFFSET"):
                sel.offset = self.unsigned_int()
        return sel

    def unsigned_int(self):
        if self.tok.kind != "INT":
            self.fail(msg="expected integer")
        return self.advance().val

    # -- expressions ---------------------------------------------------
    def expr(self):
        left = self.and_()
        while self.accept_kw("OR"):
            left = ("bin", "or", left, self.and_())
        return left

    def and_(self):
        left = self.not_()
        while self.accept_kw("AND"):
            left = ("bin", "and", left, self.not_())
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
                self.advance()
                left = ("bin", t.val, left, self.concat())
            elif self.is_kw("IS"):
                self.advance()
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.is_kw("IN", "BETWEEN", "LIKE") or (
                    self.is_kw("NOT") and self.peek().kind == "KW"
                    and self.peek().val in ("IN", "BETWEEN", "LIKE")):
                neg = self.accept_kw("NOT")
                word = self.advance().val
                if word == "IN":
                    self.expect_op("(")
                    items = [self.expr()]
                    while self.accept_op(","):
                        items.append(self.expr())
                    self.expect_op(")")
                    left = ("in", left, items, neg)
                elif word == "BETWEEN":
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
        while self.is_op("+") or self.is_op("-"):
            op = self.advance().val
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*") or self.is_op("/") or self.is_op("%"):
            op = self.advance().val
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-"):
            self.advance()
            return ("neg", self.unary())
        if self.is_op("+"):
            self.advance()
            return ("pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        if t.kind in ("INT", "REAL", "STR"):
            self.advance()
            return ("lit", t.val)
        if t.kind == "KW" and t.val == "NULL":
            self.advance()
            return ("lit", None)
        if t.kind == "OP" and t.val == "(":
            self.advance()
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "ID":
            self.advance()
            if self.accept_op("("):
                if self.accept_op("*"):
                    self.expect_op(")")
                    return ("func", t.val, [], True)
                args = []
                if not self.accept_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                    self.expect_op(")")
                return ("func", t.val, args, False)
            if self.accept_op("."):
                return ("col", t.val, self.ident())
            return ("col", None, t.val)
        self.fail()


def parse_script(text):
    """Parse every statement of ``text``; stray semicolons are ignored."""
    p = Parser(text, tokenize(text))
    stmts = []
    p.skip_semicolons()
    while p.tok.kind != "EOF":
        stmts.append(p.statement())
        p.skip_semicolons()
    return stmts


def parse_one(text):
    """Parse exactly one statement (optionally followed by ';')."""
    p = Parser(text, tokenize(text))
    p.skip_semicolons()
    if p.tok.kind == "EOF":
        p.fail(msg="expected a statement")
    stmt = p.statement()
    p.skip_semicolons()
    if p.tok.kind != "EOF":
        p.fail()
    return stmt
