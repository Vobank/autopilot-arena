import json
import os
import tempfile
import unittest
from unittest import mock

import minisql
from minisql import ExecutionError, SQLError, connect


def pathlib_read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def q(self, sql):
        return self.db.execute(sql)

    def assertExecError(self, sql, msg=None):
        with self.assertRaises(ExecutionError) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)

    def assertSyntax(self, sql, line, col):
        with self.assertRaises(SQLError) as cm:
            self.db.execute(sql)
        self.assertEqual((cm.exception.line, cm.exception.column), (line, col))
        self.assertTrue(str(cm.exception).startswith(f"{line}:{col}: "))


class LexParse(Base):
    def test_error_classes(self):
        self.assertTrue(issubclass(SQLError, ValueError))
        self.assertFalse(issubclass(ExecutionError, ValueError))
        self.assertFalse(issubclass(ExecutionError, SQLError))

    def test_positions(self):
        self.assertSyntax("select 1 +", 1, 11)
        self.assertSyntax("select 1 + -- c\n", 2, 1)
        self.assertSyntax("select\n  @", 2, 3)
        self.assertSyntax("select 1x", 1, 8)
        self.assertSyntax("select 'abc", 1, 8)
        self.assertSyntax("select 1 /* x", 1, 10)
        self.assertSyntax("select 1 select 2", 1, 10)
        self.assertSyntax("", 1, 1)
        self.assertSyntax(" ;", 1, 3)
        self.assertSyntax("select from", 1, 8)

    def test_lexical_before_syntax(self):
        self.assertSyntax("select from from #", 1, 18)

    def test_numbers_and_comments(self):
        self.assertEqual(self.q("select 1--2\n"), [(1,)])
        self.assertEqual(self.q("select 1., .5, 1e3, 2.5E-1, /* x */ 7"), [(1.0, 0.5, 1000.0, 0.25, 7)])
        self.assertEqual(self.q("select 'a\nb'"), [("a\nb",)])
        self.assertEqual(self.db.columns, ["'a\nb'"])

    def test_script_parses_everything_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("create table t(a integer); select ;")
        self.assertExecError("select * from t", "no such table: t")

    def test_script_result_and_stray_semicolons(self):
        self.assertEqual(self.db.executescript(";;select 1;; select 2;"), [(2,)])
        self.assertEqual(self.db.executescript(""), [])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.db.execute(1)
        with self.assertRaises(TypeError):
            self.db.executescript(None)


class Ddl(Base):
    def test_create_errors(self):
        self.q("create table T(a integer)")
        self.assertExecError("create table t(a integer)", "table already exists: t")
        self.q("create table if not exists t(a integer)")
        self.assertExecError("create table u(a integer, A text)", "duplicate column name: A")
        self.assertExecError("create table u(a integer primary key, b integer primary key)",
                             "multiple primary keys for table u")
        self.assertExecError("create table u(a integer default 'x')")
        self.assertExecError("drop table nope", "no such table: nope")
        self.q("drop table if exists nope")
        self.q("drop table T")
        self.assertExecError("select * from t")

    def test_columns_untouched_by_other_statements(self):
        self.q("select 1 as x")
        self.q("create table t(a integer)")
        self.assertEqual(self.db.columns, ["x"])
        with self.assertRaises(ExecutionError):
            self.q("select nope")
        self.assertEqual(self.db.columns, ["x"])


