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

    def err(self, sql, msg=None, cls=ExecutionError):
        with self.assertRaises(cls) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)
        return cm.exception


class TestLexSyntax(Base):
    def test_positions(self):
        e = self.err("select 1 +", cls=SQLError)
        self.assertEqual((e.line, e.column), (1, 11))
        e = self.err("select\n  1 -- c\n  $", cls=SQLError)
        self.assertEqual((e.line, e.column), (3, 3))
        self.assertTrue(str(e).startswith("3:3: "))
        self.assertEqual(self.err("select 12abc", cls=SQLError).column, 8)
        self.assertEqual(self.err("select 'abc", cls=SQLError).column, 8)
        self.assertEqual(self.err("select 1 /* x", cls=SQLError).column, 10)

    def test_lex_before_syntax(self):
        self.assertEqual(self.err("select from from @", cls=SQLError).column, 18)

    def test_single_statement(self):
        self.assertEqual(self.q("select 1;"), [(1,)])
        self.assertEqual(self.err("select 1; select 2", cls=SQLError).column, 11)
        self.err("  ;", cls=SQLError)

    def test_numbers_and_strings(self):
        self.assertEqual(self.q("select 1--2\n"), [(1,)])
        self.assertEqual(self.q("select 1., .5, 1e3, 2.5E-1, 'it''s'"), [(1.0, 0.5, 1000.0, 0.25, "it's")])
        self.assertEqual(self.q("select 123456789012345678901234567890 + 1"), [(123456789012345678901234567891,)])

    def test_script_parses_all_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("create table t(a integer); select from;")
        self.err("select * from t", "no such table: t")
        self.assertEqual(self.db.executescript(";;"), [])
        self.assertEqual(self.db.executescript(
            "create table t(a integer); insert into t values (4); select a from t"), [(4,)])

    def test_deep_nesting_is_sql_error(self):
        self.err("SELECT " + "(" * 500 + "1" + ")" * 500, cls=SQLError)

    def test_like_is_linear(self):
        self.assertEqual(self.q("select '" + "a" * 60 + "' like '%a%a%a%a%a%a%a%a%a%a%b'"), [(0,)])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.db.execute(1)


class TestExpressions(Base):
    def test_arith(self):
        self.assertEqual(self.q("select 7/2, -7/2, -7%3, 7%-3, 7.0/2, 1/0, 1%0.0, 2+3*4"),
                         [(3, -3, -1, 1, 3.5, None, None, 14)])
        self.assertEqual(self.q("select -5.5 % 2"), [(-1.5,)])

    def test_logic(self):
        self.assertEqual(self.q("select NULL AND 0, NULL AND 1, NULL OR 1, NULL OR 0, NOT NULL, 1 = 1.0, NULL = NULL"),
                         [(0, None, 1, None, None, 1, None)])
        self.err("select 0 AND 'a' < 1")
        self.err("select 'a' and 1")

    def test_in_between_like(self):
        self.assertEqual(self.q("select 1 in (2, NULL), 1 in (1, NULL), 3 not in (1,2), NULL in (1), "
                                "2 between 1 and 3, 2 not between 1 and 3"), [(None, 1, 1, None, 1, 0)])
        self.assertEqual(self.q("select 'abc' like 'a%', 'abc' like 'a_', 'a\nb' like 'a%', 'ABC' like 'abc', "
                                "NULL like 'a'"), [(1, 0, 1, 0, None)])
        self.err("select 1 like '1'")
        self.err("select 1 in (1, 'a')")

    def test_functions(self):
        self.assertEqual(self.q("select upper('aé'), lower('AÉ'), length('aé'), abs(-3), abs(-1.5), "
                                "typeof(1), typeof(1.0), typeof('a'), typeof(NULL), coalesce(NULL, NULL, 3), "
                                "'a' || 'b', 'a' || NULL"),
                         [("Aé", "aÉ", 2, 3, 1.5, "integer", "real", "text", "null", 3, "ab", None)])
        self.err("select upper(1, 2)", "wrong number of arguments to UPPER")
        self.err("select foo(1)", "no such function: foo")
        self.err("select 1 || 2")
        self.err("select sum(1) where count(*) > 1")
        self.err("select sum(count(*))", "misuse of aggregate function COUNT")


