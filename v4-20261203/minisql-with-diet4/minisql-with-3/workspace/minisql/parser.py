"""Recursive-descent parser producing statement objects and expression tuples.

Expression nodes (unresolved):
  ('lit', value) ('col', qualifier|None, name) ('un', op, e) ('not', e)
  ('bin', op, l, r) ('isnull', e, negated) ('in', e, [items], negated)
  ('between', e, lo, hi, negated) ('like', e, pattern, negated)
  ('func', name_as_written, [args] | None for '*')
"""

from dataclasses import dataclass, field

from .errors import SQLError
from .lexer import tokenize, position

COMPARE_OPS = ("=", "<>", "<", "<=", ">", ">=")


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
    columns: object  # list of names or None
    rows: list


@dataclass
class Update:
    table: str
    sets: list  # (column, expr)
    where: object


@dataclass
class Delete:
    table: str
    where: object


@dataclass
class SelectItem:
    expr: object  # expression, or None for a star
    alias: str = None
    text: str = ""
    plain: bool = False  # a bare column reference (no parentheses)
    star: bool = False
    star_qual: str = None


@dataclass
class OrderItem:
    expr: object
    desc: bool
    single_token: bool
    int_value: object  # value if the item is exactly one integer token


@dataclass
class Select:
    distinct: bool
    items: list
    source: object  # (name, alias) or None
    joins: list = field(default_factory=list)  # (left?, name, alias, on)
    where: object = None
    group_by: list = field(default_factory=list)
    having: object = None
    order_by: list = field(default_factory=list)
    limit: object = None
    offset: object = None


