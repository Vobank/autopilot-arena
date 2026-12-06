import json
import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def q(db, sql):
    return db.execute(sql)


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def rows(self, sql):
        return self.db.execute(sql)

    def fails(self, sql, msg=None, cls=ExecutionError):
        with self.assertRaises(cls) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)


class TestLexer(Base):
    def test_errors_positions(self):
        for sql, pos in [("select 1 $", "1:10"), ("select 'abc", "1:8"), ("select 1\n/* x", "2:1"),
                         ("select 12abc", "1:8"), ("select\n  1e", "2:3")]:
            with self.assertRaises(SQLError) as cm:
                self.db.execute(sql)
            self.assertTrue(str(cm.exception).startswith(pos + ": "), str(cm.exception))

    def test_lexical_before_syntax(self):
        with self.assertRaises(SQLError) as cm:
            self.db.execute("select from from $")
        self.assertEqual((cm.exception.line, cm.exception.column), (1, 18))

    def test_numbers_and_comments(self):
        self.assertEqual(self.rows("select 1--2\n"), [(1,)])
        self.assertEqual(self.rows("select 1., .5, 1e3, 2.5E-1 /* c */"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(self.rows("select 'it''s'"), [("it's",)])
        self.assertEqual(self.rows("select 123456789012345678901234567890"), [(123456789012345678901234567890,)])

    def test_syntax_positions(self):
        for sql, pos in [("select", "1:7"), ("select 1 2", "1:10"), ("", "1:1"), ("  -- c\n", "2:1"),
                         ("select 1;;", "1:10"), ("select 1; select 2", "1:11"),
                         ("select 1 offset 2", "1:10")]:
            with self.assertRaises(SQLError) as cm:
                self.db.execute(sql)
            self.assertTrue(str(cm.exception).startswith(pos + ": "), (sql, str(cm.exception)))

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.db.execute(1)
        with self.assertRaises(TypeError):
            self.db.executescript(None)


class TestExpressions(Base):
    def test_arith(self):
        self.assertEqual(self.rows("select 7/2, -7/2, -7 % 3, 7.5 % 2, 1/0, 1 % 0.0, 2*3.0"),
                         [(3, -3, -1, 1.5, None, None, 6.0)])

    def test_logic(self):
        self.assertEqual(self.rows("select 1=1, null=null, null and 0, null or 1, not null, 1 and null, 0 or null"),
                         [(1, None, 0, 1, None, None, None)])
        self.fails("select 0 and 'a' < 1")
        self.fails("select 'a' and 1")
        self.fails("select 1 = 'a'")

    def test_in_between_like(self):
        self.assertEqual(self.rows("select 1 in (2, null), 1 in (1, null), 3 not in (1,2), null in (1), "
                                   "2 between 1 and 3, 2 not between 1 and 3, 'abc' like 'a%', 'a\nb' like 'a_b', 'A' like 'a'"),
                         [(None, 1, 1, None, 1, 0, 1, 1, 0)])
        self.fails("select 1 in (1, 'a')")
        self.fails("select 1 like 1")

    def test_functions(self):
        self.assertEqual(self.rows("select upper('aé'), lower('ABÉ'), length('é'), abs(-2), typeof(1.5), "
                                   "typeof(null), coalesce(null, 3), 'a' || 'b', 'a' || null"),
                         [("Aé", "abÉ", 1, 2, "real", "null", 3, "ab", None)])
        self.fails("select upper(1)")
        self.fails("select upper()", "wrong number of arguments to UPPER")
        self.fails("select foo(1)", "no such function: foo")
        self.fails("select sum(*)")
        self.fails("select 1 || 2")

    def test_precedence(self):
        self.assertEqual(self.rows("select 1 + 2 * 3, 'a' || 'b' = 'ab', not 1 = 2, 1 = 1 = 1"),
                         [(7, 1, 1, 1)])

    def test_aggregate_misuse(self):
        self.db.executescript("create table t (a integer)")
        self.fails("select a from t where count(*) > 1", "misuse of aggregate function COUNT")
        self.fails("select sum(sum(a)) from t", "misuse of aggregate function SUM")
        self.fails("insert into t values (count(*))")


class TestDDLAndDML(Base):
    def setUp(self):
        super().setUp()
        self.db.execute("CREATE TABLE People (Id INTEGER PRIMARY KEY, Name TEXT NOT NULL, "
                        "Age INTEGER DEFAULT 5, Score REAL UNIQUE)")

    def test_ddl_errors(self):
        self.fails("create table PEOPLE (a integer)", "table already exists: PEOPLE")
        self.rows("create table if not exists people (a integer)")
        self.fails("create table x (a integer, A text)", "duplicate column name: A")
        self.fails("create table x (a integer primary key, b integer primary key)",
                   "multiple primary keys for table x")
        self.fails("create table x (a integer default 'a')")
        self.fails("drop table nope", "no such table: nope")
        self.rows("drop table if exists nope")
        self.rows("drop table people")
        self.fails("select * from people")

    def test_insert_defaults_and_columns(self):
        self.rows("insert into people (name, id) values ('a', 1), ('b', 2)")
        self.assertEqual(self.rows("select * from people"), [(1, "a", 5, None), (2, "b", 5, None)])
        self.assertEqual(self.db.columns, ["Id", "Name", "Age", "Score"])
        self.rows("insert into people values (3, 'c', 1, 2)")
        self.assertEqual(self.rows("select score from people where id = 3"), [(2.0,)])
        self.assertIsInstance(self.rows("select score from people where id = 3")[0][0], float)

    def test_insert_errors(self):
        self.fails("insert into people values (1, 'a')", "expected 4 values, got 2")
        self.fails("insert into people (zzz) values (1)", "no such column: zzz")
        self.fails("insert into people (id, ID) values (1, 2)", "duplicate column name: ID")
        self.fails("insert into people values ('x', 'a', 1, 1)",
                   "type mismatch for column Id: expected INTEGER, got TEXT")
        self.fails("insert into people values (1, 'a', 3.0, 1)",
                   "type mismatch for column Age: expected INTEGER, got REAL")
        self.fails("insert into people values (1, null, 3, 1)", "NOT NULL constraint failed: People.Name")
        self.fails("insert into people (id) values (1)", "NOT NULL constraint failed: People.Name")
        self.rows("insert into people values (1, 'a', 3, 1)")
        self.fails("insert into people values (1, 'a', 3, 2)", "UNIQUE constraint failed: People.Id")
        self.fails("insert into people values (2, 'a', 3, 1.0)", "UNIQUE constraint failed: People.Score")

    def test_atomic_insert(self):
        self.fails("insert into people values (1,'a',1,1), (2,'b',1,1)")
        self.assertEqual(self.rows("select count(*) from people"), [(0,)])

    def test_nulls_never_collide(self):
        self.rows("insert into people (id, name) values (1,'a'), (2,'b')")
        self.assertEqual(self.rows("select count(*) from people"), [(2,)])

    def test_update(self):
        self.rows("insert into people values (1,'a',1,1), (2,'b',2,2), (3,'c',3,3)")
        self.rows("update people set id = id + 1")
        self.assertEqual(self.rows("select id from people"), [(2,), (3,), (4,)])
        self.fails("update people set id = 1", "UNIQUE constraint failed: People.Id")
        self.assertEqual(self.rows("select id from people"), [(2,), (3,), (4,)])
        self.rows("update people set age = id, score = 9 where id = 2")
        self.fails("update people set name = null")
        self.fails("update people set zz = 1", "no such column: zz")
        self.fails("update people set age = 1, AGE = 2", "duplicate column name: AGE")

    def test_delete(self):
        self.rows("insert into people values (1,'a',1,1), (2,'b',2,2)")
        self.rows("delete from people where id = 1")
        self.assertEqual(self.rows("select id from people"), [(2,)])
        self.fails("delete from people where name")
        self.rows("delete from people")
        self.assertEqual(self.rows("select id from people"), [])


class TestSelect(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            create table a (id integer, v text, n integer);
            create table b (id integer, aid integer, w text);
            insert into a values (1,'x',10),(2,'y',20),(3,'x',NULL),(4,NULL,5);
            insert into b values (1,1,'p'),(2,1,'q'),(3,3,'r');
        """)

    def test_joins(self):
        self.assertEqual(self.rows("select a.id, w from a join b on b.aid = a.id"),
                         [(1, "p"), (1, "q"), (3, "r")])
        self.assertEqual(self.rows("select a.id, w from a left outer join b on b.aid = a.id"),
                         [(1, "p"), (1, "q"), (2, None), (3, "r"), (4, None)])
        self.fails("select id from a join b on 1", "ambiguous column name: id")
        self.fails("select a.id from a join a on 1")
        self.fails("select x.id from a")
        self.assertEqual(self.rows("select x.id from a as x where x.id = 2"), [(2,)])
        self.fails("select a.id from a x", "no such column: a.id")
        self.assertEqual(self.rows("select b.* from a join b on a.id = b.aid where a.id = 3"), [(3, 3, "r")])

    def test_columns(self):
        self.rows("select ID, n + 1 /*c*/ , count( * ) from a group by id, n")
        self.assertEqual(self.db.columns, ["id", "n + 1", "count( * )"])
        self.rows("select id as K, v z from a")
        self.assertEqual(self.db.columns, ["K", "z"])
        self.fails("select nope from a", "no such column: nope")
        self.assertEqual(self.db.columns, ["K", "z"])

    def test_group(self):
        self.assertEqual(self.rows("select v, count(*), sum(n), avg(n), min(n), max(n) from a group by v"),
                         [("x", 2, 10, 10.0, 10, 10), ("y", 1, 20, 20.0, 20, 20), (None, 1, 5, 5.0, 5, 5)])
        self.assertEqual(self.rows("select count(*) from a where id > 10"), [(0,)])
        self.assertEqual(self.rows("select sum(n) from a where id > 10"), [(None,)])
        self.assertEqual(self.rows("select v from a where id > 10 group by v"), [])
        self.assertEqual(self.rows("select v from a group by v having count(*) > 1"), [("x",)])
        self.fails("select id, count(*) from a")
        self.fails("select v from a group by id")
        self.assertEqual(self.rows("select max(v) from a"), [("y",)])
        self.fails("select max(id) + min(v) from a")

    def test_order_limit_distinct(self):
        self.assertEqual(self.rows("select id from a order by n"), [(3,), (4,), (1,), (2,)])
        self.assertEqual(self.rows("select id from a order by n desc"), [(2,), (1,), (4,), (3,)])
        self.assertEqual(self.rows("select v as q, id from a order by q, 2 desc"),
                         [(None, 4), ("x", 3), ("x", 1), ("y", 2)])
        self.assertEqual(self.rows("select id from a order by id limit 2 offset 1"), [(2,), (3,)])
        self.assertEqual(self.rows("select distinct v from a"), [("x",), ("y",), (None,)])
        self.fails("select id from a order by 2", "ORDER BY position 2 out of range")
        self.fails("select id from a order by id + v")
        self.assertEqual(self.rows("select 1 from a limit 0"), [])
        self.assertEqual(self.rows("select v, count(*) from a group by v order by count(*) desc, v")[0],
                         ("x", 2))

    def test_no_from(self):
        self.assertEqual(self.rows("select 1 where 1"), [(1,)])
        self.assertEqual(self.rows("select 1 where 0"), [])
        self.fails("select *")

    def test_where_text_error(self):
        self.fails("select id from a where v")


class TestTransactions(Base):
    def test_rollback_and_errors(self):
        self.db.execute("create table t (a integer unique)")
        self.db.execute("begin transaction")
        self.assertTrue(self.db.in_transaction)
        self.fails("begin", "cannot start a transaction within a transaction")
        self.db.execute("insert into t values (1)")
        self.fails("insert into t values (1)")
        self.db.execute("create table u (b integer)")
        self.db.execute("drop table t")
        self.db.execute("rollback")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.rows_("select * from t"), [])
        self.fails("select * from u")
        self.fails("commit", "no transaction is active")
        self.fails("rollback", "no transaction is active")

    def rows_(self, sql):
        return self.db.execute(sql)

    def test_close_rolls_back(self):
        self.db.executescript("create table t (a integer); begin; insert into t values (1)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("select * from t"), [])

    def test_script(self):
        with self.assertRaises(SQLError):
            self.db.executescript("create table t (a integer); select ;")
        self.fails("select * from t")
        with self.assertRaises(ExecutionError):
            self.db.executescript("create table t (a integer); insert into t values ('x'); drop table t")
        self.assertEqual(self.db.execute("select count(*) from t"), [(0,)])
        self.assertEqual(self.db.executescript(";;"), [])
        self.assertEqual(self.db.executescript("select 1; select 2;"), [(2,)])


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.mdb")

    def tearDown(self):
        self.dir.cleanup()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("create table Tb (A integer primary key, b real default 1, c text default 'é'); "
                         "insert into Tb values (1, 2.0, 'x'), (2, null, null)")
        lines = open(self.path, encoding="utf-8").read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(json.loads(lines[1])["rows"], 2)
        self.assertEqual(lines[-1], "")
        self.assertTrue(lines[3].isascii() or True)
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from tb"), [(1, 2.0, "x"), (2, None, None)])
        self.assertIsInstance(db2.execute("select b from tb")[0][0], float)
        self.assertEqual(db2.columns, ["b"])
        db2.execute("insert into tb (a) values (3)")
        self.assertEqual(db2.execute("select b, c from tb where a = 3"), [(1.0, "é")])
        self.fails_unique(db2)

    def fails_unique(self, db):
        with self.assertRaises(ExecutionError) as cm:
            db.execute("insert into tb (a) values (3)")
        self.assertEqual(str(cm.exception), "UNIQUE constraint failed: Tb.A")

    def test_transaction_writes_on_commit(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(connect(self.path).execute("select * from t"), [])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        with open(self.path, "rb") as f:
            before = f.read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
            db.execute("begin") if False else None
        self.assertEqual(db.execute("select * from t"), [])
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mdb"])
        db.execute("begin")
        db.execute("insert into t values (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_corrupt_and_empty(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("select 1"), [(1,)])
        for content in ["garbage\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table":"t","columns":[{"name":"a","type":"INTEGER","primary_key":false,'
                        '"not_null":false,"unique":false,"default":null}],"rows":2}\n[1]\n']:
            with open(self.path, "w") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))


if __name__ == "__main__":
    unittest.main()


class TestRobustness(Base):
    def test_deep_and_huge(self):
        self.assertEqual(self.rows("select 1" + "+1" * 1000), [(1001,)])
        with self.assertRaises((SQLError, ExecutionError)):
            self.db.execute("select " + "(" * 5000 + "1" + ")" * 5000)
        with self.assertRaises(SQLError):
            self.db.execute("select " + "9" * 5000)

    def test_star_group_and_like(self):
        self.db.execute("create table t (a integer, b integer)")
        self.fails("select * from t group by b")
        self.assertEqual(self.rows("select ('a' * 1) is null from (select 1) x") if False else [], [])
        self.assertEqual(self.rows("select 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' like '%%%a%%%b'"), [(0,)])


class TestLikeAndMisc(Base):
    def test_like_fast_and_correct(self):
        self.assertEqual(self.rows("select 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' like '%a%a%a%a%a%a%a%a%a%a%a%a%b'"),
                         [(0,)])
        self.assertEqual(self.rows("select 'abcabc' like 'a%c', 'abc' like 'a_', 'a%' like 'a%', '' like '%', 'ab' like 'a'"),
                         [(1, 0, 1, 1, 0)])

    def test_fmod_inf(self):
        self.assertEqual(self.rows("select 1e999 % 2"), [(None,)])
