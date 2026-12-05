"""Recursive-descent parser producing tuple-based ASTs.

Expressions: ('lit', v) ('col', qual, name) ('un', op, e) ('bin', op, l, r) ('cmp', op, l, r)
('and', l, r) ('or', l, r) ('not', e) ('isnull', e, neg) ('in', e, items, neg)
('between', e, a, b, neg) ('like', e, p, neg) ('func', name, args, star)
"""
from types import SimpleNamespace

from .lexer import tokenize, error_at

CMP_OPS = ("=", "<>", "!=", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0

    # -- token helpers
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def error(self, tok=None):
        tok = tok or self.peek()
        what = "end of input" if tok.kind == "eof" else repr(self.text[tok.pos:tok.end])
        return error_at(self.text, tok.pos, f"unexpected {what}")

    def is_kw(self, *names, k=0):
        t = self.peek(k)
        return t.kind == "kw" and t.value in names

    def is_op(self, *ops, k=0):
        t = self.peek(k)
        return t.kind == "op" and t.value in ops

    def accept_kw(self, name):
        if self.is_kw(name):
            self.next()
            return True
        return False

    def accept_op(self, op):
        if self.is_op(op):
            self.next()
            return True
        return False

    def expect_kw(self, *names):
        if not self.is_kw(*names):
            raise self.error()
        return self.next().value

    def expect_op(self, op):
        if not self.is_op(op):
            raise self.error()
        self.next()

    def ident(self):
        if self.peek().kind != "id":
            raise self.error()
        return self.next().value

    # -- statements
    def statement(self):
        t = self.peek()
        if t.kind != "kw":
            raise self.error()
        method = {"SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                  "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
                  "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn}.get(t.value)
        if method is None:
            raise self.error()
        return method()

    def txn(self):
        kind = self.next().value.lower()
        self.accept_kw("TRANSACTION")
        return (kind,)

    def if_exists(self):
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            return True
        return False

    def drop(self):
        self.next()
        self.expect_kw("TABLE")
        flag = self.if_exists()
        return ("drop", self.ident(), flag)

    def create(self):
        self.next()
        self.expect_kw("TABLE")
        flag = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            flag = True
        name = self.ident()
        self.expect_op("(")
        cols = [self.column_def()]
        while self.accept_op(","):
            cols.append(self.column_def())
        self.expect_op(")")
        return ("create", name, cols, flag)

    def column_def(self):
        c = SimpleNamespace(name=self.ident(), type=None, pk=False, nn=False, unique=False,
                            default=None)
        c.type = self.expect_kw("INTEGER", "REAL", "TEXT")
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                c.pk = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                c.nn = True
            elif self.accept_kw("UNIQUE"):
                c.unique = True
            elif self.accept_kw("DEFAULT"):
                c.default = self.default_literal()
            else:
                return c

    def default_literal(self):
        t = self.peek()
        if t.kind == "str":
            return self.next().value
        if t.kind == "kw" and t.value == "NULL":
            self.next()
            return None
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.next().value == "-" else 1
        if self.peek().kind not in ("int", "real"):
            raise self.error()
        return sign * self.next().value

    def insert(self):
        self.next()
        self.expect_kw("INTO")
        name = self.ident()
        cols = None
        if self.accept_op("("):
            cols = [self.ident()]
            while self.accept_op(","):
                cols.append(self.ident())
            self.expect_op(")")
        self.expect_kw("VALUES")
        rows = [self.expr_list_parens()]
        while self.accept_op(","):
            rows.append(self.expr_list_parens())
        return ("insert", name, cols, rows)

    def expr_list_parens(self):
        self.expect_op("(")
        items = [self.expr()]
        while self.accept_op(","):
            items.append(self.expr())
        self.expect_op(")")
        return items

    def update(self):
        self.next()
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
        return ("update", name, sets, where)

    def delete(self):
        self.next()
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return ("delete", name, where)

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return name, alias

    def select_item(self):
        if self.accept_op("*"):
            return ("star", None)
        if self.peek().kind == "id" and self.is_op(".", k=1) and self.is_op("*", k=2):
            q = self.next().value
            self.next()
            self.next()
            return ("star", q)
        a = self.i
        e = self.expr()
        text = self.text[self.toks[a].pos:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return ("expr", e, alias, text)

    def int_literal(self):
        if self.peek().kind != "int":
            raise self.error()
        return self.next().value

    def select(self):
        self.next()
        s = SimpleNamespace(distinct=self.accept_kw("DISTINCT"), items=[], source=None, joins=[],
                            where=None, group=[], having=None, order=[], limit=None, offset=None)
        s.items.append(self.select_item())
        while self.accept_op(","):
            s.items.append(self.select_item())
        if self.accept_kw("FROM"):
            s.source = self.table_ref()
            while True:
                if self.is_kw("JOIN", "INNER"):
                    if self.accept_kw("INNER"):
                        self.expect_kw("JOIN")
                    else:
                        self.next()
                    kind = "inner"
                elif self.is_kw("LEFT"):
                    self.next()
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    kind = "left"
                else:
                    break
                name, alias = self.table_ref()
                self.expect_kw("ON")
                s.joins.append((kind, name, alias, self.expr()))
        if self.accept_kw("WHERE"):
            s.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            s.group.append(self.expr())
            while self.accept_op(","):
                s.group.append(self.expr())
        if self.accept_kw("HAVING"):
            s.having = self.expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                e = self.expr()
                desc = False
                if self.is_kw("ASC", "DESC"):
                    desc = self.next().value == "DESC"
                s.order.append((e, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            s.limit = self.int_literal()
            if self.accept_kw("OFFSET"):
                s.offset = self.int_literal()
        return ("select", s)

    # -- expressions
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
            if self.is_op(*CMP_OPS):
                op = self.next().value
                left = ("cmp", op, left, self.concat())
                continue
            if self.accept_kw("IS"):
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
                continue
            neg = False
            if self.is_kw("NOT") and self.is_kw("IN", "BETWEEN", "LIKE", k=1):
                self.next()
                neg = True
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
                return left

    def concat(self):
        left = self.additive()
        while self.is_op("||"):
            self.next()
            left = ("bin", "||", left, self.additive())
        return left

    def additive(self):
        left = self.term()
        while self.is_op("+", "-"):
            op = self.next().value
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.next().value
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-", "+"):
            op = self.next().value
            return ("un", op, self.unary())
        return self.primary()

    def primary(self):
        t = self.peek()
        if t.kind in ("int", "real", "str"):
            self.next()
            return ("lit", t.value)
        if t.kind == "kw" and t.value == "NULL":
            self.next()
            return ("lit", None)
        if t.kind == "op" and t.value == "(":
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
                elif not self.is_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("func", t.value, args, star)
            if self.is_op(".") and self.peek(1).kind == "id":
                self.next()
                return ("col", t.value, self.next().value)
            return ("col", None, t.value)
        raise self.error()


def _skip_semis(p):
    while p.accept_op(";"):
        pass


def parse_script(text):
    """All statements of a script."""
    p = Parser(text)
    stmts = []
    while True:
        _skip_semis(p)
        if p.peek().kind == "eof":
            return stmts
        stmts.append(p.statement())
        if p.peek().kind != "eof" and not p.is_op(";"):
            raise p.error()


def parse_one(text):
    """Exactly one statement, optionally followed by a semicolon."""
    p = Parser(text)
    _skip_semis(p)
    if p.peek().kind == "eof":
        raise p.error()
    stmt = p.statement()
    _skip_semis(p)
    if p.peek().kind != "eof":
        raise p.error()
    return stmt
