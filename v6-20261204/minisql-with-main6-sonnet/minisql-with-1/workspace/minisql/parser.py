"""Recursive-descent parser producing plain-tuple ASTs.

Expressions: ('lit', v) ('col', qualifier, name) ('un', op, e) ('bin', op, l, r)
('and'|'or', l, r) ('not', e) ('isnull', e, negated) ('in', e, items, negated)
('between', e, lo, hi, negated) ('like', e, pat, negated) ('func', NAME, args, star, written)
Statements are dicts with a 'type' key.
"""
from .errors import SQLError
from .lexer import tokenize

CMP_OPS = ("=", "<>", "!=", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0

    # -- token helpers
    @property
    def tok(self):
        return self.toks[self.i]

    def fail(self, tok=None, what=None):
        t = tok or self.tok
        found = "end of input" if t.kind == "eof" else repr(self.text[t.start:t.end])
        raise SQLError(f"syntax error near {found}" + (f", expected {what}" if what else ""), t.line, t.col)

    def is_kw(self, *names):
        t = self.tok
        return t.kind == "kw" and t.value in names

    def is_op(self, *ops):
        t = self.tok
        return t.kind == "op" and t.value in ops

    def accept_kw(self, name):
        if self.is_kw(name):
            self.i += 1
            return True
        return False

    def accept_op(self, op):
        if self.is_op(op):
            self.i += 1
            return True
        return False

    def kw(self, name):
        if not self.accept_kw(name):
            self.fail(what=name)

    def op(self, op):
        if not self.accept_op(op):
            self.fail(what=repr(op))

    def ident(self):
        t = self.tok
        if t.kind != "id":
            self.fail(what="identifier")
        self.i += 1
        return t.value

    def uint(self):
        t = self.tok
        if t.kind != "int":
            self.fail(what="integer")
        self.i += 1
        return t.value

    # -- scripts
    def parse_script(self, single):
        stmts = []
        separated = True
        while True:
            while self.accept_op(";"):
                separated = True
            if self.tok.kind == "eof":
                break
            if not separated:
                self.fail(what="';'")
            stmts.append(self.statement())
            separated = self.is_op(";")
            if single:
                while self.accept_op(";"):
                    pass
                if self.tok.kind != "eof":
                    self.fail()
                break
        if single and not stmts:
            self.fail()
        return stmts

    def statement(self):
        t = self.tok
        if t.kind == "kw":
            m = {"SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                 "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop}.get(t.value)
            if m:
                self.i += 1
                return m()
            if t.value in ("BEGIN", "COMMIT", "ROLLBACK"):
                self.i += 1
                self.accept_kw("TRANSACTION")
                return {"type": t.value.lower()}
        self.fail(what="statement")

    # -- DDL
    def if_clause(self, *words):
        for w in words:
            if not self.accept_kw(w):
                return False
        return True

    def create(self):
        self.kw("TABLE")
        if_not_exists = self.if_clause("IF", "NOT", "EXISTS")
        name = self.ident()
        self.op("(")
        cols = []
        while True:
            cols.append(self.column_def())
            if not self.accept_op(","):
                break
        self.op(")")
        return {"type": "create", "name": name, "if_not_exists": if_not_exists, "columns": cols}

    def column_def(self):
        name = self.ident()
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            self.fail(what="column type")
        col = {"name": name, "type": self.tok.value, "primary_key": False, "not_null": False,
               "unique": False, "default": None}
        self.i += 1
        while True:
            if self.accept_kw("PRIMARY"):
                self.kw("KEY")
                col["primary_key"] = True
            elif self.accept_kw("NOT"):
                self.kw("NULL")
                col["not_null"] = True
            elif self.accept_kw("UNIQUE"):
                col["unique"] = True
            elif self.accept_kw("DEFAULT"):
                col["default"] = self.default_literal()
            else:
                return col

    def default_literal(self):
        t = self.tok
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if t.value == "-" else 1
            self.i += 1
            t = self.tok
            if t.kind not in ("int", "real"):
                self.fail(what="number")
        if t.kind in ("int", "real"):
            self.i += 1
            return sign * t.value
        if t.kind == "str":
            self.i += 1
            return t.value
        if self.accept_kw("NULL"):
            return None
        self.fail(what="literal")

    def drop(self):
        self.kw("TABLE")
        if_exists = self.if_clause("IF", "EXISTS")
        return {"type": "drop", "name": self.ident(), "if_exists": if_exists}

    # -- DML
    def insert(self):
        self.kw("INTO")
        name = self.ident()
        cols = None
        if self.accept_op("("):
            cols = [self.ident()]
            while self.accept_op(","):
                cols.append(self.ident())
            self.op(")")
        self.kw("VALUES")
        rows = []
        while True:
            self.op("(")
            row = [self.expr()]
            while self.accept_op(","):
                row.append(self.expr())
            self.op(")")
            rows.append(row)
            if not self.accept_op(","):
                break
        return {"type": "insert", "table": name, "columns": cols, "rows": rows}

    def where(self):
        return self.expr() if self.accept_kw("WHERE") else None

    def update(self):
        name = self.ident()
        self.kw("SET")
        sets = []
        while True:
            c = self.ident()
            self.op("=")
            sets.append((c, self.expr()))
            if not self.accept_op(","):
                break
        return {"type": "update", "table": name, "sets": sets, "where": self.where()}

    def delete(self):
        self.kw("FROM")
        return {"type": "delete", "table": self.ident(), "where": self.where()}

    # -- SELECT
    def select(self):
        s = {"type": "select", "distinct": self.accept_kw("DISTINCT"), "items": [], "froms": [],
             "where": None, "group": [], "having": None, "order": [], "limit": None, "offset": None}
        while True:
            s["items"].append(self.select_item())
            if not self.accept_op(","):
                break
        if self.accept_kw("FROM"):
            s["froms"].append((None, *self.table_ref(), None))
            while True:
                kind = "inner"
                if self.accept_kw("LEFT"):
                    kind = "left"
                    self.accept_kw("OUTER")
                    self.kw("JOIN")
                elif self.accept_kw("INNER"):
                    self.kw("JOIN")
                elif not self.accept_kw("JOIN"):
                    break
                name, alias = self.table_ref()
                self.kw("ON")
                s["froms"].append((kind, name, alias, self.expr()))
        s["where"] = self.where()
        if self.accept_kw("GROUP"):
            self.kw("BY")
            s["group"] = self.expr_list()
        if self.accept_kw("HAVING"):
            s["having"] = self.expr()
        if self.accept_kw("ORDER"):
            self.kw("BY")
            while True:
                e = self.expr()
                desc = self.accept_kw("DESC")
                if not desc:
                    self.accept_kw("ASC")
                s["order"].append((e, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            s["limit"] = self.uint()
            if self.accept_kw("OFFSET"):
                s["offset"] = self.uint()
        return s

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
        elif self.tok.kind == "id":
            alias = self.ident()
        return name, alias

    def select_item(self):
        if self.accept_op("*"):
            return ("star", None)
        t = self.tok
        nxt, nxt2 = self.toks[self.i + 1], self.toks[self.i + 2] if self.i + 2 < len(self.toks) else None
        if t.kind == "id" and nxt.kind == "op" and nxt.value == "." and nxt2 and nxt2.kind == "op" and nxt2.value == "*":
            self.i += 3
            return ("star", t.value)
        first = self.i
        e = self.expr()
        text = self.text[self.toks[first].start:self.toks[self.i - 1].end]
        plain = e[0] == "col" and self.i - first in (1, 3)
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.ident()
        return ("expr", e, alias, text, plain)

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
            if self.is_op(*CMP_OPS):
                op = self.tok.value
                self.i += 1
                left = ("bin", "<>" if op == "!=" else op, left, self.concat())
                continue
            if self.accept_kw("IS"):
                neg = self.accept_kw("NOT")
                self.kw("NULL")
                left = ("isnull", left, neg)
                continue
            neg = False
            if self.is_kw("NOT") and self.toks[self.i + 1].kind == "kw" and \
                    self.toks[self.i + 1].value in ("IN", "BETWEEN", "LIKE"):
                self.i += 1
                neg = True
            if self.accept_kw("IN"):
                self.op("(")
                items = self.expr_list()
                self.op(")")
                left = ("in", left, items, neg)
            elif self.accept_kw("BETWEEN"):
                lo = self.concat()
                self.kw("AND")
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
            op = self.tok.value
            self.i += 1
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.tok.value
            self.i += 1
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-", "+"):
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
            self.op(")")
            return e
        if t.kind == "id":
            self.i += 1
            if self.accept_op("("):
                name = t.value
                if name.upper() == "COUNT" and self.accept_op("*"):
                    self.op(")")
                    return ("func", "COUNT", [], True, name)
                args = []
                if not self.is_op(")"):
                    args = self.expr_list()
                self.op(")")
                return ("func", name.upper(), args, False, name)
            if self.accept_op("."):
                return ("col", t.value, self.ident())
            return ("col", None, t.value)
        self.fail(what="expression")


def parse(text, single):
    """Parse ``text`` into a list of statements (exactly one if ``single``)."""
    return Parser(text).parse_script(single)
