"""Recursive-descent parser producing tuple-based ASTs.

Expressions: ('lit', v) ('col', qual, name, text) ('un', op, e) ('bin', op, a, b)
('and', a, b) ('or', a, b) ('not', a) ('isnull', e, neg) ('in', e, items, neg)
('between', e, lo, hi, neg) ('like', e, pat, neg) ('func', name, args, star)
"""
from .errors import SQLError
from .lexer import position, tokenize


class Select:
    def __init__(self):
        self.distinct = False
        self.items = []      # ('star', qual) or ('expr', node, alias, text)
        self.tables = []     # (name, alias)
        self.joins = []      # (left_outer, on_node) one per table after the first
        self.where = None
        self.group_by = []
        self.having = None
        self.order_by = []   # (node, descending)
        self.limit = None
        self.offset = None


class Parser:
    def __init__(self, sql):
        self.sql = sql
        self.toks = tokenize(sql)
        self.i = 0

    # -- helpers ----------------------------------------------------------
    def error(self, tok, message=None):
        line, col = position(self.sql, tok.start)
        if message is None:
            message = "unexpected end of input" if tok.kind == "eof" else \
                f"unexpected token {self.sql[tok.start:tok.end]!r}"
        return SQLError(message, line, col)

    @property
    def tok(self):
        return self.toks[self.i]

    def advance(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def is_kw(self, *names):
        t = self.tok
        return t.kind == "kw" and t.value in names

    def is_op(self, *ops):
        t = self.tok
        return t.kind == "op" and t.value in ops

    def accept_kw(self, *names):
        if self.is_kw(*names):
            return self.advance()
        return None

    def accept_op(self, *ops):
        if self.is_op(*ops):
            return self.advance()
        return None

    def expect_kw(self, name):
        if not self.is_kw(name):
            raise self.error(self.tok)
        return self.advance()

    def expect_op(self, op):
        if not self.is_op(op):
            raise self.error(self.tok)
        return self.advance()

    def ident(self):
        if self.tok.kind != "id":
            raise self.error(self.tok)
        return self.advance().value

    # -- scripts ----------------------------------------------------------
    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    def parse_script(self):
        stmts = []
        self.skip_semicolons()
        while self.tok.kind != "eof":
            stmts.append(self.statement())
            if self.tok.kind != "eof" and not self.is_op(";"):
                raise self.error(self.tok)
            self.skip_semicolons()
        return stmts

    def parse_one(self):
        self.skip_semicolons()
        stmt = self.statement()
        self.accept_op(";")
        if self.tok.kind != "eof":
            raise self.error(self.tok)
        return stmt

    # -- statements -------------------------------------------------------
    def statement(self):
        t = self.tok
        if t.kind == "kw":
            m = getattr(self, "st_" + t.value.lower(), None)
            if m:
                self.advance()
                return m()
        raise self.error(t)

    def st_begin(self):
        self.accept_kw("TRANSACTION")
        return ("begin",)

    def st_commit(self):
        self.accept_kw("TRANSACTION")
        return ("commit",)

    def st_rollback(self):
        self.accept_kw("TRANSACTION")
        return ("rollback",)

    def st_drop(self):
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return ("drop", self.ident(), if_exists)

    def st_create(self):
        self.expect_kw("TABLE")
        if_not = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            if_not = True
        name = self.ident()
        self.expect_op("(")
        cols = [self.column_def()]
        while self.accept_op(","):
            cols.append(self.column_def())
        self.expect_op(")")
        return ("create", name, if_not, cols)

    def column_def(self):
        name = self.ident()
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            raise self.error(self.tok)
        col = {"name": name, "type": self.advance().value, "primary_key": False,
               "not_null": False, "unique": False, "default": None}
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                col["primary_key"] = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                col["not_null"] = True
            elif self.accept_kw("UNIQUE"):
                col["unique"] = True
            elif self.accept_kw("DEFAULT"):
                col["default"] = self.default_literal()
            else:
                return col

    def default_literal(self):
        t = self.tok
        if t.kind == "str":
            return self.advance().value
        if t.kind == "kw" and t.value == "NULL":
            self.advance()
            return None
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.advance().value == "-" else 1
        if self.tok.kind not in ("int", "real"):
            raise self.error(self.tok)
        v = self.advance().value
        return -v if sign < 0 else v

    def st_insert(self):
        self.expect_kw("INTO")
        name = self.ident()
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
        return ("insert", name, cols, rows)

    def value_row(self):
        self.expect_op("(")
        row = [self.expr()]
        while self.accept_op(","):
            row.append(self.expr())
        self.expect_op(")")
        return row

    def st_update(self):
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
        return ("update", name, sets, where)

    def st_delete(self):
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return ("delete", name, where)

    def st_select(self):
        s = Select()
        s.distinct = bool(self.accept_kw("DISTINCT"))
        s.items.append(self.select_item())
        while self.accept_op(","):
            s.items.append(self.select_item())
        if self.accept_kw("FROM"):
            s.tables.append(self.table_ref())
            while True:
                outer = False
                if self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    outer = True
                    self.expect_kw("JOIN")
                elif self.accept_kw("INNER"):
                    self.expect_kw("JOIN")
                elif not self.accept_kw("JOIN"):
                    break
                s.tables.append(self.table_ref())
                self.expect_kw("ON")
                s.joins.append((outer, self.expr()))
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
        return ("select", s)

    def unsigned_int(self):
        if self.tok.kind != "int":
            raise self.error(self.tok)
        return self.advance().value

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.advance().value
        return (name, alias)

    def select_item(self):
        if self.accept_op("*"):
            return ("star", None)
        t = self.tok
        if t.kind == "id" and self.toks[self.i + 1].kind == "op" and \
                self.toks[self.i + 1].value == "." and self.toks[self.i + 2].kind == "op" \
                and self.toks[self.i + 2].value == "*":
            self.i += 3
            return ("star", t.value)
        first = self.i
        node = self.expr()
        text = self.sql[self.toks[first].start:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.advance().value
        return ("expr", node, alias, text)

    # -- expressions ------------------------------------------------------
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
            if self.is_op("=", "<>", "!=", "<", "<=", ">", ">="):
                op = self.advance().value
                left = ("bin", "<>" if op == "!=" else op, left, self.concat())
                continue
            if self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
                continue
            neg = False
            if self.is_kw("NOT"):
                self.advance()
                neg = True
                if not self.is_kw("IN", "BETWEEN", "LIKE"):
                    raise self.error(self.tok)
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
        t = self.tok
        if t.kind in ("int", "real", "str"):
            self.advance()
            return ("lit", t.value)
        if t.kind == "kw" and t.value == "NULL":
            self.advance()
            return ("lit", None)
        if t.kind == "op" and t.value == "(":
            self.advance()
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "id":
            self.advance()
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
                col = self.ident()
                return ("col", t.value, col, f"{t.value}.{col}")
            return ("col", None, t.value, t.value)
        raise self.error(t)


def parse_script(sql):
    return Parser(sql).parse_script()


def parse_one(sql):
    return Parser(sql).parse_one()
