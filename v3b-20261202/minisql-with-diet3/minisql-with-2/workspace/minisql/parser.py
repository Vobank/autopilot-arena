"""Recursive-descent parser producing statement and expression trees.

Expression nodes are tuples whose first element is the node kind:
``lit, col, un, bin, and, or, not, isnull, in, between, like, func``.
Statements are ``types.SimpleNamespace`` objects with a ``kind`` attribute.
"""

from types import SimpleNamespace as NS

from .errors import SQLError
from .lexer import position, tokenize

COMPARE_OPS = ("=", "<>", "<", "<=", ">", ">=")


def parse_script(text):
    """Parse all statements of ``text`` (stray ';' ignored)."""
    return Parser(text).script()


def parse_one(text):
    """Parse exactly one statement (optionally followed by ';')."""
    return Parser(text).single()


class Parser:
    def __init__(self, text):
        self.text = text
        self.tokens = tokenize(text)
        self.pos = 0

    # -- token helpers -------------------------------------------------
    @property
    def tok(self):
        return self.tokens[self.pos]

    def peek(self, k=1):
        return self.tokens[min(self.pos + k, len(self.tokens) - 1)]

    def error(self, tok=None):
        tok = tok or self.tok
        line, column = position(self.text, tok.start)
        what = "end of input" if tok.kind == "eof" else repr(self.text[tok.start:tok.end])
        return SQLError(f"syntax error near {what}", line, column)

    def advance(self):
        tok = self.tok
        if tok.kind != "eof":
            self.pos += 1
        return tok

    def is_kw(self, *names):
        return self.tok.kind == "kw" and self.tok.value in names

    def is_op(self, *ops):
        return self.tok.kind == "op" and self.tok.value in ops

    def accept_kw(self, name):
        if self.is_kw(name):
            self.pos += 1
            return True
        return False

    def accept_op(self, op):
        if self.is_op(op):
            self.pos += 1
            return True
        return False

    def expect_kw(self, *names):
        if not self.is_kw(*names):
            raise self.error()
        return self.advance().value

    def expect_op(self, op):
        if not self.is_op(op):
            raise self.error()
        self.advance()

    def ident(self):
        if self.tok.kind != "id":
            raise self.error()
        return self.advance().value

    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    # -- scripts -------------------------------------------------------
    def script(self):
        stmts = []
        self.skip_semicolons()
        while self.tok.kind != "eof":
            stmts.append(self.statement())
            if self.tok.kind != "eof" and not self.is_op(";"):
                raise self.error()
            self.skip_semicolons()
        return stmts

    def single(self):
        self.skip_semicolons()
        stmt = self.statement()
        self.skip_semicolons()
        if self.tok.kind != "eof":
            raise self.error()
        return stmt

    # -- statements ----------------------------------------------------
    def statement(self):
        if self.tok.kind != "kw":
            raise self.error()
        handler = {
            "SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
            "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
            "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn,
        }.get(self.tok.value)
        if handler is None:
            raise self.error()
        return handler()

    def txn(self):
        kind = self.advance().value
        self.accept_kw("TRANSACTION")
        return NS(kind=kind.lower())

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
        col = NS(name=self.ident(), type=self.expect_kw("INTEGER", "REAL", "TEXT"),
                 primary_key=False, not_null=False, unique=False, default=None)
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                col.primary_key = True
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
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.advance().value == "-" else 1
            if self.tok.kind not in ("int", "real"):
                raise self.error()
        tok = self.tok
        if tok.kind in ("int", "real"):
            self.advance()
            return sign * tok.value
        if tok.kind == "str":
            self.advance()
            return tok.value
        if self.accept_kw("NULL"):
            return None
        raise self.error()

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
        return NS(kind="insert", table=table, columns=columns, rows=rows)

    def value_row(self):
        self.expect_op("(")
        row = [self.expr()]
        while self.accept_op(","):
            row.append(self.expr())
        self.expect_op(")")
        return row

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
    def select(self):
        self.advance()
        s = NS(kind="select", distinct=False, items=[], tables=[], where=None,
               group_by=[], having=None, order_by=[], limit=None, offset=None)
        s.distinct = self.accept_kw("DISTINCT")
        s.items.append(self.select_item())
        while self.accept_op(","):
            s.items.append(self.select_item())
        if self.accept_kw("FROM"):
            s.tables.append(self.table_ref(None))
            while True:
                if self.is_kw("JOIN", "INNER"):
                    self.accept_kw("INNER")
                    left = False
                elif self.is_kw("LEFT"):
                    self.advance()
                    self.accept_kw("OUTER")
                    left = True
                else:
                    break
                self.expect_kw("JOIN")
                ref = self.table_ref(left)
                self.expect_kw("ON")
                ref.on = self.expr()
                s.tables.append(ref)
        if self.accept_kw("WHERE"):
            s.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            s.group_by = [self.expr()]
            while self.accept_op(","):
                s.group_by.append(self.expr())
        if self.accept_kw("HAVING"):
            s.having = self.expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            s.order_by = [self.order_item()]
            while self.accept_op(","):
                s.order_by.append(self.order_item())
        if self.accept_kw("LIMIT"):
            s.limit = self.unsigned_int()
            if self.accept_kw("OFFSET"):
                s.offset = self.unsigned_int()
        return s

    def unsigned_int(self):
        if self.tok.kind != "int":
            raise self.error()
        return self.advance().value

    def table_ref(self, left):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.advance().value
        return NS(name=name, alias=alias, left=left, on=None)

    def select_item(self):
        if self.is_op("*"):
            self.advance()
            return NS(star=True, qualifier=None)
        if (self.tok.kind == "id" and self.peek().kind == "op" and self.peek().value == "."
                and self.peek(2).kind == "op" and self.peek(2).value == "*"):
            q = self.advance().value
            self.pos += 2
            return NS(star=True, qualifier=q)
        expr, text = self.expr_with_text()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.advance().value
        return NS(star=False, expr=expr, alias=alias, text=text)

    def order_item(self):
        first = self.pos
        expr, _ = self.expr_with_text()
        single = self.pos == first + 1
        tok = self.tokens[first]
        position_k = tok.value if single and tok.kind == "int" else None
        alias = tok.value if single and tok.kind == "id" else None
        desc = False
        if self.accept_kw("DESC"):
            desc = True
        else:
            self.accept_kw("ASC")
        return NS(expr=expr, desc=desc, position=position_k, alias=alias)

    def expr_with_text(self):
        first = self.pos
        e = self.expr()
        text = self.text[self.tokens[first].start:self.tokens[self.pos - 1].end]
        return e, text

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
        return self.comparison()

    def comparison(self):
        left = self.concat()
        while True:
            if self.is_op(*COMPARE_OPS):
                op = self.advance().value
                left = ("bin", op, left, self.concat())
            elif self.is_kw("IS"):
                self.advance()
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            else:
                neg = False
                if (self.is_kw("NOT") and self.peek().kind == "kw"
                        and self.peek().value in ("IN", "BETWEEN", "LIKE")):
                    self.advance()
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
        while self.is_op("+", "-"):
            op = self.advance().value
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.advance().value
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-", "+"):
            op = self.advance().value
            return ("un", op, self.unary())
        return self.primary()

    def primary(self):
        tok = self.tok
        if tok.kind in ("int", "real", "str"):
            self.advance()
            return ("lit", tok.value)
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if tok.kind == "id":
            self.advance()
            if self.accept_op("("):
                return self.call(tok.value)
            if self.is_op(".") and self.peek().kind == "id":
                self.advance()
                return ("col", tok.value, self.advance().value)
            return ("col", None, tok.value)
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
