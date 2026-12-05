"""Recursive-descent parser producing plain dict/tuple statement trees."""
from .lexer import error_at, tokenize

_CMP = ("=", "<>", "!=", "<", "<=", ">", ">=")
_TYPES = ("INTEGER", "REAL", "TEXT")


class Parser:
    def __init__(self, src):
        self.src = src
        self.toks = tokenize(src)
        self.i = 0

    # -- token helpers -------------------------------------------------
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def fail(self, tok=None):
        tok = tok or self.peek()
        what = "end of input" if tok.kind == "eof" else repr(self.src[tok.start:tok.end])
        raise error_at(self.src, tok.start, f"syntax error near {what}")

    def is_kw(self, *names):
        t = self.peek()
        return t.kind == "kw" and t.val in names

    def is_op(self, *ops, k=0):
        t = self.peek(k)
        return t.kind == "op" and t.val in ops

    def accept_kw(self, name):
        if self.is_kw(name):
            return self.next()

    def accept_op(self, op):
        if self.is_op(op):
            return self.next()

    def expect_kw(self, name):
        return self.accept_kw(name) or self.fail()

    def expect_op(self, op):
        return self.accept_op(op) or self.fail()

    def ident(self):
        if self.peek().kind != "id":
            self.fail()
        return self.next().val

    # -- statements ----------------------------------------------------
    def parse(self, single):
        stmts = []
        while True:
            while self.accept_op(";"):
                pass
            if self.peek().kind == "eof":
                break
            if single and stmts:
                self.fail()
            stmts.append(self.statement())
            if not self.is_op(";") and self.peek().kind != "eof":
                self.fail()
        if single and not stmts:
            self.fail()
        return stmts

    def statement(self):
        t = self.peek()
        if t.kind == "kw":
            m = getattr(self, "st_" + t.val.lower(), None)
            if m:
                self.next()
                return m()
        self.fail()

    def _txn(self, kind):
        self.accept_kw("TRANSACTION")
        return {"type": kind}

    def st_begin(self):
        return self._txn("begin")

    def st_commit(self):
        return self._txn("commit")

    def st_rollback(self):
        return self._txn("rollback")

    def st_drop(self):
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return {"type": "drop", "name": self.ident(), "if_exists": if_exists}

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
        return {"type": "create", "name": name, "if_not_exists": not_exists, "columns": cols}

    def coldef(self):
        col = {"name": self.ident(), "pk": False, "not_null": False, "unique": False, "default": None}
        if not self.is_kw(*_TYPES):
            self.fail()
        col["type"] = self.next().val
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
                col["default"] = self.default_literal()
            else:
                return col

    def default_literal(self):
        t = self.peek()
        if t.kind == "str":
            return self.next().val
        if t.kind == "kw" and t.val == "NULL":
            self.next()
            return None
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.next().val == "-" else 1
        if self.peek().kind not in ("int", "real"):
            self.fail()
        return sign * self.next().val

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
        return {"type": "insert", "name": name, "columns": cols, "rows": rows}

    def value_row(self):
        self.expect_op("(")
        vals = self.expr_list()
        self.expect_op(")")
        return vals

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
        return {"type": "update", "name": name, "sets": sets, "where": where}

    def st_delete(self):
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return {"type": "delete", "name": name, "where": where}

    def st_select(self):
        st = {"type": "select", "distinct": bool(self.accept_kw("DISTINCT"))}
        items = [self.item()]
        while self.accept_op(","):
            items.append(self.item())
        st["items"] = items
        st["from"], st["joins"] = None, []
        if self.accept_kw("FROM"):
            st["from"] = self.table_ref()
            while True:
                if self.accept_kw("INNER"):
                    self.expect_kw("JOIN")
                    left = False
                elif self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    left = True
                elif self.accept_kw("JOIN"):
                    left = False
                else:
                    break
                ref = self.table_ref()
                self.expect_kw("ON")
                st["joins"].append({"ref": ref, "left": left, "on": self.expr()})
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
                desc = bool(self.accept_kw("DESC"))
                if not desc:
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
        if self.peek().kind != "int":
            self.fail()
        return self.next().val

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().val
        return (name, alias)

    def item(self):
        if self.accept_op("*"):
            return {"star": True, "qual": None}
        if self.peek().kind == "id" and self.is_op(".", k=1) and self.is_op("*", k=2):
            q = self.next().val
            self.next()
            self.next()
            return {"star": True, "qual": q}
        first = self.peek()
        e = self.expr()
        text = self.src[first.start:self.toks[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek().kind == "id":
            alias = self.next().val
        return {"star": False, "expr": e, "alias": alias, "text": text}

    # -- expressions ---------------------------------------------------
    def expr_list(self):
        out = [self.expr()]
        while self.accept_op(","):
            out.append(self.expr())
        return out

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
            if t.kind == "op" and t.val in _CMP:
                self.next()
                left = ("cmp", "<>" if t.val == "!=" else t.val, left, self.concat())
            elif self.is_kw("IS"):
                self.next()
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.is_kw("NOT", "IN", "BETWEEN", "LIKE"):
                neg = bool(self.accept_kw("NOT"))
                if not self.is_kw("IN", "BETWEEN", "LIKE"):
                    self.fail()
                kw = self.next().val
                if kw == "IN":
                    self.expect_op("(")
                    items = self.expr_list()
                    self.expect_op(")")
                    left = ("in", left, items, neg)
                elif kw == "BETWEEN":
                    lo = self.concat()
                    self.expect_kw("AND")
                    left = ("between", left, lo, self.concat(), neg)
                else:
                    left = ("like", left, self.concat(), neg)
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
            op = self.next().val
            left = ("arith", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.next().val
            left = ("arith", op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-", "+"):
            op = self.next().val
            return ("neg" if op == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.peek()
        if t.kind in ("int", "real", "str"):
            self.next()
            return ("lit", t.val)
        if t.kind == "kw" and t.val == "NULL":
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
                    args, star = [], True
                elif self.is_op(")"):
                    args, star = [], False
                else:
                    args, star = self.expr_list(), False
                self.expect_op(")")
                return ("func", t.val, args, star)
            if self.accept_op("."):
                return ("col", t.val, self.ident())
            return ("col", None, t.val)
        self.fail()


def parse(sql, single=False):
    """Parse ``sql`` into a list of statements (exactly one when ``single``)."""
    return Parser(sql).parse(single)
