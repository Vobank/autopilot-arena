"""Recursive-descent parser producing statement objects and tuple-based expression nodes.

Expression nodes: ('lit', v) ('col', qual, name) ('un', op, e) ('not', e) ('bin', op, a, b)
('isnull', e, neg) ('in', e, items, neg) ('between', e, lo, hi, neg) ('like', e, pat, neg)
('func', name, args, star).
"""

from dataclasses import dataclass, field

from .errors import SQLError, position
from .lexer import tokenize

_CMP = {"=": "=", "<>": "<>", "!=": "<>", "<": "<", "<=": "<=", ">": ">", ">=": ">="}


@dataclass
class ColumnDef:
    name: str
    type: str
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: object = None


@dataclass
class CreateTable:
    name: str
    if_not_exists: bool
    columns: list


@dataclass
class DropTable:
    name: str
    if_exists: bool


@dataclass
class Insert:
    table: str
    columns: list  # None = all
    rows: list


@dataclass
class Update:
    table: str
    sets: list  # [(column, expr)]
    where: object


@dataclass
class Delete:
    table: str
    where: object


@dataclass
class TableRef:
    name: str
    alias: str = None
    left: bool = False
    on: object = None


@dataclass
class Select:
    distinct: bool = False
    items: list = field(default_factory=list)  # ('star',) | ('qstar', q) | ('expr', e, alias, text)
    tables: list = field(default_factory=list)
    where: object = None
    group_by: list = field(default_factory=list)
    having: object = None
    order_by: list = field(default_factory=list)  # [(expr, desc)]
    limit: int = None
    offset: int = None


@dataclass
class Txn:
    kind: str  # BEGIN | COMMIT | ROLLBACK


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0

    # -- token helpers
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        tok = self.toks[self.i]
        if tok.kind != "eof":
            self.i += 1
        return tok

    def error(self, message="syntax error"):
        raise SQLError(message, *position(self.text, self.peek().pos))

    def is_kw(self, *words, k=0):
        t = self.peek(k)
        return t.kind == "kw" and t.value in words

    def is_op(self, op, k=0):
        t = self.peek(k)
        return t.kind == "op" and t.value == op

    def accept_kw(self, *words):
        if self.is_kw(*words):
            return self.next()

    def accept_op(self, op):
        if self.is_op(op):
            return self.next()

    def expect_kw(self, word):
        if not self.is_kw(word):
            self.error("expected " + word)
        return self.next()

    def expect_op(self, op):
        if not self.is_op(op):
            self.error("expected " + op)
        return self.next()

    def ident(self):
        if self.peek().kind != "id":
            self.error("expected identifier")
        return self.next().value

    # -- entry points
    def parse_one(self):
        while self.accept_op(";"):
            pass
        stmt = self.statement()
        self.accept_op(";")
        if self.peek().kind != "eof":
            self.error()
        return stmt

    def parse_all(self):
        stmts = []
        while True:
            while self.accept_op(";"):
                pass
            if self.peek().kind == "eof":
                return stmts
            stmts.append(self.statement())
            if not self.is_op(";") and self.peek().kind != "eof":
                self.error()

    # -- statements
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
        self.error()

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
        cols = [self.column_def()]
        while self.accept_op(","):
            cols.append(self.column_def())
        self.expect_op(")")
        return CreateTable(name, ine, cols)

    def column_def(self):
        col = ColumnDef(self.ident(), None)
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            self.error("expected column type")
        col.type = self.next().value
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
        t = self.peek()
        if t.kind == "kw" and t.value == "NULL":
            self.next()
            return None
        if t.kind == "str":
            return self.next().value
        sign = 1
        if self.is_op("+") or self.is_op("-"):
            sign = -1 if self.next().value == "-" else 1
            t = self.peek()
        if t.kind in ("int", "real"):
            return sign * self.next().value
        self.error("expected literal")

    def drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        ie = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            ie = True
        return DropTable(self.ident(), ie)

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
        ref = TableRef(self.ident())
        if self.accept_kw("AS"):
            ref.alias = self.ident()
        elif self.peek().kind == "id":
            ref.alias = self.next().value
        return ref

    def select(self):
        self.expect_kw("SELECT")
        s = Select(distinct=bool(self.accept_kw("DISTINCT")))
        s.items.append(self.select_item())
        while self.accept_op(","):
            s.items.append(self.select_item())
        if self.accept_kw("FROM"):
            s.tables.append(self.table_ref())
            while True:
                left = False
                if self.is_kw("LEFT"):
                    self.next()
                    self.accept_kw("OUTER")
                    left = True
                elif self.is_kw("INNER"):
                    self.next()
                elif not self.is_kw("JOIN"):
                    break
                self.expect_kw("JOIN")
                ref = self.table_ref()
                ref.left = left
                self.expect_kw("ON")
                ref.on = self.expr()
                s.tables.append(ref)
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
            s.limit = self.uint()
            if self.accept_kw("OFFSET"):
                s.offset = self.uint()
        return s

    def uint(self):
        if self.peek().kind != "int":
            self.error("expected integer")
        return self.next().value

    def select_item(self):
        if self.accept_op("*"):
            return ("star",)
        if self.peek().kind == "id" and self.is_op(".", k=1) and self.is_op("*", k=2):
            q = self.next().value
            self.next()
            self.next()
            return ("qstar", q)
        first = self.peek()
        e = self.expr()
        text = self.text[first.pos:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return ("expr", e, alias, text)

    # -- expressions
    def expr(self):
        left = self.and_expr()
        while self.accept_kw("OR"):
            left = ("bin", "OR", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.accept_kw("AND"):
            left = ("bin", "AND", left, self.not_expr())
        return left

    def not_expr(self):
        if self.accept_kw("NOT"):
            return ("not", self.not_expr())
        return self.comparison()

    def comparison(self):
        left = self.concat()
        while True:
            t = self.peek()
            if t.kind == "op" and t.value in _CMP:
                self.next()
                left = ("bin", _CMP[t.value], left, self.concat())
                continue
            if self.is_kw("IS"):
                self.next()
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
        while self.is_op("+") or self.is_op("-"):
            left = ("bin", self.next().value, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*") or self.is_op("/") or self.is_op("%"):
            left = ("bin", self.next().value, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-") or self.is_op("+"):
            return ("un", self.next().value, self.unary())
        return self.primary()

    def primary(self):
        t = self.peek()
        if t.kind in ("int", "real", "str"):
            self.next()
            return ("lit", t.value)
        if t.kind == "kw" and t.value == "NULL":
            self.next()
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
                    return ("func", t.value, [], True)
                args = []
                if not self.is_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("func", t.value, args, False)
            if self.accept_op("."):
                return ("col", t.value, self.ident())
            return ("col", None, t.value)
        self.error()


def _guarded(text, method):
    parser = Parser(text)
    try:
        return getattr(parser, method)()
    except RecursionError:
        raise SQLError("expression nested too deeply", *position(text, parser.peek().pos)) from None


def parse_one(text):
    return _guarded(text, "parse_one")


def parse_all(text):
    return _guarded(text, "parse_all")