class TestTables(Base):
    def test_ddl_errors(self):
        self.q("create table T (a integer primary key, b text not null default 'x', c real unique)")
        self.err("create table t (a integer)", "table already exists: t")
        self.q("create table if not exists t (a integer)")
        self.err("create table u (a integer, A text)", "duplicate column name: A")
        self.err("create table u (a integer primary key, b integer primary key)",
                 "multiple primary keys for table u")
        self.err("create table u (a integer default 1.5)", "type mismatch for column a: expected INTEGER, got REAL")
        self.err("drop table nope", "no such table: nope")
        self.q("drop table if exists nope")
        self.q("drop table t")

    def test_insert_checks(self):
        self.q("create table t (a integer primary key, b text not null default 'x', c real)")
        self.q("insert into t (a, c) values (1, 2)")
        self.assertEqual(self.q("select * from t"), [(1, "x", 2.0)])
        self.assertIsInstance(self.q("select c from t")[0][0], float)
        self.err("insert into t values (2, 'y')", "expected 3 values, got 2")
        self.err("insert into t (a, a) values (1, 1)", "duplicate column name: a")
        self.err("insert into t (z) values (1)", "no such column: z")
        self.err("insert into t values (3.0, 'a', 1)", "type mismatch for column a: expected INTEGER, got REAL")
        self.err("insert into t values (3, NULL, 1)", "NOT NULL constraint failed: t.b")
        self.err("insert into t values (1, 'a', 1)", "UNIQUE constraint failed: t.a")
        self.err("insert into t values (5, 'a', 1), (5, 'b', 1)", "UNIQUE constraint failed: t.a")
        self.assertEqual(len(self.q("select * from t")), 1)  # atomic

    def test_unique_nulls_and_float(self):
        self.q("create table t (a real unique)")
        self.q("insert into t values (NULL), (NULL), (1)")
        self.err("insert into t values (1.0)", "UNIQUE constraint failed: t.a")

    def test_update_delete(self):
        self.q("create table t (id integer unique, a integer, b integer)")
        self.q("insert into t values (1, 1, 2), (2, 3, 4), (3, 5, 6)")
        self.q("update t set id = id + 1")
        self.q("update t set a = b, b = a where id > 2")
        self.assertEqual(self.q("select * from t"), [(2, 1, 2), (3, 4, 3), (4, 6, 5)])
        self.err("update t set id = 5", "UNIQUE constraint failed: t.id")
        self.err("update t set a = 'x'")
        self.err("update t set a = 1, A = 2", "duplicate column name: A")
        self.q("delete from t where a > 4")
        self.assertEqual(len(self.q("select * from t")), 2)
        self.q("delete from t")
        self.assertEqual(self.q("select * from t"), [])