class Dml(Base):
    def setUp(self):
        super().setUp()
        self.q("create table t(id integer primary key, n text not null, r real default 1, u integer unique)")

    def test_insert_defaults_and_coercion(self):
        self.q("insert into t(id, n) values (1, 'a')")
        rows = self.q("select * from t")
        self.assertEqual(rows, [(1, "a", 1.0, None)])
        self.assertIsInstance(rows[0][2], float)
        self.q("insert into t values (2, 'b', 3, 5)")
        self.assertEqual(self.q("select r from t where id = 2"), [(3.0,)])

    def test_insert_errors_and_atomicity(self):
        self.assertExecError("insert into t values (1, 'a')", "expected 4 values, got 2")
        self.assertExecError("insert into t(id, id) values (1, 2)", "duplicate column name: id")
        self.assertExecError("insert into t(zz) values (1)", "no such column: zz")
        self.assertExecError("insert into t values (1.0, 'a', 1, 1)",
                             "type mismatch for column id: expected INTEGER, got REAL")
        self.assertExecError("insert into t values (1, NULL, 1, 1)", "NOT NULL constraint failed: t.n")
        self.assertExecError("insert into t values (1,'a',1,1), (2,'b',1,1)", "UNIQUE constraint failed: t.u")
        self.assertExecError("insert into t values (1,'a',1,NULL), (1,'b',1,NULL)", "UNIQUE constraint failed: t.id")
        self.assertEqual(self.q("select count(*) from t"), [(0,)])
        self.q("insert into t values (1,'a',1,NULL), (2,'b',1,NULL)")

    def test_update_swap_and_unique_at_end(self):
        self.q("insert into t values (1,'a',1,10), (2,'b',2,20), (3,'c',3,30)")
        self.q("update t set id = id + 1")
        self.assertEqual(self.q("select id from t"), [(2,), (3,), (4,)])
        self.q("create table s(a integer, b integer)")
        self.q("insert into s values (1, 2)")
        self.q("update s set a = b, b = a")
        self.assertEqual(self.q("select a, b from s"), [(2, 1)])
        self.assertExecError("update t set u = 1", "UNIQUE constraint failed: t.u")
        self.assertEqual(self.q("select u from t"), [(10,), (20,), (30,)])
        self.assertExecError("update t set n = NULL where id = 3", "NOT NULL constraint failed: t.n")

    def test_delete(self):
        self.q("insert into t values (1,'a',1,1), (2,'b',1,2)")
        self.q("delete from t where id = 1")
        self.assertEqual(self.q("select id from t"), [(2,)])
        self.q("delete from t")
        self.assertEqual(self.q("select id from t"), [])

    def test_where_must_be_number(self):
        self.q("insert into t values (1,'a',1,1)")
        self.assertExecError("select * from t where n")
        self.assertEqual(self.q("select * from t where NULL"), [])


class Expr(Base):
    def ev(self, sql):
        return self.q("select " + sql)[0][0]

    def test_arithmetic(self):
        self.assertEqual(self.ev("7/2"), 3)
        self.assertEqual(self.ev("-7/2"), -3)
        self.assertEqual(self.ev("-7 % 3"), -1)
        self.assertEqual(self.ev("7.5 % 2"), 1.5)
        self.assertIsNone(self.ev("1/0"))
        self.assertIsNone(self.ev("1.5 % 0.0"))
        self.assertEqual(self.ev("1 + 2 * 3"), 7)
        self.assertEqual(self.ev("2 * (1 + 2)"), 6)
        self.assertIsInstance(self.ev("1 + 1.0"), float)
        self.assertExecError("select 'a' + 1")
        self.assertExecError("select NULL + 'a'")

    def test_logic(self):
        self.assertEqual(self.ev("1 = 1.0"), 1)
        self.assertIsNone(self.ev("NULL = NULL"))
        self.assertEqual(self.ev("NULL IS NULL"), 1)
        self.assertEqual(self.ev("0 AND NULL"), 0)
        self.assertIsNone(self.ev("1 AND NULL"))
        self.assertEqual(self.ev("1 OR NULL"), 1)
        self.assertIsNone(self.ev("NOT NULL"))
        self.assertExecError("select 0 AND 'a' < 1")
        self.assertExecError("select 1 < 'a'")
        self.assertEqual(self.ev("1 = 1 = 1"), 1)

    def test_in_between_like(self):
        self.assertEqual(self.ev("2 IN (1, 2)"), 1)
        self.assertIsNone(self.ev("3 IN (1, NULL)"))
        self.assertEqual(self.ev("3 NOT IN (1, 2)"), 1)
        self.assertEqual(self.ev("2 BETWEEN 1 AND 3"), 1)
        self.assertEqual(self.ev("2 NOT BETWEEN 1 AND 3"), 0)
        self.assertEqual(self.ev("'abc' LIKE 'a%'"), 1)
        self.assertEqual(self.ev("'a\nb' LIKE 'a_b'"), 1)
        self.assertEqual(self.ev("'ABC' LIKE 'abc'"), 0)
        self.assertEqual(self.ev("'a.c' LIKE 'a.c'"), 1)
        self.assertEqual(self.ev("'abc' LIKE 'a.c'"), 0)
        self.assertEqual(self.ev("'a' || 'b' LIKE 'ab'"), 1)

    def test_functions(self):
        self.assertEqual(self.ev("UPPER('aé')"), "Aé")
        self.assertEqual(self.ev("lower('ABC')"), "abc")
        self.assertEqual(self.ev("LENGTH('héllo')"), 5)
        self.assertEqual(self.ev("ABS(-2.5)"), 2.5)
        self.assertEqual(self.ev("TYPEOF(1.0)"), "real")
        self.assertEqual(self.ev("TYPEOF(NULL)"), "null")
        self.assertEqual(self.ev("COALESCE(NULL, NULL, 3)"), 3)
        self.assertIsNone(self.ev("UPPER(NULL)"))
        self.assertExecError("select UPPER(1)")
        self.assertExecError("select UPPER()", "wrong number of arguments to UPPER")
        self.assertExecError("select foo(1)", "no such function: foo")
        self.assertExecError("select 1 where count(*) > 0")


