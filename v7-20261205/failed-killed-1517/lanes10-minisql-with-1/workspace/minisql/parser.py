"""Recursive-descent parser producing statement dicts and expression tuples.

Expression nodes: ('lit', v) ('col', qual, name) ('neg', e) ('pos', e) ('bin', op, l, r)
('and', l, r) ('or', l, r) ('not', e) ('isnull', e, neg) ('in', e, items, neg)
('between', e, lo, hi, neg) ('like', e, pat, neg) ('func', name, args, star) ('paren', e)
"""
from .errors import SQLError
from .lexer import line_col, tokenize

CMP_OPS = ("=", "<>", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0

    # -- helpers -------------------------------------------------------
    @property
    def tok(self):
        return self.toks[self.i]

    def error(self, tok=None):
        t = tok or self.tok
        line, col = line_col(self.text, t.start)
        msg = "unexpected end of input" if t.kind == "EOF" else \
            f"unexpected token {self.text[t.start:t.end]!r}"
        raise SQLError(msg, line, col)

    def next(self):
        t = self.toks[self.i]
        if t.kind != "EOF":
            self.i += 1
        return t

    def at_kw(self, *names):
        t = self.tok
        return t.kind == "KW" and t.val in names

    def at_op(self, *ops):
        t = self.tok
        return t.kind == "OP" and t.val in ops

    def accept_kw(self, *names):
        if self.at_kw(*names):
            return self.next()

    def accept_op(self, *ops):
        if self.at_op(*ops):
            return self.next()

    def expect_kw(self, name):
        if not self.at_kw(name):
            self.error()
        return self.next()

    def expect_op(self, op):
        if not self.at_op(op):
            self.error()
        return self.next()

    def ident(self):
        if self.tok.kind != "ID":
            self.error()
        return self.next().val

    # -- statements ----------------------------------------------------
    def parse_single(self):
        while self.accept_op(";"):
            pass
        if self.tok.kind == "EOF":
            self.error()
        stmt = self.statement()
        self.accept_op(";")
        if self.tok.kind != "EOF":
            self.error()
        return stmt

    def parse_script(self):
        stmts = []
        while True:
            while self.accept_op(";"):
                pass
            if self.tok.kind == "EOF":
                return stmts
            stmts.append(self.statement())
            if not self.at_op(";") and self.tok.kind != "EOF":
                self.error()

    def statement(self):
        t = self.tok
        if t.kind == "KW":
            m = getattr(self, "st_" + t.val.lower(), None)
            if m:
                self.next()
                return m()
        self.error()

    def st_begin(self):
        self.accept_kw("TRANSACTION")
        return {"kind": "begin"}

    def st_commit(self):
        self.accept_kw("TRANSACTION")
        return {"kind": "commit"}

    def st_rollback(self):
        self.accept_kw("TRANSACTION")
        return {"kind": "rollback"}

    def st_drop(self):
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return {"kind": "drop", "name": self.ident(), "if_exists": if_exists}

    def st_create(self):
        self.expect_kw("TABLE")
        if_not = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            if_not = True
        name = self.ident()
        self.expect_op("(")
        cols = [self.coldef()]
        while self.accept_op(","):
            cols.append(self.coldef())
        self.expect_op(")")
        return {"kind": "create", "name": name, "if_not_exists": if_not, "cols": cols}

    def coldef(self):
        c = {"name": self.ident(), "pk": False, "not_null": False, "unique": False,
             "default": None}
        if not self.at_kw("INTEGER", "REAL", "TEXT"):
            self.error()
        c["type"] = self.next().val
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                c["pk"] = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                c["not_null"] = True
            elif self.accept_kw("UNIQUE"):
                c["unique"] = True
            elif self.accept_kw("DEFAULT"):
                c["default"] = self.default_literal()
            else:
                return c

    def default_literal(self):
        t = self.tok
        sign = 1
        if self.at_op("+", "-"):
            sign = -1 if self.next().val == "-" else 1
            t = self.tok
            if t.kind not in ("INT", "REAL"):
                self.error()
        if t.kind in ("INT", "REAL"):
            self.next()
            return sign * t.val
        if t.kind == "STR":
            self.next()
            return t.val
        if self.accept_kw("NULL"):
            return None
        self.error()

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
        return {"kind": "insert", "name": name, "cols": cols, "rows": rows}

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
        return {"kind": "update", "name": name, "sets": sets, "where": where}

    def st_delete(self):
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return {"kind": "delete", "name": name, "where": where}

    def st_select(self):
        st = {"kind": "select", "distinct": bool(self.accept_kw("DISTINCT"))}
        items = [self.select_item()]
        while self.accept_op(","):
            items.append(self.select_item())
        st["items"] = items
        st["tables"], st["joins"] = [], []
        if self.accept_kw("FROM"):
            st["tables"].append(self.table_ref())
            while True:
                left = False
                if self.accept_kw("INNER"):
                    self.expect_kw("JOIN")
                elif self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    left = True
                elif not self.accept_kw("JOIN"):
                    break
                ref = self.table_ref()
                self.expect_kw("ON")
                st["tables"].append(ref)
                st["joins"].append((left, self.expr()))
        st["where"] = self.expr() if self.accept_kw("WHERE") else None
        st["group"] = []
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            st["group"] = self.expr_list()
        st["having"] = self.expr() if self.accept_kw("HAVING") else None
        st["order"] = []
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                e = self.expr()
                desc = False
                if self.accept_kw("DESC"):
                    desc = True
                else:
                    self.accept_kw("ASC")
                st["order"].append((e, desc))
                if not self.accept_op(","):
                    break
        st["limit"] = st["offset"] = None
        if self.accept_kw("LIMIT"):
            st["limit"] = self.uint()
            if self.accept_kw("OFFSET"):
                st["offset"] = self.uint()
        return st

    def uint(self):
        if self.tok.kind != "INT":
            self.error()
        return self.next().val

    def expr_list(self):
        out = [self.expr()]
        while self.accept_op(","):
            out.append(self.expr())
        return out

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "ID":
            alias = self.next().val
        return (name, alias)

    def select_item(self):
        if self.accept_op("*"):
            return ("star", None)
        t = self.tok
        last = len(self.toks) - 1
        a, b = self.toks[min(self.i + 1, last)], self.toks[min(self.i + 2, last)]
        if (t.kind == "ID" and a.kind == "OP" and a.val == "."
                and b.kind == "OP" and b.val == "*"):
            self.i += 3
            return ("star", t.val)
        start = self.i
        e = self.expr()
        text = self.text[self.toks[start].start:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "ID":
            alias = self.next().val
        return ("expr", e, alias, text)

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
            if self.at_op(*CMP_OPS):
                op = self.next().val
                left = ("bin", op, left, self.concat())
            elif self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.at_kw("NOT", "IN", "BETWEEN", "LIKE"):
                neg = bool(self.accept_kw("NOT"))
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
            op = self.next().val
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.at_op("*", "/", "%"):
            op = self.next().val
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.at_op("-", "+"):
            op = self.next().val
            return ("neg" if op == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        if t.kind in ("INT", "REAL", "STR"):
            self.next()
            return ("lit", t.val)
        if t.kind == "KW" and t.val == "NULL":
            self.next()
            return ("lit", None)
        if t.kind == "ID":
            self.next()
            if self.accept_op("("):
                if self.accept_op("*"):
                    self.expect_op(")")
                    return ("func", t.val, [], True)
                args = []
                if not self.at_op(")"):
                    args = self.expr_list()
                self.expect_op(")")
                return ("func", t.val, args, False)
            if self.accept_op("."):
                return ("col", t.val, self.ident())
            return ("col", None, t.val)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return ("paren", e)
        self.error()


def parse_single(text):
    return Parser(text).parse_single()


def parse_script(text):
    return Parser(text).parse_script()
