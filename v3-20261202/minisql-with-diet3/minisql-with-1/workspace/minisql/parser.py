"""Recursive-descent parser producing statement namespaces and expression tuples.

Expression nodes are tuples whose first item is a tag:
  ('lit', v) ('col', qualifier, name, text) ('idx', i, name) ('neg', e) ('pos', e) ('not', e)
  ('bin', op, a, b) ('and', a, b) ('or', a, b) ('isnull', e, negated)
  ('in', e, items, negated) ('between', e, lo, hi, negated) ('like', e, pattern, negated)
  ('func', name, args, star)
"""
from types import SimpleNamespace as NS

from .lexer import tokenize, error_at

AGGREGATES = frozenset(("COUNT", "SUM", "AVG", "MIN", "MAX"))
_COMPARE = ("=", "<>", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.i = 0
        self.aggs = 0  # number of aggregate calls parsed so far

    # -- token helpers
    @property
    def tok(self):
        return self.toks[self.i]

    def error(self, tok=None, expected=None):
        tok = tok or self.tok
        if tok.kind == "eof":
            what = "unexpected end of input"
        else:
            what = f"unexpected {self.text[tok.start:tok.end]!r}"
        if expected:
            what += f", expected {expected}"
        return error_at(self.text, tok.start, what)

    def advance(self):
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def at_kw(self, *names):
        t = self.tok
        return t.kind == "kw" and t.value in names

    def at_op(self, *ops):
        t = self.tok
        return t.kind == "op" and t.value in ops

    def accept_kw(self, name):
        if self.at_kw(name):
            self.advance()
            return True
        return False

    def accept_op(self, op):
        if self.at_op(op):
            self.advance()
            return True
        return False

    def expect_kw(self, name):
        if not self.accept_kw(name):
            raise self.error(expected=name)

    def expect_op(self, op):
        if not self.accept_op(op):
            raise self.error(expected=repr(op))

    def ident(self):
        if self.tok.kind != "id":
            raise self.error(expected="identifier")
        return self.advance().value

    # -- scripts
    def parse_one(self):
        """Exactly one statement, optionally followed by ';'."""
        self.skip_semicolons()
        if self.tok.kind == "eof":
            raise self.error(expected="statement")
        stmt = self.statement()
        self.accept_op(";")
        if self.tok.kind != "eof":
            raise self.error()
        return stmt

    def parse_script(self):
        stmts = []
        while True:
            self.skip_semicolons()
            if self.tok.kind == "eof":
                return stmts
            stmts.append(self.statement())
            if self.tok.kind != "eof" and not self.at_op(";"):
                raise self.error()

    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    # -- statements
    def statement(self):
        t = self.tok
        handler = {
            "SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
            "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
            "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn,
        }.get(t.value) if t.kind == "kw" else None
        if handler is None:
            raise self.error(expected="statement")
        self.advance()
        return handler(t.value)

    def txn(self, kind):
        self.accept_kw("TRANSACTION")
        return NS(kind=kind.lower())

    def create(self, _):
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
        return NS(kind="create", name=name, columns=cols, if_not_exists=if_not_exists)

    def column_def(self):
        name = self.ident()
        if not self.at_kw("INTEGER", "REAL", "TEXT"):
            raise self.error(expected="column type")
        col = NS(name=name, type=self.advance().value, pk=False, not_null=False,
                 unique=False, default=None)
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
            else:
                return col

    def default_literal(self):
        if self.tok.kind == "str":
            return self.advance().value
        if self.accept_kw("NULL"):
            return None
        sign = 1
        if self.at_op("+", "-"):
            sign = -1 if self.advance().value == "-" else 1
        if self.tok.kind in ("int", "real"):
            return sign * self.advance().value
        raise self.error(expected="literal")

    def drop(self, _):
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return NS(kind="drop", name=self.ident(), if_exists=if_exists)

    def insert(self, _):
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
        return NS(kind="insert", name=name, columns=cols, rows=rows)

    def value_row(self):
        self.expect_op("(")
        row = [self.expr()]
        while self.accept_op(","):
            row.append(self.expr())
        self.expect_op(")")
        return row

    def update(self, _):
        name = self.ident()
        self.expect_kw("SET")
        sets = [self.assignment()]
        while self.accept_op(","):
            sets.append(self.assignment())
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="update", name=name, sets=sets, where=where)

    def assignment(self):
        name = self.ident()
        self.expect_op("=")
        return name, self.expr()

    def delete(self, _):
        self.expect_kw("FROM")
        name = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="delete", name=name, where=where)

    # -- SELECT
    def select(self, _):
        st = NS(kind="select", distinct=self.accept_kw("DISTINCT"), items=[], source=None,
                joins=[], where=None, group=[], having=None, having_agg=False, order=[],
                limit=None, offset=None)
        st.items.append(self.select_item())
        while self.accept_op(","):
            st.items.append(self.select_item())
        if self.accept_kw("FROM"):
            st.source = self.table_ref()
            while True:
                left = False
                if self.at_kw("INNER"):
                    self.advance()
                elif self.at_kw("LEFT"):
                    self.advance()
                    self.accept_kw("OUTER")
                    left = True
                elif not self.at_kw("JOIN"):
                    break
                self.expect_kw("JOIN")
                ref = self.table_ref()
                self.expect_kw("ON")
                st.joins.append(NS(ref=ref, left=left, on=self.expr()))
        if self.accept_kw("WHERE"):
            st.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            st.group = [self.expr()]
            while self.accept_op(","):
                st.group.append(self.expr())
        if self.accept_kw("HAVING"):
            before = self.aggs
            st.having = self.expr()
            st.having_agg = self.aggs != before
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            st.order = [self.order_item()]
            while self.accept_op(","):
                st.order.append(self.order_item())
        if self.accept_kw("LIMIT"):
            st.limit = self.int_literal()
            if self.accept_kw("OFFSET"):
                st.offset = self.int_literal()
        return st

    def int_literal(self):
        if self.tok.kind != "int":
            raise self.error(expected="integer")
        return self.advance().value

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.advance().value
        return NS(name=name, alias=alias)

    def spanned_expr(self):
        """Parse an expression; return (node, source_text, is_plain_column, has_aggregate)."""
        first, aggs = self.i, self.aggs
        node = self.expr()
        text = self.text[self.toks[first].start:self.toks[self.i - 1].end]
        plain = node[0] == "col" and self.toks[first].kind != "op"
        return node, text, plain, self.aggs != aggs

    def select_item(self):
        if self.accept_op("*"):
            return NS(star=True, qualifier=None)
        t1, t2 = self.toks[self.i + 1], self.toks[min(self.i + 2, len(self.toks) - 1)]
        if (self.tok.kind == "id" and t1.kind == "op" and t1.value == "."
                and t2.kind == "op" and t2.value == "*"):
            q = self.advance().value
            self.i += 2
            return NS(star=True, qualifier=q)
        node, text, plain, has_agg = self.spanned_expr()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.tok.kind == "id":
            alias = self.advance().value
        return NS(star=False, node=node, text=text, plain=plain, alias=alias, has_agg=has_agg)

    def order_item(self):
        first = self.i
        node, _, _, has_agg = self.spanned_expr()
        bare = node[0] == "col" and node[1] is None and self.i - first == 1
        desc = False
        if self.accept_kw("DESC"):
            desc = True
        else:
            self.accept_kw("ASC")
        return NS(node=node, desc=desc, bare=bare, has_agg=has_agg)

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
            if self.at_op(*_COMPARE):
                op = self.advance().value
                left = ("bin", op, left, self.concat())
                continue
            if self.accept_kw("IS"):
                neg = self.accept_kw("NOT")
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
                continue
            neg = False
            nxt = self.toks[self.i + 1] if self.tok.kind != "eof" else self.tok
            if self.at_kw("NOT") and nxt.kind == "kw" and nxt.value in ("IN", "BETWEEN", "LIKE"):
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
        while self.accept_op("||"):
            left = ("bin", "||", left, self.additive())
        return left

    def additive(self):
        left = self.term()
        while self.at_op("+", "-"):
            op = self.advance().value
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.at_op("*", "/", "%"):
            op = self.advance().value
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.at_op("-", "+"):
            op = self.advance().value
            return ("neg" if op == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        if t.kind in ("int", "real", "str"):
            self.advance()
            return ("lit", t.value)
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "id":
            self.advance()
            if self.at_op("("):
                return self.call(t.value)
            if self.accept_op("."):
                name = self.ident()
                return ("col", t.value, name, f"{t.value}.{name}")
            return ("col", None, t.value, t.value)
        raise self.error(expected="expression")

    def call(self, name):
        self.expect_op("(")
        args, star = [], False
        if self.accept_op("*"):
            star = True
        elif not self.at_op(")"):
            args.append(self.expr())
            while self.accept_op(","):
                args.append(self.expr())
        self.expect_op(")")
        if name.upper() in AGGREGATES:
            self.aggs += 1
        return ("func", name, args, star)


def parse_one(text):
    return Parser(text).parse_one()


def parse_script(text):
    return Parser(text).parse_script()
