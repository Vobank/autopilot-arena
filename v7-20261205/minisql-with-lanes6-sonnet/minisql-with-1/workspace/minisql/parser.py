"""Recursive-descent parser producing tuple-based ASTs.

Expression nodes: ('lit', v) ('col', qualifier, name) ('colidx', i) ('neg'|'pos', e)
('not', e) ('and'|'or', a, b) ('cmp', op, a, b) ('bin', op, a, b) ('concat', a, b)
('isnull', e, negated) ('in', e, [items], negated) ('between', e, lo, hi, negated)
('like', e, pattern, negated) ('func', name, [args], star).
"""

from collections import namedtuple

from .lexer import error_at, tokenize

ColumnDef = namedtuple("ColumnDef", "name type primary_key not_null unique default")
Join = namedtuple("Join", "left table alias on")
# items: ('star', qualifier|None) or ('expr', node, alias|None, source_text)
Select = namedtuple("Select", "distinct items table alias joins where group having order limit offset")

_CMP = {"=", "<>", "<", "<=", ">", ">="}


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0

    # -- helpers
    @property
    def tok(self):
        return self.toks[self.i]

    def peek(self, k):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def advance(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def fail(self, what=None, tok=None):
        tok = tok or self.tok
        if tok.kind == "eof":
            msg = "unexpected end of input"
        else:
            msg = f"unexpected {self.text[tok.pos:tok.end]!r}"
        if what:
            msg += f", expected {what}"
        return error_at(self.text, tok.pos, msg)

    def is_kw(self, *names):
        return self.tok.kind == "kw" and self.tok.val in names

    def is_op(self, *ops):
        return self.tok.kind == "op" and self.tok.val in ops

    def accept_kw(self, name):
        if self.is_kw(name):
            self.advance()
            return True
        return False

    def accept_op(self, op):
        if self.is_op(op):
            self.advance()
            return True
        return False

    def expect_kw(self, name):
        if not self.accept_kw(name):
            raise self.fail(name)

    def expect_op(self, op):
        if not self.accept_op(op):
            raise self.fail(repr(op))

    def ident(self):
        if self.tok.kind != "id":
            raise self.fail("identifier")
        return self.advance().val

    # -- statements
    def parse_script(self, single=False):
        stmts = []
        while True:
            while self.accept_op(";"):
                pass
            if self.tok.kind == "eof":
                break
            if single and stmts:
                raise self.fail("end of input")
            stmts.append(self.statement())
            if self.tok.kind != "eof" and not self.is_op(";"):
                raise self.fail("end of statement")
        if single and len(stmts) != 1:
            raise self.fail("a statement")
        return stmts

    def statement(self):
        t = self.tok
        if t.kind == "kw":
            handler = {
                "SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
                "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn,
            }.get(t.val)
            if handler:
                return handler()
        raise self.fail("a statement")

    def txn(self):
        word = self.advance().val.lower()
        self.accept_kw("TRANSACTION")
        return (word,)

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
        return ("create", name, if_not_exists, cols)

    def column_def(self):
        name = self.ident()
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            raise self.fail("column type")
        ctype = self.advance().val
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
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.advance().val == "-" else 1
            if self.tok.kind not in ("int", "real"):
                raise self.fail("number")
        t = self.tok
        if t.kind in ("int", "real"):
            self.advance()
            return sign * t.val
        if t.kind == "str":
            self.advance()
            return t.val
        if self.accept_kw("NULL"):
            return None
        raise self.fail("literal")

    def drop(self):
        self.advance()
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return ("drop", self.ident(), if_exists)

    def insert(self):
        self.advance()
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
        return ("insert", table, cols, rows)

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
        return ("update", table, sets, where)

    def delete(self):
        self.advance()
        self.expect_kw("FROM")
        table = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return ("delete", table, where)

    def alias(self):
        if self.accept_kw("AS"):
            return self.ident()
        if self.tok.kind == "id":
            return self.advance().val
        return None

    def select(self):
        self.advance()
        distinct = self.accept_kw("DISTINCT")
        items = [self.select_item()]
        while self.accept_op(","):
            items.append(self.select_item())
        table = alias = None
        joins = []
        if self.accept_kw("FROM"):
            table = self.ident()
            alias = self.alias()
            while self.is_kw("JOIN", "INNER", "LEFT"):
                left = False
                if self.accept_kw("LEFT"):
                    left = True
                    self.accept_kw("OUTER")
                else:
                    self.accept_kw("INNER")
                self.expect_kw("JOIN")
                jt = self.ident()
                ja = self.alias()
                self.expect_kw("ON")
                joins.append(Join(left, jt, ja, self.expr()))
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
            limit = self.unsigned()
            if self.accept_kw("OFFSET"):
                offset = self.unsigned()
        return ("select", Select(distinct, items, table, alias, joins, where, group,
                                 having, order, limit, offset))

    def unsigned(self):
        if self.tok.kind != "int":
            raise self.fail("integer")
        return self.advance().val

    def select_item(self):
        if self.accept_op("*"):
            return ("star", None)
        t, n = self.tok, self.peek(1)
        if t.kind == "id" and n.kind == "op" and n.val == ".":
            n2 = self.peek(2)
            if n2.kind == "op" and n2.val == "*":
                self.i += 3
                return ("star", t.val)
        first = self.i
        node = self.expr()
        text = self.text[self.toks[first].pos:self.toks[self.i - 1].end]
        return ("expr", node, self.alias(), text)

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
            if self.tok.kind == "op" and self.tok.val in _CMP:
                op = self.advance().val
                left = ("cmp", op, left, self.concat())
            elif self.accept_kw("IS"):
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.is_kw("NOT", "IN", "BETWEEN", "LIKE"):
                neg = self.accept_kw("NOT")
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
                    raise self.fail("IN, BETWEEN or LIKE")
            else:
                return left

    def concat(self):
        left = self.additive()
        while self.accept_op("||"):
            left = ("concat", left, self.additive())
        return left

    def additive(self):
        left = self.term()
        while self.is_op("+", "-"):
            op = self.advance().val
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.advance().val
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-", "+"):
            op = self.advance().val
            return ("neg" if op == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        if t.kind in ("int", "real", "str"):
            self.advance()
            return ("lit", t.val)
        if t.kind == "kw" and t.val == "NULL":
            self.advance()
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


def parse(text, single=False):
    """Parse ``text`` into a list of statements (exactly one if ``single``)."""
    parser = Parser(text)
    try:
        return parser.parse_script(single)
    except RecursionError:
        raise parser.fail("less deeply nested input") from None
