"""Recursive-descent parser producing AST statements."""

from . import nodes as ast
from .lexer import Source, tokenize

_CMP_OPS = ("=", "<>", "!=", "<", "<=", ">", ">=")
_TYPES = ("INTEGER", "REAL", "TEXT")


class Parser:
    def __init__(self, text):
        self.source = Source(text)
        self.tokens = tokenize(self.source)
        self.i = 0

    # ---- token helpers ----
    @property
    def tok(self):
        return self.tokens[self.i]

    def peek(self, k=1):
        return self.tokens[min(self.i + k, len(self.tokens) - 1)]

    def advance(self):
        t = self.tokens[self.i]
        if t.kind != "EOF":
            self.i += 1
        return t

    def fail(self, what=None, tok=None):
        tok = tok or self.tok
        found = "end of input" if tok.kind == "EOF" else repr(self.source.text[tok.start:tok.end])
        msg = f"syntax error near {found}"
        if what:
            msg += f", expected {what}"
        return self.source.error(msg, tok.start)

    def is_kw(self, *names, tok=None):
        t = tok or self.tok
        return t.kind == "KW" and t.value in names

    def is_op(self, *ops, tok=None):
        t = tok or self.tok
        return t.kind == "OP" and t.value in ops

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
            raise self.fail(name)
        return self.advance()

    def expect_op(self, op):
        if not self.is_op(op):
            raise self.fail(repr(op))
        return self.advance()

    def ident(self, what="identifier"):
        if self.tok.kind != "ID":
            raise self.fail(what)
        return self.advance().value

    # ---- entry points ----
    def skip_semicolons(self):
        while self.accept_op(";"):
            pass

    def parse_script(self):
        stmts = []
        while True:
            self.skip_semicolons()
            if self.tok.kind == "EOF":
                return stmts
            stmts.append(self.statement())
            if self.tok.kind != "EOF" and not self.is_op(";"):
                raise self.fail()

    def parse_single(self):
        self.skip_semicolons()
        if self.tok.kind == "EOF":
            raise self.fail("a statement")
        stmt = self.statement()
        self.accept_op(";")
        if self.tok.kind != "EOF":
            raise self.fail()
        return stmt

    # ---- statements ----
    def statement(self):
        t = self.tok
        if t.kind == "KW":
            handler = {
                "SELECT": self.select, "INSERT": self.insert, "UPDATE": self.update,
                "DELETE": self.delete, "CREATE": self.create, "DROP": self.drop,
                "BEGIN": self.txn, "COMMIT": self.txn, "ROLLBACK": self.txn,
            }.get(t.value)
            if handler:
                return handler()
        raise self.fail("a statement")

    def txn(self):
        kind = self.advance().value
        self.accept_kw("TRANSACTION")
        return ast.Txn(kind)

    def create(self):
        self.expect_kw("CREATE")
        self.expect_kw("TABLE")
        ine = False
        if self.accept_kw("IF"):
            self.expect_kw("NOT")
            self.expect_kw("EXISTS")
            ine = True
        name = self.ident("table name")
        self.expect_op("(")
        cols = [self.column_def()]
        while self.accept_op(","):
            cols.append(self.column_def())
        self.expect_op(")")
        return ast.CreateTable(name, ine, cols)

    def column_def(self):
        col = ast.ColumnDef(self.ident("column name"), "")
        if not self.is_kw(*_TYPES):
            raise self.fail("column type")
        col.type = self.advance().value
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
                col.default = self.default_literal()
            else:
                return col

    def default_literal(self):
        t = self.tok
        if t.kind == "STR":
            self.advance()
            return t.value
        if self.accept_kw("NULL"):
            return None
        sign = 1
        if self.is_op("+", "-"):
            sign = -1 if self.advance().value == "-" else 1
        t = self.tok
        if t.kind in ("INT", "REAL"):
            self.advance()
            return sign * t.value
        raise self.fail("a literal")

    def drop(self):
        self.expect_kw("DROP")
        self.expect_kw("TABLE")
        ie = False
        if self.accept_kw("IF"):
            self.expect_kw("EXISTS")
            ie = True
        return ast.DropTable(self.ident("table name"), ie)

    def insert(self):
        self.expect_kw("INSERT")
        self.expect_kw("INTO")
        table = self.ident("table name")
        cols = None
        if self.accept_op("("):
            cols = [self.ident("column name")]
            while self.accept_op(","):
                cols.append(self.ident("column name"))
            self.expect_op(")")
        self.expect_kw("VALUES")
        rows = [self.value_row()]
        while self.accept_op(","):
            rows.append(self.value_row())
        return ast.Insert(table, cols, rows)

    def value_row(self):
        self.expect_op("(")
        row = [self.expr()]
        while self.accept_op(","):
            row.append(self.expr())
        self.expect_op(")")
        return row

    def update(self):
        self.expect_kw("UPDATE")
        table = self.ident("table name")
        self.expect_kw("SET")
        sets = []
        while True:
            name = self.ident("column name")
            self.expect_op("=")
            sets.append((name, self.expr()))
            if not self.accept_op(","):
                break
        where = self.expr() if self.accept_kw("WHERE") else None
        return ast.Update(table, sets, where)

    def delete(self):
        self.expect_kw("DELETE")
        self.expect_kw("FROM")
        table = self.ident("table name")
        where = self.expr() if self.accept_kw("WHERE") else None
        return ast.Delete(table, where)

    def table_ref(self):
        name = self.ident("table name")
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident("alias")
        elif self.tok.kind == "ID":
            alias = self.advance().value
        return ast.TableRef(name, alias)

    def select(self):
        self.expect_kw("SELECT")
        distinct = bool(self.accept_kw("DISTINCT"))
        items = [self.select_item()]
        while self.accept_op(","):
            items.append(self.select_item())
        source, joins = None, []
        if self.accept_kw("FROM"):
            source = self.table_ref()
            while True:
                left = False
                if self.accept_kw("LEFT"):
                    self.accept_kw("OUTER")
                    left = True
                elif self.accept_kw("INNER"):
                    pass
                elif not self.is_kw("JOIN"):
                    break
                self.expect_kw("JOIN")
                ref = self.table_ref()
                self.expect_kw("ON")
                joins.append(ast.Join(left, ref, self.expr()))
        where = self.expr() if self.accept_kw("WHERE") else None
        group_by = []
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            group_by = [self.expr()]
            while self.accept_op(","):
                group_by.append(self.expr())
        having = self.expr() if self.accept_kw("HAVING") else None
        order_by = []
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            while True:
                e = self.expr()
                desc = False
                if self.accept_kw("DESC"):
                    desc = True
                else:
                    self.accept_kw("ASC")
                order_by.append((e, desc))
                if not self.accept_op(","):
                    break
        limit = offset = None
        if self.accept_kw("LIMIT"):
            limit = self.int_literal()
            if self.accept_kw("OFFSET"):
                offset = self.int_literal()
        return ast.Select(distinct, items, source, joins, where, group_by, having,
                          order_by, limit, offset)

    def int_literal(self):
        if self.tok.kind != "INT":
            raise self.fail("an integer")
        return self.advance().value

    def select_item(self):
        if self.accept_op("*"):
            return ast.SelectItem(star=True)
        if (self.tok.kind == "ID" and self.is_op(".", tok=self.peek())
                and self.is_op("*", tok=self.peek(2))):
            qual = self.advance().value
            self.advance()
            self.advance()
            return ast.SelectItem(star=True, qual=qual)
        first = self.i
        expr = self.expr()
        text = self.source.text[self.tokens[first].start:self.tokens[self.i - 1].end]
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident("alias")
        elif self.tok.kind == "ID":
            alias = self.advance().value
        return ast.SelectItem(expr=expr, alias=alias, text=text)

    # ---- expressions ----
    def expr(self):
        left = self.and_expr()
        while self.accept_kw("OR"):
            left = ast.Binary("OR", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.accept_kw("AND"):
            left = ast.Binary("AND", left, self.not_expr())
        return left

    def not_expr(self):
        if self.accept_kw("NOT"):
            return ast.Not(self.not_expr())
        return self.comparison()

    def comparison(self):
        left = self.concat()
        while True:
            t = self.tok
            if self.is_op(*_CMP_OPS):
                self.advance()
                op = "<>" if t.value == "!=" else t.value
                left = ast.Binary(op, left, self.concat())
                continue
            if self.is_kw("IS"):
                self.advance()
                neg = bool(self.accept_kw("NOT"))
                self.expect_kw("NULL")
                left = ast.IsNull(left, neg)
                continue
            neg = False
            if self.is_kw("NOT") and self.is_kw("IN", "BETWEEN", "LIKE", tok=self.peek()):
                self.advance()
                neg = True
            if self.accept_kw("IN"):
                self.expect_op("(")
                items = [self.expr()]
                while self.accept_op(","):
                    items.append(self.expr())
                self.expect_op(")")
                left = ast.InList(left, items, neg)
            elif self.accept_kw("BETWEEN"):
                low = self.concat()
                self.expect_kw("AND")
                left = ast.Between(left, low, self.concat(), neg)
            elif self.accept_kw("LIKE"):
                left = ast.Like(left, self.concat(), neg)
            else:
                return left

    def concat(self):
        left = self.additive()
        while self.accept_op("||"):
            left = ast.Binary("||", left, self.additive())
        return left

    def additive(self):
        left = self.term()
        while self.is_op("+", "-"):
            op = self.advance().value
            left = ast.Binary(op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.advance().value
            left = ast.Binary(op, left, self.unary())
        return left

    def unary(self):
        if self.is_op("-", "+"):
            op = self.advance().value
            return ast.Unary(op, self.unary())
        return self.primary()

    def primary(self):
        t = self.tok
        if t.kind in ("INT", "REAL", "STR"):
            self.advance()
            return ast.Lit(t.value, t.kind == "INT")
        if self.accept_kw("NULL"):
            return ast.Lit(None)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "ID":
            self.advance()
            if self.accept_op("("):
                return self.call(t.value)
            if self.is_op(".") and self.peek().kind == "ID":
                self.advance()
                return ast.Col(t.value, self.advance().value)
            return ast.Col(None, t.value)
        raise self.fail("an expression")

    def call(self, name):
        if self.accept_op("*"):
            self.expect_op(")")
            return ast.Func(name, [], True)
        args = []
        if not self.is_op(")"):
            args.append(self.expr())
            while self.accept_op(","):
                args.append(self.expr())
        self.expect_op(")")
        return ast.Func(name, args)
