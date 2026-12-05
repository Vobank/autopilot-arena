"""Recursive-descent parser producing tuple expression nodes and SimpleNamespace statements.

Expression nodes: ('lit', v) ('col', qual, name) ('neg', e) ('pos', e) ('bin', op, a, b)
('and', a, b) ('or', a, b) ('not', e) ('isnull', e, neg) ('in', e, items, neg)
('between', e, lo, hi, neg) ('like', e, pat, neg) ('func', name, args, star)
"""
from types import SimpleNamespace as NS

from .lexer import tokenize, lex_error

_CMP = ("=", "<>", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0
        self.prev = None

    # -- token helpers
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        self.prev = t
        return t

    def at_eof(self):
        return self.peek().kind == "eof"

    def fail(self, what=None):
        tok = self.peek()
        if tok.kind == "eof":
            msg = "unexpected end of input"
        else:
            msg = f"unexpected token {self.text[tok.start:tok.end]!r}"
        if what:
            msg += f", expected {what}"
        return lex_error(self.text, tok.start, msg)

    def is_kw(self, *names, k=0):
        t = self.peek(k)
        return t.kind == "kw" and t.val in names

    def is_op(self, *ops, k=0):
        t = self.peek(k)
        return t.kind == "op" and t.val in ops

    def accept_kw(self, *names):
        if self.is_kw(*names):
            return self.next()

    def accept_op(self, *ops):
        if self.is_op(*ops):
            return self.next()

    def expect_kw(self, name):
        if not self.is_kw(name):
            raise self.fail(name)
        return self.next()

    def expect_op(self, op):
        if not self.is_op(op):
            raise self.fail(repr(op))
        return self.next()

    def ident(self):
        if self.peek().kind != "id":
            raise self.fail("identifier")
        return self.next().val

    # -- script level
    def skip_semis(self):
        while self.accept_op(";"):
            pass

    def parse(self, single):
        stmts = []
        self.skip_semis()
        if single:
            if self.at_eof():
                raise self.fail()
            stmts.append(self.statement())
            self.skip_semis()
            if not self.at_eof():
                raise self.fail()
            return stmts
        while not self.at_eof():
            stmts.append(self.statement())
            if not self.at_eof() and not self.is_op(";"):
                raise self.fail("';'")
            self.skip_semis()
        return stmts

    def statement(self):
        t = self.peek()
        if t.kind == "kw":
            handler = {
                "SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
                "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn,
            }.get(t.val)
            if handler:
                return handler()
        raise self.fail("statement")

    # -- statements
    def txn(self):
        kind = self.next().val.lower()
        self.accept_kw("TRANSACTION")
        return NS(kind=kind)

    def create(self):
        self.expect_kw("CREATE")
        self.expect_kw("TABLE")
        ine = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            ine = True
        name = self.ident()
        self.expect_op("(")
        cols = []
        while True:
            cols.append(self.column_def())
            if not self.accept_op(","):
                break
        self.expect_op(")")
        return NS(kind="create", name=name, if_not_exists=ine, cols=cols)

    def column_def(self):
        name = self.ident()
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            raise self.fail("column type")
        col = NS(name=name, type=self.next().val, pk=False, not_null=False, unique=False,
                 default=None)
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
        t = self.peek()
        if t.kind == "str":
            return self.next().val
        if self.accept_kw("NULL"):
            return None
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.next().val == "-" else 1
        if self.peek().kind in ("int", "real"):
            return sign * self.next().val
        raise self.fail("literal")

    def drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        ie = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            ie = True
        return NS(kind="drop", name=self.ident(), if_exists=ie)

    def insert(self):
        self.expect_kw("INSERT")
        self.expect_kw("INTO")
        name = self.ident()
        cols = None
        if self.accept_op("("):
            cols = [self.ident()]
            while self.accept_op(","):
                cols.append(self.ident())
            self.expect_op(")")
        self.expect_kw("VALUES")
        rows = []
        while True:
            self.expect_op("(")
            row = [self.expr()]
            while self.accept_op(","):
                row.append(self.expr())
            self.expect_op(")")
            rows.append(row)
            if not self.accept_op(","):
                break
        return NS(kind="insert", name=name, cols=cols, rows=rows)

    def update(self):
        self.expect_kw("UPDATE")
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

    def delete(self):
        self.expect_kw("DELETE")
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="delete", name=name, where=where)

    def table_ref(self, join=None):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().val
        return NS(name=name, alias=alias, join=join, on=None)

    def select(self):
        self.expect_kw("SELECT")
        st = NS(kind="select", distinct=bool(self.accept_kw("DISTINCT")), items=[], froms=[],
                where=None, group=[], having=None, order=[], limit=None, offset=None)
        while True:
            st.items.append(self.select_item())
            if not self.accept_op(","):
                break
        if self.accept_kw("FROM"):
            st.froms.append(self.table_ref())
            while True:
                if self.accept_kw("INNER"):
                    kind = "inner"
                elif self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    kind = "left"
                elif self.is_kw("JOIN"):
                    kind = "inner"
                else:
                    break
                self.expect_kw("JOIN")
                ref = self.table_ref(kind)
                self.expect_kw("ON")
                ref.on = self.expr()
                st.froms.append(ref)
        if self.accept_kw("WHERE"):
            st.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            st.group = [self.expr()]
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
            st.limit = self.unsigned()
            if self.accept_kw("OFFSET"):
                st.offset = self.unsigned()
        return st

    def unsigned(self):
        if self.peek().kind != "int":
            raise self.fail("integer")
        return self.next().val

    def select_item(self):
        if self.accept_op("*"):
            return NS(star=True, qual=None)
        if self.peek().kind == "id" and self.is_op(".", k=1) and self.is_op("*", k=2):
            qual = self.next().val
            self.next()
            self.next()
            return NS(star=True, qual=qual)
        start = self.peek().start
        node = self.expr()
        text = self.text[start:self.prev.end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().val
        return NS(star=False, node=node, alias=alias, text=text)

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
        return self.comparison()

    def comparison(self):
        left = self.concat()
        while True:
            t = self.peek()
            if t.kind == "op" and t.val in _CMP:
                self.next()
                left = ("bin", t.val, left, self.concat())
            elif self.is_kw("IS"):
                self.next()
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.is_kw("IN", "BETWEEN", "LIKE") or (
                    self.is_kw("NOT") and self.is_kw("IN", "BETWEEN", "LIKE", k=1)):
                neg = bool(self.accept_kw("NOT"))
                word = self.next().val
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

    def _binary(self, ops, sub):
        left = sub()
        while self.is_op(*ops):
            op = self.next().val
            left = ("bin", op, left, sub())
        return left

    def concat(self):
        return self._binary(("||",), self.additive)

    def additive(self):
        return self._binary(("+", "-"), self.term)

    def term(self):
        return self._binary(("*", "/", "%"), self.unary)

    def unary(self):
        if self.is_op("-", "+"):
            op = self.next().val
            return ("neg" if op == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.peek()
        if t.kind in ("int", "real", "str"):
            self.next()
            return ("lit", t.val)
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "id":
            self.next()
            if self.accept_op("("):
                if self.accept_op("*"):
                    self.expect_op(")")
                    return ("func", t.val, [], True)
                args = []
                if not self.is_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("func", t.val, args, False)
            if self.accept_op("."):
                return ("col", t.val, self.ident())
            return ("col", None, t.val)
        raise self.fail("expression")


def parse(text, single=True):
    return Parser(text).parse(single)
