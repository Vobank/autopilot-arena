import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def q(self, sql):
        return self.db.execute(sql)

    def fails(self, sql, message=None, exc=ExecutionError):
        with self.assertRaises(exc) as c:
            self.q(sql)
        if message is not None:
            self.assertEqual(str(c.exception), message)


class TestLexerParser(Base):
    def test_positions(self):
        for sql, pos in [("select 1 +", "1:11"), ("select\n  @", "2:3"), ("select 1a", "1:8"),
                         ("select 'abc", "1:8"), ("select /* x", "1:8"), ("", "1:1"),
                         ("select 1 select 2", "1:10"), ("-- hi\n", "2:1")]:
            with self.assertRaises(SQLError) as c:
                self.q(sql)
            self.assertTrue(str(c.exception).startswith(pos + ": "), (sql, str(c.exception)))

    def test_lex_error_before_syntax(self):
        with self.assertRaises(SQLError) as c:
            self.q("select from from @")
        self.assertEqual((c.exception.line, c.exception.column), (1, 18))

    def test_numbers_and_strings(self):
        self.assertEqual(self.q("select 1., .5, 1e3, 2.5E-1, 'it''s', 1--2"),
                         [(1.0, 0.5, 1000.0, 0.25, "it's", 1)])
        self.fails("select 1e", exc=SQLError)

    def test_script(self):
        self.assertEqual(self.db.executescript(
            ";;create table t(a integer);insert into t values (1);select a from t;"), [(1,)])
        with self.assertRaises(SQLError):
            self.db.executescript("create table u(a integer); select from")
        self.fails("select * from u")
        self.assertEqual(self.db.executescript(""), [])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.q(5)


class TestExpressions(Base):
    def test_arith(self):
        self.assertEqual(self.q("select 7/2, -7/2, -7 % 3, 7.5 % 2, 1/0, 1 % 0.0, 1+2.0"),
                         [(3, -3, -1, 1.5, None, None, 3.0)])

    def test_logic(self):
        self.assertEqual(self.q("select NULL and 0, NULL or 1, not NULL, NULL = NULL, 1 = 1.0"),
                         [(0, 1, None, None, 1)])
        self.fails("select 0 and 'a' < 1")

    def test_in_between_like(self):
        self.assertEqual(
            self.q("select 1 in (2, NULL), 1 not in (2, 3), 2 between 1 and 3, 'abc' like 'a_%', 'a' like 'A'"),
            [(None, 1, 1, 1, 0)])
        self.fails("select 1 like 1")

    def test_functions(self):
        self.assertEqual(
            self.q("select upper('aé'), length('aé'), abs(-2), typeof(1.0), typeof(NULL), coalesce(NULL, 3)"),
            [("Aé", 2, 2, "real", "null", 3)])
        self.fails("select abs(1, 2)", "wrong number of arguments to ABS")
        self.fails("select Foo(1)", "no such function: Foo")

    def test_columns(self):
        self.q("select 1 +  2, 'x' y")
        self.assertEqual(self.db.columns, ["1 +  2", "y"])
        self.q("select count(*) /* c */ + 1")
        self.assertEqual(self.db.columns, ["count(*) /* c */ + 1"])


