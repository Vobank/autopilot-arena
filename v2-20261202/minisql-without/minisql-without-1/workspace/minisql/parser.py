"""Recursive-descent parser producing a small tuple/namespace AST.

Expression nodes are tuples whose first element is the kind:
  ('lit', v) ('col', qualifier, name) ('ci', index) ('un', op, e) ('bin', op, l, r)
  ('cmp', op, l, r) ('and', l, r) ('or', l, r) ('not', e) ('isnull', e, neg)
  ('in', e, [items], neg) ('between', e, a, b, neg) ('like', e, p, neg)
  ('func', name, [args], star)
"""
from types import SimpleNamespace as NS

from .lexer import Source, tokenize

_CMP_OPS = ("=", "<>", "<", "<=", ">", ">=")
_TYPES = ("INTEGER", "REAL", "TEXT")


def parse(text, single):
    """Parse text into a list of statements (exactly one if `single`)."""
    src = Source(text)
    p = Parser(src, tokenize(src))
    stmts = []
    p.skip_semis()
    if single:
        if p.at_eof():
            raise p.error()
        stmts.append(p.statement())
        if not (p.at_eof() or p.is_op(";")):
            raise p.error()
        p.skip_semis()
        if not p.at_eof():
            raise p.error()
        return stmts
    while not p.at_eof():
        stmts.append(p.statement())
        if not (p.at_eof() or p.is_op(";")):
            raise p.error()
        p.skip_semis()
    return stmts


class Parser:
    def __init__(self, src, toks):
        self.src, self.toks, self.i = src, toks, 0

    # -- token helpers ---------------------------------------------------
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def at_eof(self):
        return self.peek().kind == "eof"

    def error(self, tok=None):
        tok = tok or self.peek()
        if tok.kind == "eof":
            return self.src.error("unexpected end of input", tok.start)
        return self.src.error(f"unexpected {self.src.text[tok.start:tok.end]!r}", tok.start)

    def is_kw(self, *names):
        t = self.peek()
        return t.kind == "kw" and t.value in names

    def is_op(self, *ops):
        t = self.peek()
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
        if not self.accept_op(op):
            raise self.error()

    def ident(self):
        if self.peek().kind != "id":
            raise self.error()
        return self.next().value

    def skip_semis(self):
        while self.accept_op(";"):
            pass

    # -- statements ------------------------------------------------------
    def statement(self):
        t = self.peek()
        if t.kind == "kw":
            handler = {
                "SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
                "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn,
            }.get(t.value)
            if handler:
                return handler()
        raise self.error()

    def txn(self):
        kind = self.next().value.lower()
        self.accept_kw("TRANSACTION")
        return NS(kind=kind)

    def create(self):
        self.expect_kw("CREATE")
        self.expect_kw("TABLE")
        if_not_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            if_not_exists = True
        name = self.ident()
        self.expect_op("(")
        cols = [self.coldef()]
        while self.accept_op(","):
            cols.append(self.coldef())
        self.expect_op(")")
        return NS(kind="create", name=name, columns=cols, if_not_exists=if_not_exists)

    def coldef(self):
        col = NS(name=self.ident(), type=self.expect_kw(*_TYPES), pk=False,
                 not_null=False, unique=False, default=None)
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

    def drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return NS(kind="drop", name=self.ident(), if_exists=if_exists)

    def insert(self):
        self.expect_kw("INSERT")
        self.expect_kw("INTO")
        name = self.ident()
        columns = None
        if self.accept_op("("):
            columns = [self.ident()]
            while self.accept_op(","):
                columns.append(self.ident())
            self.expect_op(")")
        self.expect_kw("VALUES")
        rows = [self.value_row()]
        while self.accept_op(","):
            rows.append(self.value_row())
        return NS(kind="insert", table=name, columns=columns, rows=rows)

    def value_row(self):
        self.expect_op("(")
        row = [self.expr()]
        while self.accept_op(","):
            row.append(self.expr())
        self.expect_op(")")
        return row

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
        return NS(kind="update", table=name, sets=sets, where=where)

    def delete(self):
        self.expect_kw("DELETE")
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="delete", table=name, where=where)

    # -- SELECT ----------------------------------------------------------
    def select(self):
        self.expect_kw("SELECT")
        s = NS(kind="select", distinct=self.accept_kw("DISTINCT"), items=[], sources=[],
               where=None, group_by=[], having=None, order_by=[], limit=None, offset=None)
        s.items.append(self.select_item())
        while self.accept_op(","):
            s.items.append(self.select_item())
        if self.accept_kw("FROM"):
            s.sources.append((self.table_ref(), None, None))
            while True:
                if self.accept_kw("JOIN"):
                    join = "inner"
                elif self.accept_kw("INNER"):
                    self.expect_kw("JOIN")
                    join = "inner"
                elif self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    join = "left"
                else:
                    break
                ref = self.table_ref()
                self.expect_kw("ON")
                s.sources.append((ref, join, self.expr()))
        if self.accept_kw("WHERE"):
            s.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            s.group_by.append(self.expr())
            while self.accept_op(","):
                s.group_by.append(self.expr())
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
                s.order_by.append((e, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            s.limit = self.unsigned_int()
            if self.accept_kw("OFFSET"):
                s.offset = self.unsigned_int()
        return s

    def unsigned_int(self):
        if self.peek().kind != "int":
            raise self.error()
        return self.next().value

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return (name, alias)

    def select_item(self):
        if self.accept_op("*"):
            return ("star", None)
        if (self.peek().kind == "id" and self.peek(1).kind == "op" and self.peek(1).value == "."
                and self.peek(2).kind == "op" and self.peek(2).value == "*"):
            q = self.next().value
            self.next()
            self.next()
            return ("star", q)
        first = self.peek().start
        node = self.expr()
        text = self.src.text[first:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return ("expr", node, alias, text)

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
            if self.is_op(*_CMP_OPS):
                op = self.next().value
                left = ("cmp", op, left, self.concat())
            elif self.accept_kw("IS"):
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.is_kw("NOT"):
                self.next()
                left = self.postfix(left, True)
            elif self.is_kw("IN", "BETWEEN", "LIKE"):
                left = self.postfix(left, False)
            else:
                return left

    def postfix(self, left, neg):
        kind = self.expect_kw("IN", "BETWEEN", "LIKE")
        if kind == "IN":
            self.expect_op("(")
            items = [self.expr()]
            while self.accept_op(","):
                items.append(self.expr())
            self.expect_op(")")
            return ("in", left, items, neg)
        if kind == "BETWEEN":
            low = self.concat()
            self.expect_kw("AND")
            return ("between", left, low, self.concat(), neg)
        return ("like", left, self.concat(), neg)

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
                return self.call(t.value)
            if self.accept_op("."):
                return ("col", t.value, self.ident())
            return ("col", None, t.value)
        raise self.error()

    def call(self, name):
        if self.accept_op("*"):
            self.expect_op(")")
            return ("func", name, [], True)
        args = []
        if not self.is_op(")"):
            args.append(self.expr())
            while self.accept_op(","):
                args.append(self.expr())
        self.expect_op(")")
        return ("func", name, args, False)
