"""Recursive-descent parser producing tuple-based ASTs.

Expression nodes::

    ('lit', v) ('col', qual, name) ('neg', e) ('pos', e) ('bin', op, l, r)
    ('and', l, r) ('or', l, r) ('not', e) ('isnull', e, negated)
    ('in', e, items, negated) ('between', e, lo, hi, negated)
    ('like', e, pattern, negated) ('func', name, args, star)

Statements are dicts with a ``type`` key.
"""

from .errors import SQLError
from .lexer import error_at, tokenize

_COMPARE = {"=": "=", "<>": "<>", "!=": "<>", "<": "<", "<=": "<=", ">": ">", ">=": ">="}


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0

    # -- token helpers -------------------------------------------------
    @property
    def tok(self):
        return self.toks[self.i]

    def peek(self, k=1):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def advance(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def fail(self, tok=None, what=None):
        tok = tok or self.tok
        if tok.kind == "eof":
            msg = "unexpected end of input"
        else:
            msg = "unexpected %s" % (self.text[tok.start:tok.end])
        if what:
            msg += ", expected " + what
        return error_at(self.text, tok.start, msg)

    def is_kw(self, *names):
        return self.tok.kind == "kw" and self.tok.value in names

    def is_op(self, *ops):
        return self.tok.kind == "op" and self.tok.value in ops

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
        if not self.is_kw(name):
            raise self.fail(what=name)
        return self.advance()

    def expect_op(self, op):
        if not self.is_op(op):
            raise self.fail(what=repr(op))
        return self.advance()

    def ident(self):
        if self.tok.kind != "id":
            raise self.fail(what="identifier")
        return self.advance().value

    # -- script level --------------------------------------------------
    def skip_semis(self):
        while self.accept_op(";"):
            pass

    def parse_script(self):
        stmts = []
        self.skip_semis()
        while self.tok.kind != "eof":
            stmts.append(self.statement())
            if self.tok.kind != "eof" and not self.is_op(";"):
                raise self.fail()
            self.skip_semis()
        return stmts

    def parse_single(self):
        self.skip_semis()
        if self.tok.kind == "eof":
            raise self.fail()
        stmt = self.statement()
        self.accept_op(";")
        if self.tok.kind != "eof":
            raise self.fail()
        return stmt

    # -- statements ----------------------------------------------------
    def statement(self):
        t = self.tok
        if t.kind == "kw":
            m = getattr(self, "st_" + t.value.lower(), None)
            if m is not None:
                self.advance()
                return m()
        raise self.fail(what="statement")

    def st_begin(self):
        self.accept_kw("TRANSACTION")
        return {"type": "begin"}

    def st_commit(self):
        self.accept_kw("TRANSACTION")
        return {"type": "commit"}

    def st_rollback(self):
        self.accept_kw("TRANSACTION")
        return {"type": "rollback"}

    def st_drop(self):
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return {"type": "drop", "name": self.ident(), "if_exists": if_exists}

    def st_create(self):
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
        return {"type": "create", "name": name, "columns": cols, "if_not_exists": if_not_exists}

    def column_def(self):
        col = {"name": self.ident(), "primary_key": False, "not_null": False,
               "unique": False, "default": None, "has_default": False}
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            raise self.fail(what="column type")
        col["type"] = self.advance().value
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
                col["has_default"] = True
            else:
                return col

    def default_literal(self):
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.advance().value == "-" else 1
            if self.tok.kind not in ("int", "real"):
                raise self.fail(what="number")
            return sign * self.advance().value
        if self.tok.kind in ("int", "real", "str"):
            return self.advance().value
        if self.accept_kw("NULL"):
            return None
        raise self.fail(what="literal")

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
        return {"type": "insert", "table": table, "columns": cols, "rows": rows}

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
            col = self.ident()
            self.expect_op("=")
            sets.append((col, self.expr()))
            if not self.accept_op(","):
                break
        where = self.expr() if self.accept_kw("WHERE") else None
        return {"type": "update", "table": table, "sets": sets, "where": where}

    def st_delete(self):
        self.expect_kw("FROM")
        table = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return {"type": "delete", "table": table, "where": where}

    def st_select(self):
        distinct = self.accept_kw("DISTINCT")
        items = [self.select_item()]
        while self.accept_op(","):
            items.append(self.select_item())
        sources, joins = [], []
        if self.accept_kw("FROM"):
            sources.append(self.table_ref())
            while True:
                kind = None
                if self.accept_kw("JOIN"):
                    kind = "inner"
                elif self.is_kw("INNER"):
                    self.advance()
                    self.expect_kw("JOIN")
                    kind = "inner"
                elif self.is_kw("LEFT"):
                    self.advance()
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    kind = "left"
                else:
                    break
                ref = self.table_ref()
                self.expect_kw("ON")
                joins.append((kind, self.expr()))
                sources.append(ref)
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
            limit = self.uint()
            if self.accept_kw("OFFSET"):
                offset = self.uint()
        return {"type": "select", "distinct": distinct, "items": items, "sources": sources,
                "joins": joins, "where": where, "group": group, "having": having,
                "order": order, "limit": limit, "offset": offset}

    def uint(self):
        if self.tok.kind != "int":
            raise self.fail(what="integer")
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
        """Returns ('star', None), ('star', qualifier) or ('expr', node, alias, text)."""
        if self.is_op("*"):
            self.advance()
            return ("star", None)
        if self.tok.kind == "id" and self.peek().kind == "op" and self.peek().value == "." \
                and self.peek(2).kind == "op" and self.peek(2).value == "*":
            q = self.advance().value
            self.advance()
            self.advance()
            return ("star", q)
        first = self.i
        node = self.expr()
        text = self.text[self.toks[first].start:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.advance().value
        return ("expr", node, alias, text)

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
            t = self.tok
            if t.kind == "op" and t.value in _COMPARE:
                self.advance()
                left = ("bin", _COMPARE[t.value], left, self.concat())
                continue
            if self.is_kw("IS"):
                self.advance()
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
                continue
            neg = False
            if self.is_kw("NOT") and self.peek().kind == "kw" and self.peek().value in ("IN", "BETWEEN", "LIKE"):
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
        while self.is_op("||"):
            self.advance()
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
            return ("neg" if op == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        if t.kind in ("int", "real", "str"):
            self.advance()
            return ("lit", t.value)
        if t.kind == "kw" and t.value == "NULL":
            self.advance()
            return ("lit", None)
        if t.kind == "id":
            self.advance()
            if self.is_op("("):
                self.advance()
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
            if self.is_op("."):
                self.advance()
                return ("col", t.value, self.ident())
            return ("col", None, t.value)
        if t.kind == "op" and t.value == "(":
            self.advance()
            e = self.expr()
            self.expect_op(")")
            return e
        raise self.fail(what="expression")


def parse_one(text):
    return Parser(text).parse_single()


def parse_all(text):
    return Parser(text).parse_script()
