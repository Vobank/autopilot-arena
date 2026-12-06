"""Recursive-descent parser producing plain tuple/dict ASTs.

Expression nodes (tuples, first element is the kind):
  ('lit', v) ('col', qualifier|None, name) ('colidx', i) ('neg', e) ('pos', e) ('not', e)
  ('bin', op, a, b) ('and', a, b) ('or', a, b) ('isnull', e, negated)
  ('in', e, [items], negated) ('between', e, lo, hi, negated) ('like', e, pat, negated)
  ('func', name, [args], star)
"""
from .errors import SQLError, position
from .lexer import tokenize

_CMP = ("=", "<>", "!=", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text, tokens=None):
        self.text = text
        self.toks = tokens if tokens is not None else tokenize(text)
        self.i = 0

    # -- token helpers ---------------------------------------------------
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def error(self, tok=None, message=None):
        tok = tok or self.peek()
        line, col = position(self.text, tok.start)
        if message is None:
            message = "unexpected end of input" if tok.kind == "eof" else "unexpected %r" % (
                self.text[tok.start:tok.end],)
        raise SQLError(message, line, col)

    def is_kw(self, *names, k=0):
        t = self.peek(k)
        return t.kind == "kw" and t.value in names

    def accept_kw(self, *names):
        if self.is_kw(*names):
            return self.next()
        return None

    def expect_kw(self, name):
        if not self.is_kw(name):
            self.error(message=None)
        return self.next()

    def is_op(self, op, k=0):
        t = self.peek(k)
        return t.kind == "op" and t.value == op

    def accept_op(self, op):
        if self.is_op(op):
            return self.next()
        return None

    def expect_op(self, op):
        if not self.is_op(op):
            self.error()
        return self.next()

    def ident(self):
        t = self.peek()
        if t.kind != "id":
            self.error()
        return self.next().value

    # -- scripts -----------------------------------------------------------
    def skip_semis(self):
        while self.accept_op(";"):
            pass

    def parse_script(self):
        stmts = []
        self.skip_semis()
        while self.peek().kind != "eof":
            stmts.append(self.statement())
            if self.peek().kind != "eof" and not self.is_op(";"):
                self.error()
            self.skip_semis()
        return stmts

    def parse_single(self):
        self.skip_semis()
        if self.peek().kind == "eof":
            self.error()
        stmt = self.statement()
        self.skip_semis()
        if self.peek().kind != "eof":
            self.error()
        return stmt

    # -- statements ----------------------------------------------------------
    def statement(self):
        t = self.peek()
        if t.kind == "kw":
            m = getattr(self, "st_" + t.value.lower(), None)
            if m:
                self.next()
                return m()
        self.error()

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
        not_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            not_exists = True
        name = self.ident()
        self.expect_op("(")
        cols = [self.coldef()]
        while self.accept_op(","):
            cols.append(self.coldef())
        self.expect_op(")")
        return ("create", name, not_exists, cols)

    def coldef(self):
        col = {"name": self.ident(), "pk": False, "not_null": False, "unique": False,
               "has_default": False, "default": None}
        t = self.peek()
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            self.error()
        col["type"] = self.next().value
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                col["pk"] = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                col["not_null"] = True
            elif self.accept_kw("UNIQUE"):
                col["unique"] = True
            elif self.accept_kw("DEFAULT"):
                col["has_default"] = True
                col["default"] = self.default_literal()
            else:
                return col

    def default_literal(self):
        t = self.peek()
        if t.kind == "str":
            return self.next().value
        if self.accept_kw("NULL"):
            return None
        sign = 1
        if self.is_op("+") or self.is_op("-"):
            sign = -1 if self.next().value == "-" else 1
        t = self.peek()
        if t.kind in ("int", "real"):
            self.next()
            return -t.value if sign < 0 else t.value
        self.error()

    def st_insert(self):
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
        vals = [self.expr()]
        while self.accept_op(","):
            vals.append(self.expr())
        self.expect_op(")")
        return vals

    def st_update(self):
        table = self.ident()
        self.expect_kw("SET")
        sets = []
        while True:
            name = self.ident()
            self.expect_op("=")
            sets.append((name, self.expr()))
            if not self.accept_op(","):
                break
        where = self.expr() if self.accept_kw("WHERE") else None
        return ("update", table, sets, where)

    def st_delete(self):
        self.expect_kw("FROM")
        table = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return ("delete", table, where)

    def st_select(self):
        q = {"distinct": False, "items": [], "from": None, "joins": [], "where": None,
             "group": [], "having": None, "order": [], "limit": None, "offset": None}
        if self.accept_kw("DISTINCT"):
            q["distinct"] = True
        q["items"].append(self.select_item())
        while self.accept_op(","):
            q["items"].append(self.select_item())
        if self.accept_kw("FROM"):
            q["from"] = self.table_ref()
            while True:
                kind = None
                if self.accept_kw("JOIN"):
                    kind = "inner"
                elif self.is_kw("INNER"):
                    self.next()
                    self.expect_kw("JOIN")
                    kind = "inner"
                elif self.is_kw("LEFT"):
                    self.next()
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    kind = "left"
                else:
                    break
                ref = self.table_ref()
                self.expect_kw("ON")
                q["joins"].append((kind, ref, self.expr()))
        if self.accept_kw("WHERE"):
            q["where"] = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            q["group"].append(self.expr())
            while self.accept_op(","):
                q["group"].append(self.expr())
        if self.accept_kw("HAVING"):
            q["having"] = self.expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                e = self.expr()
                desc = False
                if self.accept_kw("DESC"):
                    desc = True
                else:
                    self.accept_kw("ASC")
                q["order"].append((e, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            q["limit"] = self.uint()
            if self.accept_kw("OFFSET"):
                q["offset"] = self.uint()
        return ("select", q)

    def uint(self):
        if self.peek().kind != "int":
            self.error()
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
        if self.is_op("*"):
            self.next()
            return ("star",)
        if self.peek().kind == "id" and self.is_op(".", 1) and self.is_op("*", 2):
            q = self.next().value
            self.next()
            self.next()
            return ("qstar", q)
        first = self.i
        node = self.expr()
        text = self.text[self.toks[first].start:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return ("expr", node, alias, text)

    # -- expressions -----------------------------------------------------------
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
        return self.cmp_expr()

    def cmp_expr(self):
        left = self.concat()
        while True:
            t = self.peek()
            if t.kind == "op" and t.value in _CMP:
                self.next()
                op = "<>" if t.value == "!=" else t.value
                left = ("bin", op, left, self.concat())
                continue
            neg = False
            if self.is_kw("IS"):
                self.next()
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
                continue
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
        while self.is_op("||"):
            self.next()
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
        if self.is_op("-"):
            self.next()
            return ("neg", self.unary())
        if self.is_op("+"):
            self.next()
            return ("pos", self.unary())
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
