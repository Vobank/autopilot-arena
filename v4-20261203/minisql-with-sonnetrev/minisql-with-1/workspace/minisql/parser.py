"""Recursive-descent parser producing plain tuple/dict ASTs.

Expression nodes (tuples, first element is the kind):
  ('lit', value) ('col', qualifier|None, name, written) ('un', op, e) ('not', e)
  ('bin', op, a, b) ('isnull', e, neg) ('in', e, items, neg)
  ('between', e, lo, hi, neg) ('like', e, pattern, neg) ('func', name, args, star)
Statements are dicts with a ``kind`` key.
"""

import sys

from .errors import SQLError
from .lexer import tokenize

sys.setrecursionlimit(max(sys.getrecursionlimit(), 20000))  # deeply nested expressions

_CMP_OPS = ("=", "<>", "!=", "<", "<=", ">", ">=")
_TYPES = ("INTEGER", "REAL", "TEXT")


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0

    # -- token helpers -------------------------------------------------
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        tok = self.toks[self.i]
        if tok.kind != "eof":
            self.i += 1
        return tok

    def error(self, tok=None, msg=None):
        tok = tok or self.peek()
        what = "end of input" if tok.kind == "eof" else repr(self.text[tok.start:tok.end])
        raise SQLError(msg or f"unexpected {what}", tok.line, tok.col)

    def is_kw(self, *names, k=0):
        t = self.peek(k)
        return t.kind == "kw" and t.value in names

    def is_op(self, *ops, k=0):
        t = self.peek(k)
        return t.kind == "op" and t.value in ops

    def accept_kw(self, name):
        if self.is_kw(name):
            return self.next()
        return None

    def accept_op(self, op):
        if self.is_op(op):
            return self.next()
        return None

    def expect_kw(self, name):
        if not self.is_kw(name):
            self.error(msg=f"expected {name}")
        return self.next()

    def expect_op(self, op):
        if not self.is_op(op):
            self.error(msg=f"expected '{op}'")
        return self.next()

    def ident(self):
        if self.peek().kind != "id":
            self.error(msg="expected identifier")
        return self.next().value

    # -- scripts -------------------------------------------------------
    def parse_script(self):
        stmts = []
        while True:
            while self.accept_op(";"):
                pass
            if self.peek().kind == "eof":
                return stmts
            stmts.append(self.statement())
            if not self.is_op(";") and self.peek().kind != "eof":
                self.error()

    def parse_single(self):
        while self.accept_op(";"):
            pass
        if self.peek().kind == "eof":
            self.error(msg="expected a statement")
        stmt = self.statement()
        self.accept_op(";")
        if self.peek().kind != "eof":
            self.error()
        return stmt

    # -- statements ----------------------------------------------------
    def statement(self):
        tok = self.peek()
        if tok.kind == "kw":
            m = getattr(self, "st_" + tok.value.lower(), None)
            if m:
                self.next()
                return m()
        self.error(msg="expected a statement")

    def _txn(self, kind):
        self.accept_kw("TRANSACTION")
        return {"kind": kind}

    def st_begin(self):
        return self._txn("begin")

    def st_commit(self):
        return self._txn("commit")

    def st_rollback(self):
        return self._txn("rollback")

    def if_exists(self):
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            return True
        return False

    def st_drop(self):
        self.expect_kw("TABLE")
        ie = self.if_exists()
        return {"kind": "drop", "name": self.ident(), "if_exists": ie}

    def st_create(self):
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
        return {"kind": "create", "name": name, "if_not_exists": ine, "columns": cols}

    def column_def(self):
        name = self.ident()
        if not self.is_kw(*_TYPES):
            self.error(msg="expected column type")
        col = {"name": name, "type": self.next().value, "primary_key": False,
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
        if self.accept_kw("NULL"):
            return None
        if self.is_op("+", "-"):
            sign = -1 if self.next().value == "-" else 1
            if self.peek().kind not in ("int", "real"):
                self.error(msg="expected number")
            return sign * self.next().value
        if self.peek().kind in ("int", "real", "str"):
            return self.next().value
        self.error(msg="expected literal")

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
        return {"kind": "insert", "table": table, "columns": cols, "rows": rows}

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
        return {"kind": "update", "table": table, "sets": sets, "where": where}

    def st_delete(self):
        self.expect_kw("FROM")
        table = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return {"kind": "delete", "table": table, "where": where}

    def st_select(self):
        distinct = bool(self.accept_kw("DISTINCT"))
        items = [self.select_item()]
        while self.accept_op(","):
            items.append(self.select_item())
        source, joins = None, []
        if self.accept_kw("FROM"):
            source = self.table_ref()
            while True:
                if self.accept_kw("JOIN"):
                    left = False
                elif self.accept_kw("INNER"):
                    self.expect_kw("JOIN")
                    left = False
                elif self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    left = True
                else:
                    break
                ref = self.table_ref()
                self.expect_kw("ON")
                joins.append({"left": left, "ref": ref, "on": self.expr()})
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
            limit = self.uint()
            if self.accept_kw("OFFSET"):
                offset = self.uint()
        return {"kind": "select", "distinct": distinct, "items": items, "from": source,
                "joins": joins, "where": where, "group": group, "having": having,
                "order": order, "limit": limit, "offset": offset}

    def uint(self):
        if self.peek().kind != "int":
            self.error(msg="expected integer")
        return self.next().value

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return {"name": name, "alias": alias}

    def select_item(self):
        if self.is_op("*"):
            self.next()
            return {"star": True, "qual": None}
        if self.peek().kind == "id" and self.is_op(".", k=1) and self.is_op("*", k=2):
            q = self.next().value
            self.next()
            self.next()
            return {"star": True, "qual": q}
        first = self.i
        e = self.expr()
        text = self.text[self.toks[first].start:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().value
        return {"star": False, "expr": e, "alias": alias, "text": text}

    # -- expressions ---------------------------------------------------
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
            if self.is_op(*_CMP_OPS):
                op = self.next().value
                left = ("bin", "<>" if op == "!=" else op, left, self.concat())
            elif self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.is_kw("NOT") and self.is_kw("IN", "BETWEEN", "LIKE", k=1):
                self.next()
                left = self.predicate(left, True)
            elif self.is_kw("IN", "BETWEEN", "LIKE"):
                left = self.predicate(left, False)
            else:
                return left

    def predicate(self, left, neg):
        kw = self.next().value
        if kw == "IN":
            self.expect_op("(")
            items = [self.expr()]
            while self.accept_op(","):
                items.append(self.expr())
            self.expect_op(")")
            return ("in", left, items, neg)
        if kw == "BETWEEN":
            lo = self.concat()
            self.expect_kw("AND")
            return ("between", left, lo, self.concat(), neg)
        return ("like", left, self.concat(), neg)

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
            return ("un", op, self.unary())
        return self.primary()

    def primary(self):
        tok = self.peek()
        if tok.kind in ("int", "real", "str"):
            self.next()
            return ("lit", tok.value)
        if tok.kind == "kw" and tok.value == "NULL":
            self.next()
            return ("lit", None)
        if tok.kind == "op" and tok.value == "(":
            self.next()
            e = self.expr()
            self.expect_op(")")
            return e
        if tok.kind == "id":
            self.next()
            if self.accept_op("("):
                if self.accept_op("*"):
                    self.expect_op(")")
                    return ("func", tok.value, [], True)
                args = []
                if not self.is_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("func", tok.value, args, False)
            if self.accept_op("."):
                col = self.ident()
                return ("col", tok.value, col, f"{tok.value}.{col}")
            return ("col", None, tok.value, tok.value)
        self.error()


def parse_single(text):
    """Parse exactly one statement (optionally followed by ``;``)."""
    return Parser(text).parse_single()


def parse_script(text):
    """Parse every statement of ``text``."""
    return Parser(text).parse_script()
