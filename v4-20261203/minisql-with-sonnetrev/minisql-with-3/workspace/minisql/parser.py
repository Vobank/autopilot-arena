"""Recursive-descent parser producing statement namespaces and expression tuples.

Expression nodes are tuples whose first item is the kind:
  ('lit', v) ('col', qualifier|None, name, source_text) ('un', op, e) ('bin', op, l, r)
  ('and', l, r) ('or', l, r) ('not', e) ('isnull', e, negated) ('in', e, [items], negated)
  ('between', e, lo, hi, negated) ('like', e, pattern, negated)
  ('func', written_name, [args], star)
"""
from types import SimpleNamespace as NS

from .lexer import error_at, tokenize

_CMP_OPS = {"=", "<>", "<", "<=", ">", ">="}
_TYPES = {"INTEGER": int, "REAL": float, "TEXT": str}


class Parser:
    def __init__(self, text):
        self.text = text
        self.toks = tokenize(text)
        self.pos = 0

    # -- token helpers -------------------------------------------------
    def peek(self, ahead=0):
        return self.toks[min(self.pos + ahead, len(self.toks) - 1)]

    def advance(self):
        tok = self.toks[self.pos]
        if tok.kind != "eof":
            self.pos += 1
        return tok

    def fail(self, tok=None, expected=None):
        tok = tok or self.peek()
        if tok.kind == "eof":
            msg = "unexpected end of input"
        else:
            msg = f"unexpected {self.text[tok.start:tok.end]!r}"
        if expected:
            msg += f", expected {expected}"
        return error_at(self.text, tok.start, msg)

    def is_kw(self, *names, ahead=0):
        t = self.peek(ahead)
        return t.kind == "kw" and t.value in names

    def is_op(self, *ops, ahead=0):
        t = self.peek(ahead)
        return t.kind == "op" and t.value in ops

    def accept_kw(self, *names):
        if self.is_kw(*names):
            return self.advance()
        return None

    def accept_op(self, *ops):
        if self.is_op(*ops):
            return self.advance()
        return None

    def expect_kw(self, name):
        if not self.is_kw(name):
            raise self.fail(expected=name)
        return self.advance()

    def expect_op(self, op):
        if not self.is_op(op):
            raise self.fail(expected=repr(op))
        return self.advance()

    def expect_ident(self):
        if self.peek().kind != "id":
            raise self.fail(expected="identifier")
        return self.advance().value

    # -- script / statements --------------------------------------------
    def parse_script(self, single=False):
        stmts = []
        while True:
            while self.accept_op(";"):
                pass
            if self.peek().kind == "eof":
                break
            if single and stmts:
                raise self.fail()
            stmts.append(self.parse_statement())
            if not self.is_op(";") and self.peek().kind != "eof":
                raise self.fail()
        if single and not stmts:
            raise self.fail()
        return stmts

    def parse_statement(self):
        tok = self.peek()
        if tok.kind == "kw":
            handler = {
                "SELECT": self.parse_select, "INSERT": self.parse_insert,
                "UPDATE": self.parse_update, "DELETE": self.parse_delete,
                "CREATE": self.parse_create, "DROP": self.parse_drop,
                "BEGIN": self.parse_txn, "COMMIT": self.parse_txn, "ROLLBACK": self.parse_txn,
            }.get(tok.value)
            if handler:
                return handler()
        raise self.fail(expected="a statement")

    def parse_txn(self):
        word = self.advance().value
        self.accept_kw("TRANSACTION")
        return NS(kind=word.lower())

    def parse_create(self):
        self.expect_kw("CREATE")
        self.expect_kw("TABLE")
        if_not_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            if_not_exists = True
        name = self.expect_ident()
        self.expect_op("(")
        cols = [self.parse_coldef()]
        while self.accept_op(","):
            cols.append(self.parse_coldef())
        self.expect_op(")")
        return NS(kind="create", name=name, columns=cols, if_not_exists=if_not_exists)

    def parse_coldef(self):
        col = NS(name=self.expect_ident(), type=None, primary_key=False, not_null=False,
                 unique=False, default=None)
        tok = self.peek()
        if tok.kind != "kw" or tok.value not in _TYPES:
            raise self.fail(expected="INTEGER, REAL or TEXT")
        col.type = _TYPES[self.advance().value]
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
                col.default = self.parse_default()
            else:
                return col

    def parse_default(self):
        tok = self.peek()
        if tok.kind == "str":
            return self.advance().value
        if self.accept_kw("NULL"):
            return None
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.advance().value == "-" else 1
        tok = self.peek()
        if tok.kind not in ("int", "real"):
            raise self.fail(expected="a literal")
        return sign * self.advance().value

    def parse_drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        if_exists = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            if_exists = True
        return NS(kind="drop", name=self.expect_ident(), if_exists=if_exists)

    def parse_insert(self):
        self.expect_kw("INSERT")
        self.expect_kw("INTO")
        name = self.expect_ident()
        cols = None
        if self.accept_op("("):
            cols = [self.expect_ident()]
            while self.accept_op(","):
                cols.append(self.expect_ident())
            self.expect_op(")")
        self.expect_kw("VALUES")
        rows = [self.parse_value_row()]
        while self.accept_op(","):
            rows.append(self.parse_value_row())
        return NS(kind="insert", name=name, columns=cols, rows=rows)

    def parse_value_row(self):
        self.expect_op("(")
        row = [self.parse_expr()]
        while self.accept_op(","):
            row.append(self.parse_expr())
        self.expect_op(")")
        return row

    def parse_update(self):
        self.expect_kw("UPDATE")
        name = self.expect_ident()
        self.expect_kw("SET")
        sets = []
        while True:
            col = self.expect_ident()
            self.expect_op("=")
            sets.append((col, self.parse_expr()))
            if not self.accept_op(","):
                break
        where = self.parse_expr() if self.accept_kw("WHERE") else None
        return NS(kind="update", name=name, sets=sets, where=where)

    def parse_delete(self):
        self.expect_kw("DELETE")
        self.expect_kw("FROM")
        name = self.expect_ident()
        where = self.parse_expr() if self.accept_kw("WHERE") else None
        return NS(kind="delete", name=name, where=where)

    # -- SELECT -----------------------------------------------------------
    def parse_select(self):
        self.expect_kw("SELECT")
        st = NS(kind="select", distinct=bool(self.accept_kw("DISTINCT")), items=[], sources=[],
                where=None, group=[], having=None, order=[], limit=None, offset=None)
        st.items.append(self.parse_item())
        while self.accept_op(","):
            st.items.append(self.parse_item())
        if self.accept_kw("FROM"):
            st.sources.append(self.parse_source("inner"))
            while True:
                if self.accept_kw("INNER"):
                    self.expect_kw("JOIN")
                    join = "inner"
                elif self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    self.expect_kw("JOIN")
                    join = "left"
                elif self.accept_kw("JOIN"):
                    join = "inner"
                else:
                    break
                src = self.parse_source(join)
                self.expect_kw("ON")
                src.on = self.parse_expr()
                st.sources.append(src)
        if self.accept_kw("WHERE"):
            st.where = self.parse_expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            st.group.append(self.parse_expr())
            while self.accept_op(","):
                st.group.append(self.parse_expr())
        if self.accept_kw("HAVING"):
            st.having = self.parse_expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                node = self.parse_expr()
                desc = False
                if self.accept_kw("DESC"):
                    desc = True
                else:
                    self.accept_kw("ASC")
                st.order.append((node, desc))
                if not self.accept_op(","):
                    break
        if self.accept_kw("LIMIT"):
            st.limit = self.parse_uint()
            if self.accept_kw("OFFSET"):
                st.offset = self.parse_uint()
        return st

    def parse_uint(self):
        if self.peek().kind != "int":
            raise self.fail(expected="an integer")
        return self.advance().value

    def parse_source(self, join):
        name = self.expect_ident()
        alias = None
        if self.accept_kw("AS"):
            alias = self.expect_ident()
        elif self.peek().kind == "id":
            alias = self.advance().value
        return NS(name=name, alias=alias, join=join, on=None)

    def parse_item(self):
        if self.accept_op("*"):
            return ("star", None)
        if self.peek().kind == "id" and self.is_op(".", ahead=1) and self.is_op("*", ahead=2):
            qual = self.advance().value
            self.advance()
            self.advance()
            return ("qstar", qual)
        first = self.peek()
        node = self.parse_expr()
        text = self.text[first.start:self.toks[self.pos - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.expect_ident()
        elif self.peek().kind == "id":
            alias = self.advance().value
        return ("expr", node, alias, text)

    # -- expressions ------------------------------------------------------
    def parse_expr(self):
        left = self.parse_and()
        while self.accept_kw("OR"):
            left = ("or", left, self.parse_and())
        return left

    def parse_and(self):
        left = self.parse_not()
        while self.accept_kw("AND"):
            left = ("and", left, self.parse_not())
        return left

    def parse_not(self):
        if self.accept_kw("NOT"):
            return ("not", self.parse_not())
        return self.parse_cmp()

    def parse_cmp(self):
        left = self.parse_concat()
        while True:
            tok = self.peek()
            if tok.kind == "op" and tok.value in _CMP_OPS:
                self.advance()
                left = ("bin", tok.value, left, self.parse_concat())
            elif self.accept_kw("IS"):
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ("isnull", left, neg)
            elif self.is_kw("NOT", "IN", "BETWEEN", "LIKE"):
                neg = bool(self.accept_kw("NOT"))
                left = self.parse_postfix_pred(left, neg)
            else:
                return left

    def parse_postfix_pred(self, left, neg):
        if self.accept_kw("IN"):
            self.expect_op("(")
            items = [self.parse_expr()]
            while self.accept_op(","):
                items.append(self.parse_expr())
            self.expect_op(")")
            return ("in", left, items, neg)
        if self.accept_kw("BETWEEN"):
            lo = self.parse_concat()
            self.expect_kw("AND")
            return ("between", left, lo, self.parse_concat(), neg)
        if self.accept_kw("LIKE"):
            return ("like", left, self.parse_concat(), neg)
        raise self.fail(expected="IN, BETWEEN or LIKE")

    def parse_concat(self):
        left = self.parse_add()
        while self.accept_op("||"):
            left = ("bin", "||", left, self.parse_add())
        return left

    def parse_add(self):
        left = self.parse_mul()
        while self.is_op("+", "-"):
            op = self.advance().value
            left = ("bin", op, left, self.parse_mul())
        return left

    def parse_mul(self):
        left = self.parse_unary()
        while self.is_op("*", "/", "%"):
            op = self.advance().value
            left = ("bin", op, left, self.parse_unary())
        return left

    def parse_unary(self):
        if self.is_op("-", "+"):
            op = self.advance().value
            return ("un", op, self.parse_unary())
        return self.parse_primary()

    def parse_primary(self):
        tok = self.peek()
        if tok.kind in ("int", "real", "str"):
            self.advance()
            return ("lit", tok.value)
        if self.accept_kw("NULL"):
            return ("lit", None)
        if self.accept_op("("):
            node = self.parse_expr()
            self.expect_op(")")
            return node
        if tok.kind == "id":
            self.advance()
            if self.accept_op("("):
                return self.parse_call(tok.value)
            if self.accept_op("."):
                col = self.expect_ident()
                return ("col", tok.value, col, f"{tok.value}.{col}")
            return ("col", None, tok.value, tok.value)
        raise self.fail(expected="an expression")

    def parse_call(self, name):
        args, star = [], False
        if self.accept_op("*"):
            star = True
        elif not self.is_op(")"):
            args.append(self.parse_expr())
            while self.accept_op(","):
                args.append(self.parse_expr())
        self.expect_op(")")
        return ("func", name, args, star)


def parse_script(text, single=False):
    """Parse text into statements; ``single`` demands exactly one statement."""
    try:
        return Parser(text).parse_script(single)
    except RecursionError:
        raise error_at(text, 0, "expression nested too deeply") from None
