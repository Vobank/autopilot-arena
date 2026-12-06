"""Recursive-descent parser producing plain tuples / namedtuples.

Expressions are tagged tuples:
  ('lit', v) ('col', qual, name) ('un', op, e) ('bin', op, a, b) ('and', a, b)
  ('or', a, b) ('not', e) ('isnull', e, neg) ('in', e, items, neg)
  ('between', e, lo, hi, neg) ('like', e, pat, neg) ('func', NAME, args, star, written)
"""

from collections import namedtuple

from .errors import SQLError
from .lexer import tokenize

Select = namedtuple("Select", "distinct items tables where group having order limit offset")
Item = namedtuple("Item", "kind expr alias text qual")  # kind: star | qstar | expr
TableRef = namedtuple("TableRef", "name alias join on")  # join: None | 'inner' | 'left'
Insert = namedtuple("Insert", "table columns rows")
Update = namedtuple("Update", "table sets where")
Delete = namedtuple("Delete", "table where")
ColumnDef = namedtuple("ColumnDef", "name type primary_key not_null unique default")
CreateTable = namedtuple("CreateTable", "name columns if_not_exists")
DropTable = namedtuple("DropTable", "name if_exists")
Txn = namedtuple("Txn", "action")  # begin | commit | rollback

AGGREGATES = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX"})
_CMP_OPS = ("=", "<>", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text):
        self.text = text
        self.tokens = tokenize(text)
        self.i = 0

    # -- token helpers -------------------------------------------------
    @property
    def tok(self):
        return self.tokens[self.i]

    def error(self, message="syntax error"):
        t = self.tok
        raise SQLError(message, t.line, t.column)

    def at_kw(self, *names):
        t = self.tok
        return t.kind == "kw" and t.value in names

    def at_op(self, *ops):
        t = self.tok
        return t.kind == "op" and t.value in ops

    def accept_kw(self, *names):
        if self.at_kw(*names):
            self.i += 1
            return True
        return False

    def accept_op(self, *ops):
        if self.at_op(*ops):
            self.i += 1
            return True
        return False

    def expect_kw(self, name):
        if not self.accept_kw(name):
            self.error(f"expected {name}")

    def expect_op(self, op):
        if not self.accept_op(op):
            self.error(f"expected {op!r}")

    def ident(self):
        t = self.tok
        if t.kind != "id":
            self.error("expected identifier")
        self.i += 1
        return t.value

    # -- statements ----------------------------------------------------
    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    def parse_one(self):
        """Exactly one statement, optionally followed by one ';'."""
        self.skip_semicolons()
        if self.tok.kind == "eof":
            self.error("no statement")
        stmt = self.statement()
        self.accept_op(";")
        if self.tok.kind != "eof":
            self.error("unexpected token after statement")
        return stmt

    def parse_script(self):
        stmts = []
        while True:
            self.skip_semicolons()
            if self.tok.kind == "eof":
                return stmts
            stmts.append(self.statement())
            if self.tok.kind != "eof" and not self.at_op(";"):
                self.error("expected ';' or end of input")

    def statement(self):
        t = self.tok
        if t.kind == "kw":
            handler = {
                "SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
                "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn,
            }.get(t.value)
            if handler:
                return handler()
        self.error("expected a statement")

    def txn(self):
        action = self.tok.value.lower()
        self.i += 1
        self.accept_kw("TRANSACTION")
        return Txn(action)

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
        return CreateTable(name, cols, ine)

    def column_def(self):
        name = self.ident()
        if not self.at_kw("INTEGER", "REAL", "TEXT"):
            self.error("expected column type")
        ctype = self.tok.value
        self.i += 1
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
                default = self.default_literal()
            else:
                break
        return ColumnDef(name, ctype, pk, nn, uq, default)

    def default_literal(self):
        t = self.tok
        sign = 1
        if self.at_op("+", "-"):
            sign = -1 if t.value == "-" else 1
            self.i += 1
            t = self.tok
            if t.kind not in ("int", "real"):
                self.error("expected number")
        if t.kind in ("int", "real"):
            self.i += 1
            return sign * t.value
        if t.kind == "str":
            self.i += 1
            return t.value
        if self.accept_kw("NULL"):
            return None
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
        row = [self.expr()]
        while self.accept_op(","):
            row.append(self.expr())
        self.expect_op(")")
        return row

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

    def select(self):
        self.expect_kw("SELECT")
        distinct = self.accept_kw("DISTINCT")
        items = [self.select_item()]
        while self.accept_op(","):
            items.append(self.select_item())
        tables = []
        if self.accept_kw("FROM"):
            tables.append(self.table_ref(None))
            while True:
                if self.accept_kw("JOIN"):
                    kind = "inner"
                elif self.accept_kw("INNER"):
                    self.expect_kw("JOIN")
                    kind = "inner"
                elif self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    kind = "left"
                else:
                    break
                tables.append(self.table_ref(kind))
        where = self.expr() if self.accept_kw("WHERE") else None
        group = []
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            group.append(self.expr())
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
        return Select(distinct, items, tables, where, group, having, order, limit, offset)

    def unsigned_int(self):
        t = self.tok
        if t.kind != "int":
            self.error("expected integer")
        self.i += 1
        return t.value

    def table_ref(self, join):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.ident()
        on = None
        if join:
            self.expect_kw("ON")
            on = self.expr()
        return TableRef(name, alias, join, on)

    def select_item(self):
        if self.accept_op("*"):
            return Item("star", None, None, None, None)
        last = len(self.tokens) - 1
        t, nxt, nxt2 = self.tok, self.tokens[min(self.i + 1, last)], self.tokens[min(self.i + 2, last)]
        if (t.kind == "id" and nxt.kind == "op" and nxt.value == "."
                and nxt2 is not None and nxt2.kind == "op" and nxt2.value == "*"):
            self.i += 3
            return Item("qstar", None, None, None, t.value)
        first = self.i
        e = self.expr()
        text = self.text[self.tokens[first].start:self.tokens[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.ident()
        return Item("expr", e, alias, text, None)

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
            if self.at_op(*_CMP_OPS):
                op = self.tok.value
                self.i += 1
                left = ("bin", op, left, self.concat())
            elif self.accept_kw("IS"):
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            else:
                neg = False
                if self.at_kw("NOT") and self.tokens[self.i + 1].kind == "kw" \
                        and self.tokens[self.i + 1].value in ("IN", "BETWEEN", "LIKE"):
                    self.i += 1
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
            op = self.tok.value
            self.i += 1
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.at_op("*", "/", "%"):
            op = self.tok.value
            self.i += 1
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.at_op("-", "+"):
            op = self.tok.value
            self.i += 1
            return ("un", op, self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        if t.kind in ("int", "real", "str"):
            self.i += 1
            return ("lit", t.value)
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "id":
            self.i += 1
            if self.accept_op("("):
                if self.accept_op("*"):
                    self.expect_op(")")
                    return ("func", t.value.upper(), [], True, t.value)
                args = []
                if not self.at_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("func", t.value.upper(), args, False, t.value)
            if self.accept_op("."):
                return ("col", t.value, self.ident())
            return ("col", None, t.value)
        self.error("expected expression")


def _guarded(text, method):
    p = Parser(text)
    try:
        return getattr(p, method)()
    except RecursionError:
        raise SQLError("expression too deeply nested", p.tok.line, p.tok.column) from None


def parse_one(text):
    return _guarded(text, "parse_one")


def parse_script(text):
    return _guarded(text, "parse_script")
