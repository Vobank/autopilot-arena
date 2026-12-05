import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def q(self, sql):
        return self.db.execute(sql)

    def err(self, sql, exc=ExecutionError, msg=None):
        with self.assertRaises(exc) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)
        return cm.exception


class LexParse(Base):
    def test_error_positions(self):
        e = self.err("select 1\n  @", SQLError)
        self.assertEqual((e.line, e.column, str(e)[:4]), (2, 3, "2:3:"))
        e = self.err("select 1 +", SQLError)
        self.assertEqual((e.line, e.column), (1, 11))
        e = self.err("select 12abc", SQLError)
        self.assertEqual((e.line, e.column), (1, 8))
        e = self.err("select 1 /* x", SQLError)
        self.assertEqual(e.column, 10)
        e = self.err("select 'abc", SQLError)
        self.assertEqual(e.column, 8)

    def test_lex_before_syntax(self):
        e = self.err("select from from @", SQLError)
        self.assertEqual(e.column, 18)

    def test_trailing_and_empty(self):
        self.assertEqual(self.q(";; select 1 ;;"), [(1,)])
        e = self.err("select 1; select 2", SQLError)
        self.assertEqual(e.column, 11)
        e = self.err("  -- c\n", SQLError)
        self.assertEqual((e.line, e.column), (2, 1))

    def test_numbers_and_comments(self):
        self.assertEqual(self.q("select 1--2\n"), [(1,)])
        self.assertEqual(self.q("select 1., .5, 1e3, 2.5E-1, /* c */ 7"),
                         [(1.0, 0.5, 1000.0, 0.25, 7)])

    def test_type_errors(self):
        with self.assertRaises(TypeError):
            self.db.execute(5)
        with self.assertRaises(TypeError):
            self.db.executescript(None)

    def test_script_parses_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("create table t(a integer); select from")
        self.err("select * from t", msg="no such table: t")
        self.assertEqual(self.db.executescript(""), [])
        self.assertEqual(self.db.executescript("create table t(a integer); select 1;"), [(1,)])


class Expressions(Base):
    def test_arithmetic(self):
        self.assertEqual(self.q("select 7/2, -7/2, -7 % 3, 7.5 % 2, 1/0, 1 % 0.0, 1 + 1.5"),
                         [(3, -3, -1, 1.5, None, None, 2.5)])

    def test_three_valued(self):
        self.assertEqual(self.q("select null = null, 0 and null, 1 or null, not null, null is null"),
                         [(None, 0, 1, None, 1)])
        self.assertEqual(self.q("select 1 in (2, null), 1 in (1, null), 3 not in (1, 2)"),
                         [(None, 1, 1)])
        self.assertEqual(self.q("select 2 between 1 and 3, 2 not between 1 and 3, 1 = 1.0"),
                         [(1, 0, 1)])

    def test_no_short_circuit(self):
        self.err("select 0 and 'a' < 1")
        self.err("select 'a' and 1")

    def test_text(self):
        self.assertEqual(self.q("select 'a' || 'b', 'abc' like 'a_c', 'ABC' like 'a%', "
                                "upper('aé'), lower('AÉ'), length('é')"),
                         [("ab", 1, 0, "Aé", "aÉ", 1)])
        self.err("select 'a' || 1")
        self.err("select 1 + 'a'")
        self.assertEqual(self.q("select typeof(1), typeof(1.0), typeof('a'), typeof(null), "
                                "coalesce(null, 2), abs(-3)"),
                         [("integer", "real", "text", "null", 2, 3)])

    def test_function_errors(self):
        self.err("select upper()", msg="wrong number of arguments to UPPER")
        self.err("select Foo(1)", msg="no such function: Foo")
        self.err("select 1 where count(*) > 1", msg="misuse of aggregate function COUNT")
        self.err("select sum(count(*))", msg="misuse of aggregate function COUNT")


