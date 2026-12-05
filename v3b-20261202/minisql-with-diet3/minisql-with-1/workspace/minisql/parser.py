"""Recursive-descent parser producing plain tuples / dicts.

Expression nodes:
  ('lit', v) ('col', qual, name, written) ('func', NAME, args, star, written)
  ('un', op, e) ('bin', op, l, r) ('and', l, r) ('or', l, r) ('not', e)
  ('isnull', e, neg) ('in', e, items, neg) ('between', e, lo, hi, neg) ('like', e, pat, neg)
"""
from .errors import SQLError
from .lexer import tokenize

CMP_OPS = ("=", "<>", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, sql):
        self.sql = sql
        self.toks = tokenize(sql)
        self.pos = 0

    # -- token helpers ---------------------------------------------------
    @property
    def t(self):
        return self.toks[self.pos]

    def peek(self, k=1):
        return self.toks[min(self.pos + k, len(self.toks) - 1)]

    def fail(self, tok=None):
        tok = tok or self.t
        if tok.kind == "eof":
            raise SQLError("unexpected end of input", tok.line, tok.col)
        raise SQLError(f"unexpected token {tok.text!r}", tok.line, tok.col)

    def next(self):
        tok = self.t
        if tok.kind != "eof":
            self.pos += 1
        return tok

    def is_kw(self, *names, tok=None):
        tok = tok or self.t
        return tok.kind == "kw" and tok.value in names

    def is_op(self, *ops, tok=None):
        tok = tok or self.t
        return tok.kind == "op" and tok.value in ops

    def accept_kw(self, *names):
        if self.is_kw(*names):
            return self.next()
        return None

    def accept_op(self, *ops):
        if self.is_op(*ops):
            return self.next()
        return None

    def expect_kw(self, name):
        if not self.is_kw(name):
            self.fail()
        return self.next()

    def expect_op(self, op):
        if not self.is_op(op):
            self.fail()
        return self.next()

    def ident(self):
        if self.t.kind != "id":
            self.fail()
        return self.next()

    # -- statements ------------------------------------------------------
    def skip_semis(self):
        while self.is_op(";"):
            self.next()

    def parse_one(self):
        """Exactly one statement, optional single ';', then end of input."""
        self.skip_semis()
        if self.t.kind == "eof":
            self.fail()
        stmt = self.statement()
        self.accept_op(";")
        if self.t.kind != "eof":
            self.fail()
        return stmt

    def parse_script(self):
        stmts = []
        while True:
            self.skip_semis()
            if self.t.kind == "eof":
                return stmts
            stmts.append(self.statement())
            if not self.is_op(";") and self.t.kind != "eof":
                self.fail()

    def statement(self):
        t = self.t
        if t.kind == "kw":
            m = {"SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                 "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop}.get(t.value)
            if m:
                return m()
            if t.value in ("BEGIN", "COMMIT", "ROLLBACK"):
                self.next()
                self.accept_kw("TRANSACTION")
                return (t.value.lower(),)
        self.fail()

    def create(self):
        self.expect_kw("CREATE")
        self.expect_kw("TABLE")
        if_not = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            if_not = True
        name = self.ident().text
        self.expect_op("(")
        cols = []
        while True:
            cname = self.ident().text
            if not self.is_kw("INTEGER", "REAL", "TEXT"):
                self.fail()
            col = {"name": cname, "type": self.next().value, "pk": False, "not_null": False,
                   "unique": False, "default": None}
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
                    break
            cols.append(col)
            if not self.accept_op(","):
                break
        self.expect_op(")")
        return ("create", name, if_not, cols)

    def default_literal(self):
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.next().value == "-" else 1
            if self.t.kind not in ("int", "real"):
                self.fail()
        t = self.t
        if t.kind in ("int", "real"):
            self.next()
            return sign * t.value
        if t.kind == "str":
            self.next()
            return t.value
        if self.accept_kw("NULL"):
            return None
        self.fail()

    def drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return ("drop", self.ident().text, if_exists)

    def insert(self):
        self.expect_kw("INSERT")
        self.expect_kw("INTO")
        name = self.ident().text
        cols = None
        if self.accept_op("("):
            cols = [self.ident()]
            while self.accept_op(","):
                cols.append(self.ident())
            self.expect_op(")")
            cols = [(c.value, c.text) for c in cols]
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
        return ("insert", name, cols, rows)

    def update(self):
        self.expect_kw("UPDATE")
        name = self.ident().text
        self.expect_kw("SET")
        sets = []
        while True:
            c = self.ident()
            self.expect_op("=")
            sets.append(((c.value, c.text), self.expr()))
            if not self.accept_op(","):
                break
        where = self.expr() if self.accept_kw("WHERE") else None
        return ("update", name, sets, where)

    def delete(self):
        self.expect_kw("DELETE")
        self.expect_kw("FROM")
        name = self.ident().text
        where = self.expr() if self.accept_kw("WHERE") else None
        return ("delete", name, where)

    def select(self):
        self.expect_kw("SELECT")
        q = {"distinct": bool(self.accept_kw("DISTINCT")), "items": [], "from": [],
             "where": None, "group": [], "having": None, "order": [], "limit": None,
             "offset": None}
        while True:
            q["items"].append(self.select_item())
            if not self.accept_op(","):
                break
        if self.accept_kw("FROM"):
            q["from"].append(self.table_ref(None))
            while True:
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
                q["from"].append(self.table_ref(kind))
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
                start = self.pos
                node = self.expr()
                span = self.toks[start:self.pos]
                pos = ident = None
                if len(span) == 1 and span[0].kind == "int":
                    pos = span[0].value
                elif len(span) == 1 and span[0].kind == "id":
                    ident = span[0].value
                desc = False
                if self.accept_kw("DESC"):
                    desc = True
                else:
                    self.accept_kw("ASC")
                q["order"].append((node, pos, ident, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            if self.t.kind != "int":
                self.fail()
            q["limit"] = self.next().value
            if self.accept_kw("OFFSET"):
                if self.t.kind != "int":
                    self.fail()
                q["offset"] = self.next().value
        return ("select", q)

    def table_ref(self, kind):
        name = self.ident().text
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident().text
        elif self.t.kind == "id":
            alias = self.next().text
        on = None
        if kind is not None:
            self.expect_kw("ON")
            on = self.expr()
        return {"name": name, "alias": alias, "kind": kind, "on": on}

    def select_item(self):
        if self.is_op("*"):
            self.next()
            return ("star", None, "*")
        if self.t.kind == "id" and self.is_op(".", tok=self.peek()) and self.is_op("*", tok=self.peek(2)):
            q = self.next()
            self.next()
            self.next()
            return ("star", q.value, q.text)
        start = self.pos
        node = self.expr()
        span = self.toks[start:self.pos]
        text = self.sql[span[0].start:span[-1].end]
        plain = node[0] == "col" and (len(span) == 1 or (len(span) == 3 and span[1].value == "."))
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident().text
        elif self.t.kind == "id":
            alias = self.next().text
        return ("expr", node, alias, text, plain)

    # -- expressions -----------------------------------------------------
    def expr(self):
        node = self.and_expr()
        while self.accept_kw("OR"):
            node = ("or", node, self.and_expr())
        return node

    def and_expr(self):
        node = self.not_expr()
        while self.accept_kw("AND"):
            node = ("and", node, self.not_expr())
        return node

    def not_expr(self):
        if self.accept_kw("NOT"):
            return ("not", self.not_expr())
        return self.comparison()

    def comparison(self):
        node = self.concat()
        while True:
            t = self.t
            if t.kind == "op" and t.value in CMP_OPS:
                self.next()
                node = ("bin", t.value, node, self.concat())
                continue
            if self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                node = ("isnull", node, neg)
                continue
            neg = False
            if self.is_kw("NOT") and self.is_kw("IN", "BETWEEN", "LIKE", tok=self.peek()):
                self.next()
                neg = True
            if self.accept_kw("IN"):
                self.expect_op("(")
                items = [self.expr()]
                while self.accept_op(","):
                    items.append(self.expr())
                self.expect_op(")")
                node = ("in", node, items, neg)
            elif self.accept_kw("BETWEEN"):
                lo = self.concat()
                self.expect_kw("AND")
                node = ("between", node, lo, self.concat(), neg)
            elif self.accept_kw("LIKE"):
                node = ("like", node, self.concat(), neg)
            else:
                return node

    def concat(self):
        node = self.additive()
        while self.accept_op("||"):
            node = ("bin", "||", node, self.additive())
        return node

    def additive(self):
        node = self.term()
        while self.is_op("+", "-"):
            op = self.next().value
            node = ("bin", op, node, self.term())
        return node

    def term(self):
        node = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.next().value
            node = ("bin", op, node, self.unary())
        return node

    def unary(self):
        if self.is_op("-", "+"):
            op = self.next().value
            return ("un", op, self.unary())
        return self.primary()

    def primary(self):
        t = self.t
        if t.kind in ("int", "real", "str"):
            self.next()
            return ("lit", t.value)
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            node = self.expr()
            self.expect_op(")")
            return node
        if t.kind == "id":
            self.next()
            if self.accept_op("("):
                args, star = [], False
                if self.accept_op("*"):
                    star = True
                elif not self.is_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("func", t.value.upper(), args, star, t.text)
            if self.accept_op("."):
                c = self.ident()
                return ("col", t.value, c.value, f"{t.text}.{c.text}")
            return ("col", None, t.value, t.text)
        self.fail()


def _parse(sql, method):
    try:
        return getattr(Parser(sql), method)()
    except RecursionError:
        raise SQLError("expression nested too deeply", 1, 1) from None


def parse_one(sql):
    return _parse(sql, "parse_one")


def parse_script(sql):
    return _parse(sql, "parse_script")
