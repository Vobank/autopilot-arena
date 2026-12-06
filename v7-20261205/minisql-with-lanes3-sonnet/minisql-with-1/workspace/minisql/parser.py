"""Recursive-descent parser producing plain tuples / SimpleNamespace statements.

Expression nodes:
  ('lit', v) ('col', qualifier, name) ('un', op, e) ('bin', op, l, r) ('not', e)
  ('isnull', e, neg) ('in', e, items, neg) ('between', e, lo, hi, neg) ('like', e, pat, neg)
  ('func', written_name, args, star)
"""
from types import SimpleNamespace as NS

from .errors import SQLError
from .lexer import tokenize

_CMP = ("=", "<>", "<", "<=", ">", ">=")


def parse_script(text):
    """Parse every statement in ``text``."""
    p = _Parser(text)
    out = []
    while True:
        p.skip_semis()
        if p.tok[0] == "eof":
            return out
        out.append(p.statement())
        if not p.is_op(";") and p.tok[0] != "eof":
            p.fail()


def parse_one(text):
    """Parse exactly one statement (optionally followed by ';')."""
    p = _Parser(text)
    p.skip_semis()
    if p.tok[0] == "eof":
        p.fail()
    stmt = p.statement()
    p.skip_semis()
    if p.tok[0] != "eof":
        p.fail()
    return stmt