class SelectTests(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            create table p(id integer primary key, name text, dept integer);
            create table d(id integer primary key, title text);
            insert into p values (1,'ann',10),(2,'bob',20),(3,'cy',10),(4,'di',NULL);
            insert into d values (10,'eng'),(20,'ops'),(30,'hr');
        """)

    def test_columns_naming(self):
        self.q("select NAME, p.id as x, id + 1, count (*)  from p group by name, id")
        self.assertEqual(self.db.columns, ["name", "x", "id + 1", "count (*)"])
        self.q("select p.* from p limit 1")
        self.assertEqual(self.db.columns, ["id", "name", "dept"])

    def test_join(self):
        rows = self.q("select p.name, d.title from p join d on p.dept = d.id")
        self.assertEqual(rows, [("ann", "eng"), ("bob", "ops"), ("cy", "eng")])
        rows = self.q("select p.name, d.title from p left join d on p.dept = d.id")
        self.assertEqual(rows[-1], ("di", None))
        rows = self.q("select x.name from p x inner join d on x.dept = d.id where d.title = 'eng'")
        self.assertEqual(rows, [("ann",), ("cy",)])
        self.assertExecError("select id from p join d on 1", "ambiguous column name: id")
        self.assertExecError("select p.id from p x", "no such column: p.id")
        self.assertExecError("select * from p join p on 1")

    def test_group_by(self):
        rows = self.q("select dept, count(*), sum(id) from p group by dept")
        self.assertEqual(rows, [(10, 2, 4), (20, 1, 2), (None, 1, 4)])
        self.assertEqual(self.q("select dept from p group by dept having count(*) > 1"), [(10,)])
        self.assertEqual(self.q("select count(*) from p where id > 100"), [(0,)])
        self.assertEqual(self.q("select dept, count(*) from p where id > 100 group by dept"), [])
        self.assertIsNone(self.q("select sum(id) from p where id > 100")[0][0])
        self.assertExecError("select name, count(*) from p")
        self.assertExecError("select name from p group by dept")
        self.assertEqual(self.q("select avg(id) from p"), [(2.5,)])
        self.assertEqual(self.q("select min(name), max(name) from p"), [("ann", "di")])
        self.assertExecError("select min(id), max(name) from p where id < 0 or id > 0 having min(name + 1) = 1")

    def test_order_limit_distinct(self):
        self.assertEqual(self.q("select name from p order by dept, name desc"),
                         [("di",), ("cy",), ("ann",), ("bob",)])
        self.assertEqual(self.q("select name from p order by dept desc"),
                         [("bob",), ("ann",), ("cy",), ("di",)])
        self.assertEqual(self.q("select name as dept from p order by dept"),
                         [("ann",), ("bob",), ("cy",), ("di",)])
        self.assertEqual(self.q("select name from p order by 1 desc limit 2 offset 1"), [("cy",), ("bob",)])
        self.assertExecError("select name from p order by 2", "ORDER BY position 2 out of range")
        self.assertEqual(self.q("select distinct dept from p order by 1"), [(None,), (10,), (20,)])
        self.assertEqual(self.q("select dept from p group by dept order by count(*) desc, dept")[0], (10,))

    def test_select_without_from_and_star(self):
        self.assertEqual(self.q("select 1, 'x'"), [(1, "x")])
        self.assertExecError("select *")


class Transactions(Base):
    def test_commit_rollback(self):
        self.q("create table t(a integer)")
        self.q("begin")
        self.assertTrue(self.db.in_transaction)
        self.q("insert into t values (1)")
        self.q("create table u(a integer)")
        self.q("drop table t")
        self.assertExecError("begin", "cannot start a transaction within a transaction")
        self.q("rollback transaction")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("select count(*) from t"), [(0,)])
        self.assertExecError("select * from u")
        self.assertExecError("commit", "no transaction is active")
        self.assertExecError("rollback", "no transaction is active")

    def test_failed_statement_keeps_transaction(self):
        self.q("create table t(a integer unique)")
        self.q("begin")
        self.q("insert into t values (1)")
        self.assertExecError("insert into t values (2), (1)")
        self.assertTrue(self.db.in_transaction)
        self.q("commit")
        self.assertEqual(self.q("select a from t"), [(1,)])

    def test_close_rolls_back(self):
        self.q("create table t(a integer)")
        self.q("begin")
        self.q("insert into t values (1)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("select count(*) from t"), [(0,)])


class Persistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "x.db")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""
            create table Items(Id integer primary key, Name text not null default 'é', R real default 1);
            insert into Items(Id) values (1), (2 * 0 + 3);
            create table empty(a text);
        """)
        lines = open(self.path, encoding="utf-8").read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        head = json.loads(lines[1])
        self.assertEqual(head["table"], "Items")
        self.assertEqual(head["rows"], 2)
        self.assertEqual(set(head["columns"][0]), {"name", "type", "primary_key", "not_null", "unique", "default"})
        self.assertEqual(lines[-1], "")
        self.assertTrue(lines[2].isascii())
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from items"), [(1, "é", 1.0), (3, "é", 1.0)])
        rows = db2.execute("select r from items")
        self.assertIsInstance(rows[0][0], float)
        self.assertEqual(db2.execute("select count(*) from empty"), [(0,)])
        with self.assertRaises(ExecutionError):
            db2.execute("insert into items(id) values (1)")

    def test_transaction_writes_only_on_commit(self):
        db = connect(self.path)
        db.execute("create table t(a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(connect(self.path).execute("select count(*) from t"), [(0,)])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select count(*) from t"), [(1,)])

    def test_write_failure_undoes_statement(self):
        db = connect(self.path)
        db.execute("create table t(a integer)")
        with open(self.path, encoding="utf-8") as f:
            before = f.read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
            with self.assertRaises(ExecutionError):
                db.execute("create table u(a integer)")
        self.assertEqual(db.execute("select count(*) from t"), [(0,)])
        with self.assertRaises(ExecutionError):
            db.execute("select * from u")
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.listdir(self.dir.name), ["x.db"])

    def test_failed_commit_leaves_transaction_open(self):
        db = connect(self.path)
        db.execute("create table t(a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select count(*) from t"), [(1,)])

    def test_corrupt_files(self):
        def load(text):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))

        load("HELLO\n")
        good = ('MINISQL 1\n{"table": "t", "columns": [{"name": "a", "type": "INTEGER", "primary_key": false,'
                ' "not_null": false, "unique": false, "default": null}], "rows": 2}\n')
        load(good + "[1]\n")
        load(good + "[1]\n[oops\n")
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("select 1"), [(1,)])
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(good + " [1] \n[2]\n")
        self.assertEqual(connect(self.path).execute("select a from t"), [(1,), (2,)])

    def test_pathlike(self):
        import pathlib
        db = connect(pathlib.Path(self.path))
        db.execute("create table t(a integer)")
        self.assertTrue(os.path.exists(self.path))