class TestSelect(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            create table e (id integer primary key, name text, dept integer, sal real);
            create table d (id integer primary key, title text);
            insert into e values (1,'ann',1,10),(2,'bob',1,20),(3,'cy',2,NULL),(4,'di',NULL,5);
            insert into d values (1,'eng'),(2,'ops'),(3,'hr');""")

    def test_columns(self):
        self.q("select ID, name n, sal + 1, count( * ) from e group by id, name, sal")
        self.assertEqual(self.db.columns, ["id", "n", "sal + 1", "count( * )"])
        self.q("select e.*, d.title from e join d on e.dept = d.id")
        self.assertEqual(self.db.columns, ["id", "name", "dept", "sal", "title"])
        self.err("select nope from e")
        self.assertEqual(self.db.columns, ["id", "name", "dept", "sal", "title"])

    def test_joins(self):
        self.assertEqual(self.q("select e.name, d.title from e left join d on e.dept = d.id"),
                         [("ann", "eng"), ("bob", "eng"), ("cy", "ops"), ("di", None)])
        self.assertEqual(self.q("select x.name from e x inner join d on x.dept = d.id where d.id = 2"), [("cy",)])
        self.err("select id from e join d on e.dept = d.id", "ambiguous column name: id")
        self.err("select e.name from e x", "no such column: e.name")
        self.err("select * from e join e on 1")
        self.err("select * from nope", "no such table: nope")

    def test_aggregates(self):
        self.assertEqual(self.q("select count(*), count(sal), sum(sal), avg(sal), min(name), max(sal) from e"),
                         [(4, 3, 35.0, 35.0 / 3, "ann", 20.0)])
        self.assertEqual(self.q("select count(*), sum(id), min(id) from e where id > 99"), [(0, None, None)])
        self.assertEqual(self.q("select dept, count(*) from e where id > 99 group by dept"), [])
        self.assertEqual(self.q("select dept, count(*) c from e group by dept having count(*) > 0 order by dept"),
                         [(None, 1), (1, 2), (2, 1)])
        self.assertEqual(self.q("select sum(id) from e"), [(10,)])
        self.err("select name, count(*) from e")
        self.err("select dept + 1 from e group by dept + 1")
        self.err("select min(name + 1) from e")
        self.err("select min(id) from e where sum(id) > 1")

    def test_order_limit_distinct(self):
        self.assertEqual(self.q("select name from e order by sal"), [("cy",), ("di",), ("ann",), ("bob",)])
        self.assertEqual(self.q("select name from e order by sal desc"), [("bob",), ("ann",), ("di",), ("cy",)])
        self.assertEqual(self.q("select name n from e order by n desc limit 2 offset 1"), [("cy",), ("bob",)])
        self.assertEqual(self.q("select dept from e order by 1 desc"), [(2,), (1,), (1,), (None,)])
        self.assertEqual(self.q("select distinct dept from e order by dept"), [(None,), (1,), (2,)])
        self.err("select name from e order by 3", "ORDER BY position 3 out of range")
        self.err("select 1 from e order by name + 1")
        self.err("select 1 offset 1", cls=SQLError)

    def test_no_from(self):
        self.assertEqual(self.q("select 1 + 1 as two"), [(2,)])
        self.assertEqual(self.db.columns, ["two"])


class TestTransactions(Base):
    def test_rollback_and_errors(self):
        self.q("create table t (a integer unique)")
        self.q("begin")
        self.assertTrue(self.db.in_transaction)
        self.err("begin", "cannot start a transaction within a transaction")
        self.q("insert into t values (1)")
        self.err("insert into t values (1)")
        self.q("create table u (b integer)")
        self.q("drop table t")
        self.q("rollback transaction")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("select * from t"), [])
        self.err("select * from u")
        self.err("commit", "no transaction is active")
        self.err("rollback", "no transaction is active")

    def test_close_rolls_back(self):
        self.q("create table t (a integer)")
        self.q("begin")
        self.q("insert into t values (1)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("select * from t"), [])


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "x.db")

    def tearDown(self):
        self.dir.cleanup()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("create table T (A integer primary key, b real default 1, c text); "
                         "insert into T (a, b, c) values (1, 2.0, 'é'), (2, 3, NULL)")
        with open(self.path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertIn('"rows": 2', lines[1])
        self.assertEqual(lines[-1], "")
        self.assertIn("\\u00e9", lines[2])
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from T"), [(1, 2.0, "é"), (2, 3.0, None)])
        self.assertIsInstance(db2.execute("select b from T")[0][0], float)
        self.assertEqual(db2.tables["t"].name, "T")
        self.assertEqual(db2.tables["t"].columns[1].default, 1.0)

    def test_transaction_writes_on_commit_only(self):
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
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
        self.assertEqual(db.execute("select * from t"), [])
        self.assertEqual(os.listdir(self.dir.name), ["x.db"])
        db.execute("begin")
        db.execute("insert into t values (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_corrupt(self):
        for content in ["bogus\n", "MINISQL 1\nnot json\n",
                        'MINISQL 1\n{"table": "t", "columns": [], "rows": 1}\n',
                        'MINISQL 1\n{"table": "t", "columns": [{"name": "a", "type": "INTEGER", '
                        '"primary_key": true, "not_null": true, "unique": true, "default": null}], '
                        '"rows": 2}\n[1]\n[1]\n']:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("select 1"), [(1,)])


if __name__ == "__main__":
    unittest.main()