class TestTables(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            create table Users (Id integer primary key, Name text not null, Age integer default 18, Score real);
            insert into users (id, name, age, score) values (1,'ann',30,1.5),(2,'bob',NULL,2),(3,'cy',30,NULL);
            create table orders (oid integer, uid integer, amt real);
            insert into orders values (1,1,10),(2,1,20),(3,2,5),(4,9,1);
        """)

    def test_errors(self):
        for sql, msg in [
            ("insert into users (id,name) values (1,'z')", "UNIQUE constraint failed: Users.Id"),
            ("insert into users (id) values (9)", "NOT NULL constraint failed: Users.Name"),
            ("insert into users (id,name,age) values (9,'z',3.0)",
             "type mismatch for column Age: expected INTEGER, got REAL"),
            ("insert into users values (1)", "expected 4 values, got 1"),
            ("insert into users (zz) values (1)", "no such column: zz"),
            ("insert into users (id,ID) values (1,2)", "duplicate column name: ID"),
            ("create table USERS (a integer)", "table already exists: USERS"),
            ("create table t (a integer, A text)", "duplicate column name: A"),
            ("create table t (a integer primary key, b integer primary key)",
             "multiple primary keys for table t"),
            ("drop table nope", "no such table: nope"),
        ]:
            self.fails(sql, msg)
        self.assertEqual(len(self.q("select * from users")), 3)

    def test_atomic_insert(self):
        self.fails("insert into users (id,name) values (10,'a'),(1,'b')")
        self.assertEqual(self.q("select count(*) from users"), [(3,)])

    def test_update(self):
        self.q("update users set id = id + 1")
        self.assertEqual(self.q("select id from users"), [(2,), (3,), (4,)])
        self.q("create table s (a integer, b integer)")
        self.q("insert into s values (1,2)")
        self.q("update s set a = b, b = a")
        self.assertEqual(self.q("select a, b from s"), [(2, 1)])
        self.fails("update users set id = 1")
        self.assertEqual(self.q("select id from users"), [(2,), (3,), (4,)])

    def test_delete_and_real(self):
        self.q("delete from users where age = 30")
        self.assertEqual(self.q("select id, age, typeof(score) from users"), [(2, None, "real")])
        self.q("create table r (x real default 1)")
        self.q("insert into r (x) values (2)")
        self.q("insert into r (x) values (NULL)")
        self.assertEqual(self.q("select x from r"), [(2.0,), (None,)])
        self.fails("delete from users where name")

    def test_select_misc(self):
        self.assertEqual(self.q("select id from users order by age desc, id desc"), [(3,), (1,), (2,)])
        self.assertEqual(self.q("select id from users order by 1 desc limit 2 offset 1"), [(2,), (1,)])
        self.assertEqual(self.q("select distinct age from users"), [(30,), (None,)])
        self.assertEqual(self.q("select name n from users order by n desc"), [("cy",), ("bob",), ("ann",)])
        self.assertEqual(self.db.columns, ["n"])
        self.q("select U.ID, NAME from users u")
        self.assertEqual(self.db.columns, ["Id", "Name"])
        self.q("select * from users")
        self.assertEqual(self.db.columns, ["Id", "Name", "Age", "Score"])
        self.fails("select id from users order by 5", "ORDER BY position 5 out of range")
        self.fails("select users.id from users u")
        self.fails("select nope from users", "no such column: nope")
        self.fails("select id from users, orders", exc=SQLError)

    def test_joins(self):
        self.assertEqual(
            self.q("select name, amt from users u join orders o on o.uid = u.id order by oid"),
            [("ann", 10.0), ("ann", 20.0), ("bob", 5.0)])
        self.assertEqual(self.q("select name, oid from users left join orders on uid = id"),
                         [("ann", 1), ("ann", 2), ("bob", 3), ("cy", None)])
        self.fails("select * from users join users on 1")
        self.fails("select id from users a join users b on 1", "ambiguous column name: id")

    def test_group(self):
        self.assertEqual(
            self.q("select age, count(*), sum(score), avg(id), min(name), max(id) from users group by age"),
            [(30, 2, 1.5, 2.0, "ann", 3), (None, 1, 2.0, 2.0, "bob", 2)])
        self.assertEqual(self.q("select count(*), sum(id) from users where id > 100"), [(0, None)])
        self.assertEqual(self.q("select age from users where id > 100 group by age"), [])
        self.assertEqual(self.q("select age from users group by age having count(*) > 1"), [(30,)])
        self.assertEqual(self.q("select age from users group by age order by count(*) desc, 1"),
                         [(30,), (None,)])
        for sql in ["select name, count(*) from users", "select count(count(*)) from users",
                    "select * from users where count(*) > 1", "select sum(1, 2) from users"]:
            self.fails(sql)
        self.fails("select id from users where sum(id) > 1", "misuse of aggregate function SUM")


class TestTransactions(Base):
    def test_rollback(self):
        self.q("create table t (a integer)")
        self.q("begin")
        self.assertTrue(self.db.in_transaction)
        self.q("insert into t values (1)")
        self.fails("insert into t values (2), ('x')")
        self.q("create table u (a integer)")
        self.fails("begin transaction", "cannot start a transaction within a transaction")
        self.q("rollback")
        self.assertFalse(self.db.in_transaction)
        self.fails("select * from u")
        self.assertEqual(self.q("select * from t"), [])
        self.fails("commit", "no transaction is active")

    def test_close_rolls_back(self):
        self.q("create table t (a integer)")
        self.q("begin")
        self.q("drop table t")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("select * from t"), [])


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.mini")

    def tearDown(self):
        self.dir.cleanup()

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""create table T (a integer primary key, b real default 1.5, c text);
                            insert into T (a, c) values (1, 'é'), (2, NULL);
                            insert into T (a, b) values (3, 2)""")
        lines = self.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertIn('"rows": 3', lines[1])
        with open(self.path, "rb") as f:
            self.assertTrue(f.read().isascii())
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from t"),
                         [(1, 1.5, "é"), (2, 1.5, None), (3, 2.0, None)])
        self.assertIsInstance(db2.execute("select b from t")[0][0], float)
        with self.assertRaises(ExecutionError):
            db2.execute("insert into t (a) values (1)")

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        before = self.read()
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(self.read(), before)
        db.execute("commit")
        self.assertNotEqual(self.read(), before)

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        before = self.read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
        self.assertEqual(db.execute("select * from t"), [])
        self.assertEqual(self.read(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("begin")
        db.execute("insert into t values (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)

    def test_corrupt(self):
        for content in ["garbage\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table": "t", "columns": [], "rows": 2}\n[]\n']:
            with open(self.path, "w") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as c:
                connect(self.path)
            self.assertTrue(str(c.exception).startswith("corrupt database file"))
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("create table t (a integer)"), [])


if __name__ == "__main__":
    unittest.main()
