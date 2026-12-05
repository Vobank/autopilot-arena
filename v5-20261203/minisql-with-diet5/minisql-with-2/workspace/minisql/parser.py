"""Recursive-descent parser producing statement namespaces and expression tuples.

Expression nodes (tuples, first item is the tag):
  ('lit', value)  ('col', qualifier|None, name, written)  ('colidx', index, name)
  ('neg'|'pos'|'not', e)  ('arith', op, a, b)  ('concat', a, b)  ('cmp', op, a, b)
  ('and'|'or', a, b)  ('isnull', e, negated)  ('in', e, items, negated)
  ('between', e, lo, hi, negated)  ('like', e, pattern, negated)
  ('func', written_name, args, star)
"""
from types import SimpleNamespace as NS

from .errors import SQLError
from .lexer import Source, tokenize

_CMP_OPS = ("=", "<>", "!=", "<", "<=", ">", ">=")


class Parser:
    def __init__(self, src, tokens):
        self.src = src
        self.toks = tokens
        self.i = 0

    # -- token helpers -------------------------------------------------
    def peek(self, k=0):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self):
        tok = self.toks[self.i]
        if tok[0] != "eof":
            self.i += 1
        return tok

    def fail(self, tok=None, expected=None):
        tok = tok or self.peek()
        what = "end of input" if tok[0] == "eof" else repr(self.src.text[tok[2]:tok[3]])
        msg = f"unexpected {what}" + (f", expected {expected}" if expected else "")
        raise self.src.error(msg, tok[2])

    def is_kw(self, *names, k=0):
        t = self.peek(k)
        return t[0] == "kw" and t[1] in names

    def is_op(self, *ops, k=0):
        t = self.peek(k)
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
            self.fail(expected=name)

    def expect_op(self, op):
        if not self.accept_op(op):
            self.fail(expected=repr(op))

    def ident(self):
        if self.peek()[0] != "id":
            self.fail(expected="identifier")
        return self.next()[1]

    # -- statements ----------------------------------------------------
    def script(self, single):
        try:
            return self._script(single)
        except RecursionError:
            raise self.src.error("expression nested too deeply", self.peek()[2]) from None
        except SQLError:
            raise
        except ValueError:
            raise self.src.error("number too large", self.peek()[2]) from None

    def _script(self, single):
        stmts = []
        while True:
            while self.accept_op(";"):
                pass
            if self.peek()[0] == "eof":
                break
            if single and stmts:
                self.fail()
            stmts.append(self.statement())
            if not self.is_op(";") and self.peek()[0] != "eof":
                self.fail()
        if single and not stmts:
            self.fail(expected="statement")
        return stmts

    def statement(self):
        t = self.peek()
        if t[0] == "kw":
            handler = {
                "SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
                "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn,
            }.get(t[1])
            if handler:
                return handler()
        self.fail(expected="statement")

    def txn(self):
        kind = self.next()[1]
        self.accept_kw("TRANSACTION")
        return NS(kind=kind.lower())

    def create(self):
        self.next()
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
        col = NS(name=self.ident(), type=None, primary_key=False, not_null=False,
                 unique=False, default=None, has_default=False)
        if not self.is_kw("INTEGER", "REAL", "TEXT"):
            self.fail(expected="column type")
        col.type = self.next()[1]
        while True:
            if self.accept_kw("PRIMARY"):
                self.expect_kw("KEY")
                col.primary_key = True
            elif self.accept_kw("NOT"):
                self.expect_kw("NULL")
                col.not_null = True
            elif self.accept_kw("UNIQUE"):
                col.unique = True
            elif self.accept_kw("DEFAULT"):
                col.default = self.literal()
                col.has_default = True
            else:
                return col

    def literal(self):
        sign = self.accept_op("+", "-")
        t = self.peek()
        if t[0] in ("int", "real"):
            self.next()
            v = int(t[1]) if t[0] == "int" else float(t[1])
            return -v if sign == "-" else v
        if sign is None and t[0] == "str":
            self.next()
            return t[1]
        if sign is None and self.accept_kw("NULL"):
            return None
        self.fail(expected="literal")

    def drop(self):
        self.next()
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return NS(kind="drop", name=self.ident(), if_exists=if_exists)

    def insert(self):
        self.next()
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
        return NS(kind="insert", table=table, columns=cols, rows=rows)

    def value_row(self):
        self.expect_op("(")
        row = [self.expr()]
        while self.accept_op(","):
            row.append(self.expr())
        self.expect_op(")")
        return row

    def update(self):
        self.next()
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
        return NS(kind="update", table=table, sets=sets, where=where)

    def delete(self):
        self.next()
        self.expect_kw("FROM")
        table = self.ident()
        where = self.expr() if self.accept_kw("WHERE") else None
        return NS(kind="delete", table=table, where=where)

    def select(self):
        self.next()
        st = NS(kind="select", distinct=bool(self.accept_kw("DISTINCT")), items=[],
                tables=[], joins=[], where=None, group=[], having=None, order=[],
                limit=None, offset=None)
        st.items.append(self.select_item())
        while self.accept_op(","):
            st.items.append(self.select_item())
        if self.accept_kw("FROM"):
            st.tables.append(self.table_ref())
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
                st.tables.append(ref)
                st.joins.append((left, self.expr()))
        if self.accept_kw("WHERE"):
            st.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            st.group.append(self.expr())
            while self.accept_op(","):
                st.group.append(self.expr())
        if self.accept_kw("HAVING"):
            st.having = self.expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                e = self.expr()
                desc = self.accept_kw("ASC", "DESC") == "DESC"
                st.order.append((e, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            st.limit = self.uint()
            if self.accept_kw("OFFSET"):
                st.offset = self.uint()
        return st

    def uint(self):
        if self.peek()[0] != "int":
            self.fail(expected="integer")
        return int(self.next()[1])

    def table_ref(self):
        name = self.ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek()[0] == "id":
            alias = self.next()[1]
        return (name, alias)

    def select_item(self):
        if self.accept_op("*"):
            return NS(star=True, qualifier=None)
        if self.peek()[0] == "id" and self.is_op(".", k=1) and self.is_op("*", k=2):
            q = self.next()[1]
            self.i += 2
            return NS(star=True, qualifier=q)
        first = self.i
        node = self.expr()
        text = self.src.text[self.toks[first][2]:self.toks[self.i - 1][3]]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.peek()[0] == "id":
            alias = self.next()[1]
        return NS(star=False, node=node, alias=alias, text=text)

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
            if self.is_op(*_CMP_OPS):
                op = self.next()[1]
                left = ("cmp", "<>" if op == "!=" else op, left, self.concat())
            elif self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.is_kw("NOT", "IN", "BETWEEN", "LIKE"):
                neg = bool(self.accept_kw("NOT"))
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
                    self.fail(expected="IN, BETWEEN or LIKE")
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
            op = self.next()[1]
            left = ("arith", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.next()[1]
            left = ("arith", op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-", "+"):
            op = self.next()[1]
            return ("neg" if op == "-" else "pos", self.unary())
        return self.primary()

    def primary(self):
        t = self.peek()
        kind = t[0]
        if kind == "int":
            self.next()
            return ("lit", int(t[1]))
        if kind == "real":
            self.next()
            return ("lit", float(t[1]))
        if kind == "str":
            self.next()
            return ("lit", t[1])
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if kind == "id":
            self.next()
            if self.accept_op("("):
                return self.call(t[1])
            if self.accept_op("."):
                name = self.ident()
                return ("col", t[1], name, f"{t[1]}.{name}")
            return ("col", None, t[1], t[1])
        self.fail(expected="expression")

    def call(self, name):
        if self.accept_op("*"):
            self.expect_op(")")
            return ("func", name, [], True)
        args = []
        if not self.is_op(")"):
            args.append(self.expr())
            while self.accept_op(","):
                args.append(self.expr())
        self.expect_op(")")
        return ("func", name, args, False)


def parse_script(sql, single=False):
    """Parse ``sql`` fully; with ``single`` exactly one statement is allowed."""
    src = Source(sql)
    return Parser(src, tokenize(src)).script(single)