class Hardening(Base):
    def test_like_is_linear(self):
        self.assertEqual(self.q("select 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' like '%a%a%a%a%a%a%a%a%a%a%a%b'"), [(0,)])
        self.assertEqual(self.q("select 'abc' like '%b_', 'ab' like 'abc', '' like '%'"), [(1, 0, 1)])

    def test_long_chain(self):
        self.assertEqual(self.q("select " + "+".join(["1"] * 2000)), [(2000,)])

    def test_corrupt_constraints_and_nesting(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "c.db")
        nl = chr(10)
        col = ('{"name": "a", "type": "INTEGER", "primary_key": true, "not_null": true,'
               ' "unique": true, "default": null}')
        head = "MINISQL 1" + nl + '{"table": "t", "columns": [' + col + '], "rows": 2}' + nl
        for body in ("[1]" + nl + "[1]" + nl, "[1]" + nl + "[null]" + nl):
            with open(path, "w", encoding="utf-8", newline=nl) as f:
                f.write(head + body)
            with self.assertRaises(ExecutionError):
                connect(path)
        with open(path, "w", encoding="utf-8", newline=nl) as f:
            f.write("MINISQL 1" + nl + "[" * 100000)
        with self.assertRaises(ExecutionError):
            connect(path)


if __name__ == "__main__":
    unittest.main()
