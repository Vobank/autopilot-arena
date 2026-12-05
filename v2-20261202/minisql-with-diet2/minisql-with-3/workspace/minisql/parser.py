"""Recursive-descent parser producing plain tuples / namedtuples."""

from collections import namedtuple

from .errors import SQLError
from .lexer import tokenize

ColDef = namedtuple("ColDef", "name type primary_key not_null unique default")  # default: None | (value,)
Create = namedtuple("Create", "name if_not_exists columns")
Drop = namedtuple("Drop", "name if_exists")
Insert = namedtuple("Insert", "table columns rows")
Update = namedtuple("Update", "table sets where")
Delete = namedtuple("Delete", "table where")
Select = namedtuple(
    "Select", "distinct items table alias joins where group having order limit offset")
Join = namedtuple("Join", "left table alias on")
Txn = namedtuple("Txn", "kind")

_COMPARE = ("=", "<>", "<", "<=", ">", ">=")


def parse_script(text):
    """Parse every statement in the text; return a list of statements."""
    p = _Parser(text)
    stmts = []
    while True:
        p.skip_semicolons()
        if p.peek().kind == "eof":
            return stmts
        stmts.append(p.statement())
        p.end_of_statement()


def parse_single(text):
    """Parse exactly one statement (optionally followed by ';')."""
    p = _Parser(text)
    p.skip_semicolons()
    stmt = p.statement()
    p.skip_semicolons()
    if p.peek().kind != "eof":
        p.fail(p.peek())
    return stmt


class _Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0

    # -- token helpers ------------------------------------------------
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def fail(self, tok, expected=None):
        what = "end of input" if tok.kind == "eof" else repr(self.text[tok.start:tok.end])
        msg = f"unexpected {what}" + (f", expected {expected}" if expected else "")
        raise SQLError(msg, tok.line, tok.col)

    def is_kw(self, *words, k=0):
        t = self.peek(k)
        return t.kind == "kw" and t.value in words

    def is_op(self, *ops, k=0):
        t = self.peek(k)
        return t.kind == "op" and t.value in ops

    def accept_kw(self, *words):
        if self.is_kw(*words):
            return self.next()
        return None

    def accept_op(self, *ops):
        if self.is_op(*ops):
            return self.next()
        return None

    def expect_kw(self, word):
        if not self.is_kw(word):
            self.fail(self.peek(), word)
        return self.next()

    def expect_op(self, op):
        if not self.is_op(op):
            self.fail(self.peek(), repr(op))
        return self.next()

    def ident(self):
        t = self.peek()
        if t.kind != "id":
            self.fail(t, "identifier")
        return self.next().value

    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    def end_of_statement(self):
        t = self.peek()
        if t.kind != "eof" and not self.is_op(";"):
            self.fail(t)

    # -- statements ---------------------------------------------------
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
        self.fail(t, "a statement")

    def txn(self):
        kind = self.next().value
        self.accept_kw("TRANSACTION")
        return Txn(kind)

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
        cols = [self.coldef()]
        while self.accept_op(","):
            cols.append(self.coldef())
        self.expect_op(")")
        return Create(name, ine, cols)

    def coldef(self):
        name = self.ident()
        t = self.peek()
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            self.fail(t, "column type")
        ctype = self.next().value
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
                default = (self.default_literal(),)
            else:
                break
        return ColDef(name, ctype, pk, nn, uq, default)

    def default_literal(self):
        if self.accept_kw("NULL"):
            return None
        sign = self.accept_op("+", "-")
        t = self.peek()
        if t.kind in ("int", "real"):
            self.next()
            return -t.value if sign and sign.value == "-" else t.value
        if sign is None and t.kind == "str":
            self.next()
            return t.value
        self.fail(t, "literal")

    def drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        ie = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            ie = True
        return Drop(self.ident(), ie)

    def insert(self):
        self.expect_kw("INSERT")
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
        return Insert(table, cols, rows)

    def value_row(self):
        self.expect_op("(")
        vals = [self.expr()]
        while self.accept_op(","):
            vals.append(self.expr())
        self.expect_op(")")
        return vals

    def update(self):
        self.expect_kw("UPDATE")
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
        return Update(table, sets, where)

    def delete(self):
        self.expect_kw("DELETE")
        self.expect_kw("FROM")
        table = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return Delete(table, where)

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.ident()
        return name, alias

    def select(self):
        self.expect_kw("SELECT")
        distinct = bool(self.accept_kw("DISTINCT"))
        items = [self.select_item()]
        while self.accept_op(","):
            items.append(self.select_item())
        table = alias = None
        joins = []
        if self.accept_kw("FROM"):
            table, alias = self.table_ref()
            while True:
                left = False
                if self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    left = True
                elif self.accept_kw("INNER"):
                    pass
                elif not self.is_kw("JOIN"):
                    break
                self.expect_kw("JOIN")
                jt, ja = self.table_ref()
                self.expect_kw("ON")
                joins.append(Join(left, jt, ja, self.expr()))
        where = self.expr() if self.accept_kw("WHERE") else None
        group = []
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            group = self.expr_list()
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
        return Select(distinct, items, table, alias, joins, where, group, having,
                      order, limit, offset)

    def uint(self):
        t = self.peek()
        if t.kind != "int":
            self.fail(t, "integer")
        return self.next().value

    def expr_list(self):
        out = [self.expr()]
        while self.accept_op(","):
            out.append(self.expr())
        return out

    def select_item(self):
        if self.accept_op("*"):
            return ("star", None)
        if self.peek().kind == "id" and self.is_op(".", k=1) and self.is_op("*", k=2):
            q = self.next().value
            self.next()
            self.next()
            return ("star", q)
        first = self.i
        e = self.expr()
        src = self.text[self.toks[first].start:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.ident()
        return ("expr", e, alias, src)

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
            t = self.peek()
            if t.kind == "op" and t.value in _COMPARE:
                self.next()
                left = ("bin", t.value, left, self.concat())
                continue
            if self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
                continue
            neg = False
            if self.is_kw("NOT") and self.is_kw("IN", "BETWEEN", "LIKE", k=1):
                self.next()
                neg = True
            if self.accept_kw("IN"):
                self.expect_op("(")
                items = self.expr_list()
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
            return ("neg" if op == "-" else "pos", self.unary())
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
                if self.accept_op("*"):
                    self.expect_op(")")
                    return ("func", t.value, [], True)
                args = []
                if not self.is_op(")"):
                    args = self.expr_list()
                self.expect_op(")")
                return ("func", t.value, args, False)
            if self.accept_op("."):
                return ("col", t.value, self.ident())
            return ("col", None, t.value)
        self.fail(t, "expression")
