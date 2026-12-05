"""Recursive-descent parser producing statement namespaces and expression tuples.

Expression nodes: ('lit', v) ('col', qual, name) ('func', name, args, star)
('paren', e) ('neg', e) ('pos', e) ('not', e) ('and', a, b) ('or', a, b)
('bin', op, a, b) ('isnull', e, negated) ('in', e, items, negated)
('between', e, lo, hi, negated) ('like', e, pattern, negated).
"""
from types import SimpleNamespace as NS

from .errors import SQLError
from .lexer import position, tokenize

_CMP = ("=", "<>", "!=", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.pos = 0

    # -- token helpers
    def peek(self, k=0):
        return self.toks[min(self.pos + k, len(self.toks) - 1)]

    def next(self):
        t = self.peek()
        if t.kind != "eof":
            self.pos += 1
        return t

    def error(self, msg=None):
        t = self.peek()
        if msg is None:
            msg = "unexpected end of input" if t.kind == "eof" else f"unexpected token {self.text[t.start:t.end]!r}"
        raise SQLError(msg, *position(self.text, t.start))

    def at_kw(self, *names, k=0):
        t = self.peek(k)
        return t.kind == "kw" and t.value in names

    def at_op(self, *ops, k=0):
        t = self.peek(k)
        return t.kind == "op" and t.value in ops

    def accept_kw(self, name):
        if self.at_kw(name):
            self.pos += 1
            return True
        return False

    def accept_op(self, op):
        if self.at_op(op):
            self.pos += 1
            return True
        return False

    def expect_kw(self, name):
        if not self.accept_kw(name):
            self.error(f"expected {name}")

    def expect_op(self, op):
        if not self.accept_op(op):
            self.error(f"expected {op!r}")

    def ident(self):
        if self.peek().kind != "id":
            self.error("expected identifier")
        return self.next().value

    # -- scripts
    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    def parse_one(self):
        """execute(): exactly one statement."""
        self.skip_semicolons()
        if self.peek().kind == "eof":
            self.error("no statement")
        st = self.statement()
        self.skip_semicolons()
        if self.peek().kind != "eof":
            self.error()
        return st

    def parse_all(self):
        out = []
        while True:
            self.skip_semicolons()
            if self.peek().kind == "eof":
                return out
            out.append(self.statement())
            if not self.at_op(";") and self.peek().kind != "eof":
                self.error()

    # -- statements
    def statement(self):
        t = self.peek()
        if t.kind == "kw":
            m = {"SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                 "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop}.get(t.value)
            if m:
                return m()
            if t.value in ("BEGIN", "COMMIT", "ROLLBACK"):
                self.next()
                self.accept_kw("TRANSACTION")
                return NS(kind=t.value.lower())
        self.error()

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return NS(name=name, alias=alias)

    def select(self):
        self.expect_kw("SELECT")
        st = NS(kind="select", distinct=self.accept_kw("DISTINCT"), items=[], from_=None, joins=[],
                where=None, group=[], having=None, order=[], limit=None, offset=None)
        while True:
            st.items.append(self.select_item())
            if not self.accept_op(","):
                break
        if self.accept_kw("FROM"):
            st.from_ = self.table_ref()
            while True:
                left = False
                if self.accept_kw("INNER"):
                    self.expect_kw("JOIN")
                elif self.accept_kw("JOIN"):
                    pass
                elif self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    left = True
                else:
                    break
                ref = self.table_ref()
                self.expect_kw("ON")
                st.joins.append(NS(table=ref, left=left, on=self.expr()))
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
                st.order.append(NS(expr=e, desc=desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            st.limit = self.int_literal()
            if self.accept_kw("OFFSET"):
                st.offset = self.int_literal()
        return st

    def int_literal(self):
        if self.peek().kind != "int":
            self.error("expected integer")
        return self.next().value

    def select_item(self):
        if self.at_op("*"):
            self.next()
            return NS(star=True, qual=None)
        if self.peek().kind == "id" and self.at_op(".", k=1) and self.at_op("*", k=2):
            q = self.next().value
            self.pos += 2
            return NS(star=True, qual=q)
        first = self.pos
        e = self.expr()
        text = self.text[self.toks[first].start:self.toks[self.pos - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return NS(star=False, expr=e, alias=alias, text=text)

    def insert(self):
        self.expect_kw("INSERT")
        self.expect_kw("INTO")
        st = NS(kind="insert", table=self.ident(), columns=None, rows=[])
        if self.accept_op("("):
            st.columns = [self.ident()]
            while self.accept_op(","):
                st.columns.append(self.ident())
            self.expect_op(")")
        self.expect_kw("VALUES")
        while True:
            self.expect_op("(")
            row = [self.expr()]
            while self.accept_op(","):
                row.append(self.expr())
            self.expect_op(")")
            st.rows.append(row)
            if not self.accept_op(","):
                break
        return st

    def update(self):
        self.expect_kw("UPDATE")
        st = NS(kind="update", table=self.ident(), sets=[], where=None)
        self.expect_kw("SET")
        while True:
            col = self.ident()
            self.expect_op("=")
            st.sets.append((col, self.expr()))
            if not self.accept_op(","):
                break
        if self.accept_kw("WHERE"):
            st.where = self.expr()
        return st

    def delete(self):
        self.expect_kw("DELETE")
        self.expect_kw("FROM")
        st = NS(kind="delete", table=self.ident(), where=None)
        if self.accept_kw("WHERE"):
            st.where = self.expr()
        return st

    def if_clause(self, *words):
        """Accept IF [NOT] EXISTS style optional clause."""
        if self.at_kw("IF"):
            self.next()
            for w in words:
                self.expect_kw(w)
            return True
        return False

    def create(self):
        self.expect_kw("CREATE")
        self.expect_kw("TABLE")
        st = NS(kind="create", if_not_exists=self.if_clause("NOT", "EXISTS"), name=None, columns=[])
        st.name = self.ident()
        self.expect_op("(")
        while True:
            st.columns.append(self.column_def())
            if not self.accept_op(","):
                break
        self.expect_op(")")
        return st

    def column_def(self):
        c = NS(name=self.ident(), type=None, primary_key=False, not_null=False, unique=False,
               default=None)
        if not self.at_kw("INTEGER", "REAL", "TEXT"):
            self.error("expected column type")
        c.type = self.next().value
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
                c.default = self.default_literal()
            else:
                return c

    def default_literal(self):
        t = self.peek()
        if t.kind in ("str",):
            return self.next().value
        if self.accept_kw("NULL"):
            return None
        sign = 1
        if self.at_op("+", "-"):
            sign = -1 if self.next().value == "-" else 1
        t = self.peek()
        if t.kind in ("int", "real"):
            self.next()
            return -t.value if sign < 0 else t.value
        self.error("expected literal")

    def drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        return NS(kind="drop", if_exists=self.if_clause("EXISTS"), name=self.ident())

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
            if self.at_op(*_CMP):
                op = self.next().value
                left = ("bin", "<>" if op == "!=" else op, left, self.concat())
                continue
            if self.at_kw("IS"):
                self.next()
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
                continue
            neg = False
            if self.at_kw("NOT") and self.at_kw("IN", "BETWEEN", "LIKE", k=1):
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
        while self.accept_op("||"):
            left = ("bin", "||", left, self.additive())
        return left

    def additive(self):
        left = self.term()
        while self.at_op("+", "-"):
            op = self.next().value
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.at_op("*", "/", "%"):
            op = self.next().value
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.at_op("-", "+"):
            op = self.next().value
            return ("neg" if op == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.peek()
        if t.kind in ("int", "real", "str"):
            self.next()
            return ("lit", t.value)
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return ("paren", e)
        if t.kind == "id":
            self.next()
            if self.accept_op("("):
                args, star = [], False
                if self.accept_op("*"):
                    star = True
                elif not self.at_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("func", t.value, args, star)
            if self.accept_op("."):
                return ("col", t.value, self.ident())
            return ("col", None, t.value)
        self.error()


def _guarded(text, method):
    p = Parser(text)
    try:
        return getattr(p, method)()
    except RecursionError:
        p.error("expression nested too deeply")


def parse_one(text):
    return _guarded(text, "parse_one")


def parse_all(text):
    return _guarded(text, "parse_all")
