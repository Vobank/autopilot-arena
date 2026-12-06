"""Recursive-descent parser producing statement and expression trees.

Expressions are tuples whose first element names the node:
('lit', v) ('col', qualifier|None, name) ('neg', e) ('pos', e) ('bin', op, l, r)
('and', l, r) ('or', l, r) ('not', e) ('isnull', e, negated) ('in', e, items, negated)
('between', e, lo, hi, negated) ('like', e, pattern, negated) ('call', name, args, star)
"""

from collections import namedtuple

from .errors import error_at
from .lexer import tokenize

Select = namedtuple("Select", "distinct items table joins where group having order limit offset")
Item = namedtuple("Item", "star qualifier expr alias text plain")  # star items: expr None
TableRef = namedtuple("TableRef", "name alias")
Join = namedtuple("Join", "left table on")
Insert = namedtuple("Insert", "table columns rows")
Update = namedtuple("Update", "table sets where")
Delete = namedtuple("Delete", "table where")
ColumnDef = namedtuple("ColumnDef", "name type primary_key not_null unique default")
Create = namedtuple("Create", "name if_not_exists columns")
Drop = namedtuple("Drop", "name if_exists")
Txn = namedtuple("Txn", "action")

_COMPARE = ("=", "<>", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text):
        self.text = text
        self.tokens = tokenize(text)
        self.pos = 0

    # -- token helpers -------------------------------------------------
    def peek(self, k=0):
        return self.tokens[min(self.pos + k, len(self.tokens) - 1)]

    def next(self):
        tok = self.tokens[self.pos]
        if tok.kind != "eof":
            self.pos += 1
        return tok

    def fail(self, tok=None, expected=None):
        tok = tok or self.peek()
        if tok.kind == "eof":
            msg = "unexpected end of input"
        else:
            msg = f"unexpected token {self.text[tok.start:tok.end]!r}"
        if expected:
            msg += f", expected {expected}"
        return error_at(self.text, tok.start, msg)

    def is_kw(self, *names):
        t = self.peek()
        return t.kind == "kw" and t.value in names

    def is_op(self, op):
        t = self.peek()
        return t.kind == "op" and t.value == op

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

    def expect_kw(self, name):
        if not self.accept_kw(name):
            raise self.fail(expected=name)

    def expect_op(self, op):
        if not self.accept_op(op):
            raise self.fail(expected=repr(op))

    def ident(self):
        t = self.peek()
        if t.kind != "id":
            raise self.fail(expected="identifier")
        self.pos += 1
        return t.value

    # -- statements ----------------------------------------------------
    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    def at_end(self):
        return self.peek().kind == "eof"

    def statement(self):
        t = self.peek()
        if t.kind != "kw":
            raise self.fail(expected="statement")
        v = t.value
        if v == "SELECT":
            return self.select()
        if v == "INSERT":
            return self.insert()
        if v == "UPDATE":
            return self.update()
        if v == "DELETE":
            return self.delete()
        if v == "CREATE":
            return self.create()
        if v == "DROP":
            return self.drop()
        if v in ("BEGIN", "COMMIT", "ROLLBACK"):
            self.pos += 1
            self.accept_kw("TRANSACTION")
            return Txn(v)
        raise self.fail(expected="statement")

    def script(self):
        """Parse every statement (statements are separated by ';')."""
        stmts = []
        self.skip_semicolons()
        while not self.at_end():
            stmts.append(self.statement())
            if not self.at_end() and not self.is_op(";"):
                raise self.fail()
            self.skip_semicolons()
        return stmts

    def single(self):
        """Parse exactly one statement (stray ';' ignored)."""
        self.skip_semicolons()
        if self.at_end():
            raise self.fail()
        stmt = self.statement()
        self.skip_semicolons()
        if not self.at_end():
            raise self.fail()
        return stmt

    def select(self):
        self.expect_kw("SELECT")
        distinct = self.accept_kw("DISTINCT")
        items = [self.select_item()]
        while self.accept_op(","):
            items.append(self.select_item())
        table, joins = None, []
        if self.accept_kw("FROM"):
            table = self.table_ref()
            while True:
                if self.is_kw("INNER", "JOIN"):
                    left = False
                    self.accept_kw("INNER")
                elif self.is_kw("LEFT"):
                    left = True
                    self.pos += 1
                    self.accept_kw("OUTER")
                else:
                    break
                self.expect_kw("JOIN")
                ref = self.table_ref()
                self.expect_kw("ON")
                joins.append(Join(left, ref, self.expr()))
        where = self.expr() if self.accept_kw("WHERE") else None
        group = []
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            group = [self.expr()]
            while self.accept_op(","):
                group.append(self.expr())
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
            limit = self.unsigned_int()
            if self.accept_kw("OFFSET"):
                offset = self.unsigned_int()
        return Select(distinct, items, table, joins, where, group, having, order, limit, offset)

    def unsigned_int(self):
        t = self.peek()
        if t.kind != "int":
            raise self.fail(expected="integer")
        self.pos += 1
        return t.value

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.ident()
        return TableRef(name, alias)

    def select_item(self):
        if self.is_op("*"):
            self.pos += 1
            return Item(True, None, None, None, None, False)
        if (self.peek().kind == "id" and self.peek(1).kind == "op" and self.peek(1).value == "."
                and self.peek(2).kind == "op" and self.peek(2).value == "*"):
            q = self.ident()
            self.pos += 2
            return Item(True, q, None, None, None, False)
        first = self.pos
        start = self.peek().start
        e = self.expr()
        text = self.text[start:self.tokens[self.pos - 1].end]
        plain = e[0] == "col" and self.pos - first == (1 if e[1] is None else 3)
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.ident()
        return Item(False, None, e, alias, text, plain)

    def insert(self):
        self.expect_kw("INSERT")
        self.expect_kw("INTO")
        table = self.ident()
        columns = None
        if self.accept_op("("):
            columns = [self.ident()]
            while self.accept_op(","):
                columns.append(self.ident())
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
        return Insert(table, columns, rows)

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
        return Create(name, ine, cols)

    def column_def(self):
        name = self.ident()
        t = self.peek()
        if not (t.kind == "kw" and t.value in ("INTEGER", "REAL", "TEXT")):
            raise self.fail(expected="column type")
        self.pos += 1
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
                default = self.literal()
            else:
                break
        return ColumnDef(name, t.value, pk, nn, uq, default)

    def literal(self):
        t = self.peek()
        if t.kind == "kw" and t.value == "NULL":
            self.pos += 1
            return None
        if t.kind == "str":
            self.pos += 1
            return t.value
        sign = 1
        if t.kind == "op" and t.value in ("+", "-"):
            sign = -1 if t.value == "-" else 1
            self.pos += 1
            t = self.peek()
            if t.kind not in ("int", "real"):
                raise self.fail(expected="number")
        if t.kind in ("int", "real"):
            self.pos += 1
            return t.value * sign
        raise self.fail(expected="literal")

    def drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        ie = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            ie = True
        return Drop(self.ident(), ie)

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
                self.pos += 1
                left = ("bin", t.value, left, self.concat())
                continue
            if self.accept_kw("IS"):
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
                continue
            neg = False
            if self.is_kw("NOT") and self.peek(1).kind == "kw" and \
                    self.peek(1).value in ("IN", "BETWEEN", "LIKE"):
                self.pos += 1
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
            op = self.next().value
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*") or self.is_op("/") or self.is_op("%"):
            op = self.next().value
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.accept_op("-"):
            return ("neg", self.unary())
        if self.accept_op("+"):
            return ("pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.peek()
        if t.kind in ("int", "real", "str"):
            self.pos += 1
            return ("lit", t.value)
        if t.kind == "kw" and t.value == "NULL":
            self.pos += 1
            return ("lit", None)
        if t.kind == "op" and t.value == "(":
            self.pos += 1
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "id":
            self.pos += 1
            if self.accept_op("("):
                if self.accept_op("*"):
                    self.expect_op(")")
                    return ("call", t.value, [], True)
                args = []
                if not self.is_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("call", t.value, args, False)
            if self.accept_op("."):
                return ("col", t.value, self.ident())
            return ("col", None, t.value)
        raise self.fail(expected="expression")


def parse_one(text):
    return Parser(text).single()


def parse_script(text):
    return Parser(text).script()