class Tables(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript(
            "CREATE TABLE People (Id INTEGER PRIMARY KEY, Name TEXT NOT NULL, "
            "Age REAL DEFAULT 1, Email TEXT UNIQUE);"
            "INSERT INTO people (id, name, email) VALUES (1, 'ann', 'a@x'), (2, 'bob', NULL),"
            " (3, 'cy', NULL);")

    def test_ddl_errors(self):
        self.err("create table PEOPLE (a integer)", msg="table already exists: PEOPLE")
        self.q("create table if not exists people (a integer)")
        self.err("create table z (a integer, A text)", msg="duplicate column name: A")
        self.err("create table z (a integer primary key, b integer primary key)",
                 msg="multiple primary keys for table z")
        self.err("create table z (a integer default 1.5)")
        self.err("drop table nope", msg="no such table: nope")
        self.q("drop table if exists nope")

    def test_storage_errors(self):
        self.err("insert into people (id, name) values (4, 5)",
                 msg="type mismatch for column Name: expected TEXT, got INTEGER")
        self.err("insert into people (id, name) values (3.0, 'x')",
                 msg="type mismatch for column Id: expected INTEGER, got REAL")
        self.err("insert into people (id) values (9)", msg="NOT NULL constraint failed: People.Name")
        self.err("insert into people (id, name) values (1, 'x')",
                 msg="UNIQUE constraint failed: People.Id")
        self.err("insert into people (id, name, email) values (7, 'x', 'a@x')",
                 msg="UNIQUE constraint failed: People.Email")
        self.err("insert into people values (1, 'x')", msg="expected 4 values, got 2")
        self.err("insert into people (zip) values (1)", msg="no such column: zip")
        self.err("insert into people (id, id) values (1, 2)", msg="duplicate column name: id")
        self.assertEqual(self.q("select age from people where id = 1"), [(1.0,)])
        self.assertIsInstance(self.q("select age from people")[0][0], float)

    def test_atomic_insert(self):
        self.err("insert into people (id, name) values (10, 'x'), (1, 'y')")
        self.assertEqual(self.q("select count(*) from people"), [(3,)])

    def test_update(self):
        self.q("update people set id = id + 1")
        self.assertEqual(self.q("select id from people"), [(2,), (3,), (4,)])
        self.q("create table s (a integer, b integer)")
        self.q("insert into s values (1, 2)")
        self.q("update s set a = b, b = a")
        self.assertEqual(self.q("select a, b from s"), [(2, 1)])
        self.err("update people set id = 3", msg="UNIQUE constraint failed: People.Id")
        self.err("update people set name = null where id = 2")
        self.assertEqual(self.q("select id from people"), [(2,), (3,), (4,)])

    def test_delete(self):
        self.q("delete from people where id > 1")
        self.assertEqual(self.q("select id from people"), [(1,)])
        self.q("delete from people")
        self.assertEqual(self.q("select * from people"), [])
        self.assertEqual(self.db.columns, ["Id", "Name", "Age", "Email"])

    def test_where_text_is_error(self):
        self.err("select * from people where name")
        self.assertEqual(self.q("select id from people where null or 0"), [])


class Select(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript(
            "create table a (id integer, g text, v integer);"
            "insert into a values (1,'x',10),(2,'y',20),(3,'x',30),(4,null,null);"
            "create table b (id integer, aid integer, w text);"
            "insert into b values (1,1,'p'),(2,1,'q'),(3,3,'r');")

    def test_columns(self):
        self.q("select A.ID, v  + 1, v+1 /*c*/ as z, count(*) cnt from a group by a.id, v")
        self.assertEqual(self.db.columns, ["id", "v  + 1", "z", "cnt"])
        self.q("select a.*, w from a join b on a.id = b.aid")
        self.assertEqual(self.db.columns, ["id", "g", "v", "w"])

    def test_join(self):
        self.assertEqual(self.q("select a.id, w from a left join b on b.aid = a.id"),
                         [(1, "p"), (1, "q"), (2, None), (3, "r"), (4, None)])
        self.assertEqual(self.q("select a.id, w from a inner join b on b.aid = a.id where w <> 'q'"),
                         [(1, "p"), (3, "r")])
        self.err("select id from a join b on 1", msg="ambiguous column name: id")
        self.err("select * from a join a on 1")
        self.err("select x.id from a", msg="no such column: x.id")
        self.err("select * from a as t join b on a.id = b.id")

    def test_group(self):
        self.assertEqual(self.q("select g, count(*), count(v), sum(v), avg(v), min(v), max(g) "
                                "from a group by g"),
                         [("x", 2, 2, 40, 20.0, 10, "x"), ("y", 1, 1, 20, 20.0, 20, "y"),
                          (None, 1, 0, None, None, None, None)])
        self.assertEqual(self.q("select g from a group by g having count(*) > 1"), [("x",)])
        self.assertEqual(self.q("select count(*), sum(v) from a where id > 99"), [(0, None)])
        self.assertEqual(self.q("select g from a where id > 99 group by g"), [])
        self.err("select id, count(*) from a")
        self.err("select v from a group by g")
        self.err("select min(g + 1) from a")

    def test_order_limit(self):
        self.assertEqual(self.q("select id from a order by v desc"), [(3,), (2,), (1,), (4,)])
        self.assertEqual(self.q("select id from a order by v"), [(4,), (1,), (2,), (3,)])
        self.assertEqual(self.q("select v as q, id from a order by Q desc, 2 limit 2 offset 1"),
                         [(20, 2), (10, 1)])
        self.assertEqual(self.q("select distinct g from a order by 1"), [(None,), ("x",), ("y",)])
        self.assertEqual(self.q("select id from a order by id desc limit 0"), [])
        self.err("select id from a order by 5", msg="ORDER BY position 5 out of range")
        self.err("select id from a order by g, id + 'a'")
        self.err("select 1 offset 1", SQLError)

    def test_no_from(self):
        self.assertEqual(self.q("select 1, 'a'"), [(1, "a")])
        self.assertEqual(self.q("select 1 where 0"), [])


class Transactions(Base):
    def test_rollback(self):
        self.q("create table t (a integer)")
        self.q("begin")
        self.assertTrue(self.db.in_transaction)
        self.q("insert into t values (1)")
        self.q("drop table t")
        self.q("create table u (a integer)")
        self.err("begin", msg="cannot start a transaction within a transaction")
        self.err("insert into u values ('x')")
        self.assertTrue(self.db.in_transaction)
        self.q("rollback transaction")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("select * from t"), [])
        self.err("select * from u")
        self.err("commit", msg="no transaction is active")
        self.err("rollback", msg="no transaction is active")

    def test_close_rolls_back(self):
        self.q("create table t (a integer)")
        self.q("begin")
        self.q("insert into t values (1)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("select * from t"), [])


class Persistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "db.mini")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("create table T (a integer primary key, b real default 2, c text);"
                         "insert into t (a, c) values (1, 'é'), (2, null);"
                         "update t set b = 1.0 where a = 2; create table e (x text);")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        head = json.loads(lines[1])
        self.assertEqual(head["table"], "T")
        self.assertEqual(head["rows"], 2)
        self.assertEqual(head["columns"][1], {"name": "b", "type": "REAL", "primary_key": False,
                                              "not_null": False, "unique": False, "default": 2})
        self.assertEqual(lines[2], '[1, 2.0, "\\u00e9"]')
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from t"), [(1, 2.0, "é"), (2, 1.0, None)])
        self.assertEqual(db2.columns, ["a", "b", "c"])
        self.assertIsInstance(db2.execute("select b from t")[1][0], float)
        db2.execute("insert into t (a) values (3)")
        self.assertEqual(db2.execute("select b from t where a = 3"), [(2.0,)])

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(connect(self.path).execute("select * from t"), [])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_empty_and_corrupt(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("select 1"), [(1,)])
        for content in ["nope\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table": "t", "columns": [], "rows": 1}\n']:
            with open(self.path, "w") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        with open(self.path, "rb") as f:
            before = f.read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        self.assertEqual(db.execute("select * from t"), [])
        db.execute("begin")
        db.execute("insert into t values (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_pathlike(self):
        db = connect(pathlib.Path(self.path))
        db.execute("create table t (a integer)")
        self.assertTrue(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