@dataclass
class TxnStmt:
    kind: str  # BEGIN / COMMIT / ROLLBACK


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.pos = 0

    # -- helpers ---------------------------------------------------------
    @property
    def cur(self):
        return self.toks[self.pos]

    def peek(self, k):
        return self.toks[min(self.pos + k, len(self.toks) - 1)]

    def error(self, tok=None, message="syntax error"):
        tok = tok or self.cur
        raise SQLError(message, *position(self.text, tok.start))

    def advance(self):
        tok = self.toks[self.pos]
        self.pos += 1
        return tok

    def at_kw(self, *words):
        t = self.cur
        return t.kind == "kw" and t.value in words

    def at_op(self, *ops):
        t = self.cur
        return t.kind == "op" and t.value in ops

    def accept_kw(self, *words):
        if self.at_kw(*words):
            return self.advance().value
        return None

    def accept_op(self, *ops):
        if self.at_op(*ops):
            return self.advance().value
        return None

    def expect_kw(self, word):
        if not self.at_kw(word):
            self.error(message=f"expected {word}")
        return self.advance()

    def expect_op(self, op):
        if not self.at_op(op):
            self.error(message=f"expected {op!r}")
        return self.advance()

    def ident(self):
        if self.cur.kind != "id":
            self.error(message="expected identifier")
        return self.advance().value

    def int_literal(self):
        if self.cur.kind != "int":
            self.error(message="expected integer")
        return self.advance().value

    # -- scripts ---------------------------------------------------------
    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    def parse_script(self):
        """Parse every statement; stray semicolons are ignored."""
        stmts = []
        self.skip_semicolons()
        while self.cur.kind != "eof":
            stmts.append(self.statement())
            if self.cur.kind != "eof" and not self.at_op(";"):
                self.error()
            self.skip_semicolons()
        return stmts

    def parse_one(self):
        """Parse exactly one statement with an optional trailing ';'."""
        self.skip_semicolons()
        stmt = self.statement()
        self.accept_op(";")
        if self.cur.kind != "eof":
            self.error()
        return stmt

    def statement(self):
        t = self.cur
        if t.kind == "kw":
            handler = {"SELECT": self.select, "INSERT": self.insert,
                       "UPDATE": self.update, "DELETE": self.delete,
                       "CREATE": self.create, "DROP": self.drop}.get(t.value)
            if handler:
                return handler()
            if t.value in ("BEGIN", "COMMIT", "ROLLBACK"):
                self.advance()
                self.accept_kw("TRANSACTION")
                return TxnStmt(t.value)
        self.error()

    # -- DDL -------------------------------------------------------------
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
        if not self.at_kw("INTEGER", "REAL", "TEXT"):
            self.error(message="expected column type")
        col.type = self.advance().value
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
        sign = self.accept_op("+", "-")
        t = self.cur
        if t.kind in ("int", "real"):
            self.advance()
            return -t.value if sign == "-" else t.value
        if sign is None:
            if t.kind == "str":
                self.advance()
                return t.value
            if self.accept_kw("NULL"):
                return None
        self.error(message="expected literal")

    def drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        ie = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            ie = True
        return DropTable(self.ident(), ie)

    # -- DML -------------------------------------------------------------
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

    # -- SELECT ----------------------------------------------------------
    def select(self):
        self.expect_kw("SELECT")
        st = Select(bool(self.accept_kw("DISTINCT")), [self.select_item()], None)
        while self.accept_op(","):
            st.items.append(self.select_item())
        if self.accept_kw("FROM"):
            st.source = self.table_ref()
            while True:
                left = False
                if self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    left = True
                elif self.accept_kw("INNER"):
                    pass
                elif not self.at_kw("JOIN"):
                    break
                self.expect_kw("JOIN")
                name, alias = self.table_ref()
                self.expect_kw("ON")
                st.joins.append((left, name, alias, self.expr()))
        if self.accept_kw("WHERE"):
            st.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            st.group_by = [self.expr()]
            while self.accept_op(","):
                st.group_by.append(self.expr())
        if self.accept_kw("HAVING"):
            st.having = self.expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            st.order_by = [self.order_item()]
            while self.accept_op(","):
                st.order_by.append(self.order_item())
        if self.accept_kw("LIMIT"):
            st.limit = self.int_literal()
            if self.accept_kw("OFFSET"):
                st.offset = self.int_literal()
        return st

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.cur.kind == "id":
            alias = self.advance().value
        return name, alias

    def select_item(self):
        if self.accept_op("*"):
            return SelectItem(None, star=True)
        t, t1, t2 = self.cur, self.peek(1), self.peek(2)
        if (t.kind == "id" and t1.kind == "op" and t1.value == "."
                and t2.kind == "op" and t2.value == "*"):
            self.pos += 3
            return SelectItem(None, star=True, star_qual=t.value)
        first = self.pos
        e = self.expr()
        text = self.text[self.toks[first].start:self.toks[self.pos - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.cur.kind == "id":
            alias = self.advance().value
        plain = e[0] == "col" and text[0] != "("
        return SelectItem(e, alias, text, plain)

    def order_item(self):
        first = self.pos
        e = self.expr()
        single = self.pos - first == 1
        int_value = self.toks[first].value if single and self.toks[first].kind == "int" else None
        desc = False
        if self.accept_kw("DESC"):
            desc = True
        else:
            self.accept_kw("ASC")
        return OrderItem(e, desc, single, int_value)

    # -- expressions -----------------------------------------------------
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
            if self.at_op(*COMPARE_OPS):
                op = self.advance().value
                left = ("bin", op, left, self.concat())
            elif self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.at_kw("NOT", "IN", "BETWEEN", "LIKE"):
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
                    self.error()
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
            op = self.advance().value
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.at_op("*", "/", "%"):
            op = self.advance().value
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.at_op("-", "+"):
            op = self.advance().value
            return ("un", op, self.unary())
        return self.primary()

    def primary(self):
        t = self.cur
        if t.kind in ("int", "real", "str"):
            self.advance()
            return ("lit", t.value)
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "id":
            self.advance()
            if self.accept_op("("):
                if self.accept_op("*"):
                    self.expect_op(")")
                    return ("func", t.value, None)
                args = []
                if not self.at_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("func", t.value, args)
            if self.accept_op("."):
                return ("col", t.value, self.ident())
            return ("col", None, t.value)
        self.error()