class _Parser:
    def __init__(self, text):
        self.text = text
        self.toks, self.locate = tokenize(text)
        self.i = 0
        self.prev_end = 0

    @property
    def tok(self):
        return self.toks[self.i]

    def peek(self, k=1):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.i]
        if t[0] != "eof":
            self.i += 1
            self.prev_end = t[3]
        return t

    def fail(self, tok=None):
        tok = tok or self.tok
        what = "end of input" if tok[0] == "eof" else repr(self.text[tok[2]:tok[3]])
        raise SQLError(f"unexpected {what}", *self.locate(tok[2]))

    def is_kw(self, *names, tok=None):
        t = tok or self.tok
        return t[0] == "kw" and t[1] in names

    def is_op(self, *ops, tok=None):
        t = tok or self.tok
        return t[0] == "op" and t[1] in ops

    def accept_kw(self, *names):
        if self.is_kw(*names):
            return self.next()[1]
        return None

    def accept_op(self, *ops):
        if self.is_op(*ops):
            return self.next()[1]
        return None

    def expect_kw(self, name):
        if not self.accept_kw(name):
            self.fail()

    def expect_op(self, op):
        if not self.accept_op(op):
            self.fail()

    def ident(self):
        if self.tok[0] != "id":
            self.fail()
        return self.next()[1]

    def skip_semis(self):
        while self.accept_op(";"):
            pass

    # ---- statements ----
    def statement(self):
        t = self.tok
        if t[0] == "kw":
            m = getattr(self, "st_" + t[1].lower(), None)
            if m:
                self.next()
                return m()
        self.fail()

    def st_begin(self):
        self.accept_kw("TRANSACTION")
        return NS(kind="begin")

    def st_commit(self):
        self.accept_kw("TRANSACTION")
        return NS(kind="commit")

    def st_rollback(self):
        self.accept_kw("TRANSACTION")
        return NS(kind="rollback")

    def st_drop(self):
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return NS(kind="drop", name=self.ident(), if_exists=if_exists)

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
        return NS(kind="create", name=name, if_not_exists=not_exists, columns=cols)

    def coldef(self):
        name = self.ident()
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            self.fail()
        col = NS(name=name, type=self.next()[1], pk=False, not_null=False, unique=False,
                 default=None, has_default=False)
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                col.pk = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                col.not_null = True
            elif self.accept_kw("UNIQUE"):
                col.unique = True
            elif self.accept_kw("DEFAULT"):
                col.default = self.default_literal()
                col.has_default = True
            else:
                return col

    def default_literal(self):
        t = self.tok
        if t[0] == "str":
            self.next()
            return t[1]
        if self.accept_kw("NULL"):
            return None
        sign = self.accept_op("+", "-")
        t = self.tok
        if t[0] in ("int", "real"):
            self.next()
            return -t[1] if sign == "-" else t[1]
        self.fail()

    def st_insert(self):
        self.expect_kw("INTO")
        name = self.ident()
        cols = None
        if self.accept_op("("):
            cols = [(self.tok[2], self.ident())]
            while self.accept_op(","):
                cols.append((self.tok[2], self.ident()))
            self.expect_op(")")
            cols = [c[1] for c in cols]
        self.expect_kw("VALUES")
        rows = [self.value_row()]
        while self.accept_op(","):
            rows.append(self.value_row())
        return NS(kind="insert", name=name, columns=cols, rows=rows)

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
        return NS(kind="update", name=name, sets=sets, where=where)

    def st_delete(self):
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="delete", name=name, where=where)

    def st_select(self):
        s = NS(kind="select", distinct=bool(self.accept_kw("DISTINCT")), items=[], refs=[],
               joins=[], where=None, group=[], having=None, order=[], limit=None, offset=None)
        s.items.append(self.select_item())
        while self.accept_op(","):
            s.items.append(self.select_item())
        if self.accept_kw("FROM"):
            s.refs.append(self.table_ref())
            while True:
                if self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    kind = "left"
                elif self.accept_kw("INNER"):
                    kind = "inner"
                else:
                    kind = "inner"
                    if not self.is_kw("JOIN"):
                        break
                self.expect_kw("JOIN")
                s.refs.append(self.table_ref())
                self.expect_kw("ON")
                s.joins.append((kind, self.expr()))
        if self.accept_kw("WHERE"):
            s.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            s.group.append(self.expr())
            while self.accept_op(","):
                s.group.append(self.expr())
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
                s.order.append((e, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            s.limit = self.uint()
            if self.accept_kw("OFFSET"):
                s.offset = self.uint()
        return s

    def uint(self):
        if self.tok[0] != "int":
            self.fail()
        return self.next()[1]

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok[0] == "id":
            alias = self.next()[1]
        return (name, alias)

    def select_item(self):
        if self.accept_op("*"):
            return NS(star=True, qualifier=None)
        if self.tok[0] == "id" and self.is_op(".", tok=self.peek()) and \
                self.is_op("*", tok=self.peek(2)):
            q = self.next()[1]
            self.next()
            self.next()
            return NS(star=True, qualifier=q)
        start = self.tok[2]
        parens = self.is_op("(")
        e = self.expr()
        if parens and e[0] == "col":
            e = ("paren", e)
        text = self.text[start:self.prev_end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok[0] == "id":
            alias = self.next()[1]
        return NS(star=False, expr=e, alias=alias, text=text)

    # ---- expressions ----
    def expr(self):
        left = self.and_()
        while self.accept_kw("OR"):
            left = ("bin", "OR", left, self.and_())
        return left

    def and_(self):
        left = self.not_()
        while self.accept_kw("AND"):
            left = ("bin", "AND", left, self.not_())
        return left

    def not_(self):
        if self.accept_kw("NOT"):
            return ("not", self.not_())
        return self.cmp()

    def cmp(self):
        left = self.concat()
        while True:
            if self.is_op(*_CMP):
                op = self.next()[1]
                left = ("bin", op, left, self.concat())
            elif self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            else:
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
        left = self.add()
        while self.accept_op("||"):
            left = ("bin", "||", left, self.add())
        return left

    def add(self):
        left = self.mul()
        while self.is_op("+", "-"):
            op = self.next()[1]
            left = ("bin", op, left, self.mul())
        return left

    def mul(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.next()[1]
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-", "+"):
            op = self.next()[1]
            return ("un", op, self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        k = t[0]
        if k in ("int", "real", "str"):
            self.next()
            return ("lit", t[1])
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if k == "id":
            self.next()
            if self.accept_op("("):
                if self.accept_op("*"):
                    self.expect_op(")")
                    return ("func", t[1], [], True)
                args = []
                if not self.is_op(")"):
                    args.append(self.expr())
                    while self.accept_op(","):
                        args.append(self.expr())
                self.expect_op(")")
                return ("func", t[1], args, False)
            if self.accept_op("."):
                return ("col", t[1], self.ident())
            return ("col", None, t[1])
        self.fail()
