import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def fresh(script=""):
    db = connect()
    if script:
        db.executescript(script)
    return db


class LexerParserTests(unittest.TestCase):
    def pos(self, sql):
        with self.assertRaises(SQLError) as cm:
            connect().execute(sql)
        return cm.exception.line, cm.exception.column, str(cm.exception)

    def test_positions(self):
        self.assertEqual(self.pos("select 1 +")[:2], (1, 11))
        self.assertEqual(self.pos("select\n  @")[:2], (2, 3))
        self.assertEqual(self.pos("select 1abc")[:2], (1, 8))
        self.assertEqual(self.pos("select 'x\ny")[:2], (1, 8))
        self.assertEqual(self.pos("select 1 /* c")[:2], (1, 10))
        self.assertEqual(self.pos("select 1 select")[:2], (1, 10))
        self.assertEqual(self.pos("")[:2], (1, 1))
        self.assertEqual(self.pos("-- hi\n")[:2], (2, 1))
        self.assertTrue(self.pos("select from")[2].startswith("1:8: "))

    def test_lexical_error_first(self):
        self.assertEqual(self.pos("select from from @")[:2], (1, 18))

    def test_literals(self):
        db = connect()
        self.assertEqual(db.execute("select 1., .5, 1e3, 2.5E-1, 'it''s', 1--2"),
                         [(1.0, 0.5, 1000.0, 0.25, "it's", 1)])
        self.assertEqual(db.execute("select 10 != 11;"), [(1,)])
        self.assertEqual(db.execute(";; select 1 ;;"), [(1,)])

    def test_script_parses_first(self):
        db = fresh("create table t(a integer)")
        with self.assertRaises(SQLError):
            db.executescript("insert into t values (1); select from")
        self.assertEqual(db.execute("select count(*) from t"), [(0,)])
        self.assertEqual(db.executescript(""), [])
        self.assertEqual(db.executescript("insert into t values (1); select a from t"), [(1,)])

    def test_types(self):
        with self.assertRaises(TypeError):
            connect().execute(5)
        self.assertTrue(issubclass(SQLError, ValueError))
        self.assertFalse(issubclass(ExecutionError, ValueError))


class ExprTests(unittest.TestCase):
    def q(self, sql):
        return connect().execute(sql)[0][0]

    def test_arith(self):
        self.assertEqual(self.q("select 7/2"), 3)
        self.assertEqual(self.q("select -7/2"), -3)
        self.assertEqual(self.q("select -7 % 3"), -1)
        self.assertEqual(self.q("select 7.5 % 2"), 1.5)
        self.assertIsNone(self.q("select 1/0"))
        self.assertIsNone(self.q("select 1 % 0.0"))
        self.assertIsInstance(self.q("select 1 + 1.0"), float)
        self.assertEqual(self.q("select 10000000000000000000000 + 1"), 10000000000000000000001)

    def test_logic(self):
        self.assertIsNone(self.q("select NULL = NULL"))
        self.assertEqual(self.q("select NULL AND 0"), 0)
        self.assertEqual(self.q("select NULL OR 1"), 1)
        self.assertIsNone(self.q("select NOT NULL"))
        with self.assertRaises(ExecutionError):
            self.q("select 0 AND 'a' < 1")
        self.assertEqual(self.q("select 1 = 1 = 1"), 1)

    def test_in_between_like(self):
        self.assertIsNone(self.q("select 1 in (2, NULL)"))
        self.assertEqual(self.q("select 1 in (1, NULL)"), 1)
        self.assertEqual(self.q("select 3 not in (1, 2)"), 1)
        self.assertEqual(self.q("select 2 between 1 and 3"), 1)
        self.assertEqual(self.q("select 'a\nb' like 'a%b'"), 1)
        self.assertEqual(self.q("select 'abc' like 'a_'"), 0)
        self.assertEqual(self.q("select 'a' || 'b' like 'AB'"), 0)
        with self.assertRaises(ExecutionError):
            self.q("select 1 in ('a')")

    def test_functions(self):
        self.assertEqual(self.q("select upper('aé')"), "Aé")
        self.assertEqual(self.q("select typeof(1.5)"), "real")
        self.assertEqual(self.q("select coalesce(NULL, NULL, 3)"), 3)
        self.assertEqual(self.q("select length('héé')"), 3)
        for bad in ("select upper(1, 2)", "select nope(1)", "select abs('x')",
                    "select sum(count(1))", "select 1 where count(*)"):
            with self.assertRaises((ExecutionError, SQLError)):
                self.q(bad)
        with self.assertRaises(ExecutionError) as cm:
            self.q("select upper()")
        self.assertEqual(str(cm.exception), "wrong number of arguments to UPPER")


class DmlTests(unittest.TestCase):
    def test_constraints(self):
        db = fresh("create table t(id integer primary key, n text not null, r real unique default 1)")
        db.execute("insert into t(id, n) values (1, 'a')")
        cases = {
            "insert into t values (1, 'b', 2)": "UNIQUE constraint failed: t.id",
            "insert into t(id) values (2)": "NOT NULL constraint failed: t.n",
            "insert into t values (2, 'b', 1.0)": "UNIQUE constraint failed: t.r",
            "insert into t values (2.0, 'b', 5)": "type mismatch for column id: expected INTEGER, got REAL",
            "insert into t values (2, 'b')": "expected 3 values, got 2",
            "insert into t(id, ID) values (2, 3)": "duplicate column name: ID",
            "insert into t(zz) values (2)": "no such column: zz",
        }
        for sql, msg in cases.items():
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        self.assertEqual(db.execute("select * from t"), [(1, "a", 1.0)])

    def test_atomic_insert(self):
        db = fresh("create table t(id integer unique)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (1), (2), (1)")
        self.assertEqual(db.execute("select * from t"), [])

    def test_update(self):
        db = fresh("create table t(id integer unique, a integer, b integer);"
                   "insert into t values (1,10,20),(2,11,21),(3,12,22)")
        db.execute("update t set id = id + 1")
        db.execute("update t set a = b, b = a where id > 2")
        self.assertEqual(db.execute("select * from t"), [(2, 10, 20), (3, 21, 11), (4, 22, 12)])
        with self.assertRaises(ExecutionError):
            db.execute("update t set id = 1")
        self.assertEqual(db.execute("select id from t"), [(2,), (3,), (4,)])

    def test_delete_and_ddl(self):
        db = fresh("create table T(a integer); insert into t values (1),(2)")
        db.execute("delete from t where a = 1")
        self.assertEqual(db.execute("select a from T"), [(2,)])
        db.execute("delete from t")
        self.assertEqual(db.execute("select a from t"), [])
        with self.assertRaises(ExecutionError) as cm:
            db.execute("create table t(b integer)")
        self.assertEqual(str(cm.exception), "table already exists: t")
        db.execute("create table if not exists t(b integer)")
        db.execute("drop table t")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("drop table T")
        self.assertEqual(str(cm.exception), "no such table: T")
        db.execute("drop table if exists t")
        with self.assertRaises(ExecutionError):
            db.execute("create table x(a integer primary key, b integer primary key)")
        with self.assertRaises(ExecutionError):
            db.execute("create table x(a integer default 'z')")


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.db = fresh("""
            create table a(id integer, g text, v integer);
            insert into a values (1,'x',5),(2,'y',NULL),(3,'x',7),(4,NULL,1);
            create table b(id integer, w text);
            insert into b values (1,'p'),(1,'q'),(3,'r');
        """)

    def test_join(self):
        rows = self.db.execute("select a.id, w from a left join b on a.id = b.id order by a.id desc")
        self.assertEqual(rows, [(4, None), (3, "r"), (2, None), (1, "p"), (1, "q")])
        rows = self.db.execute("select x.id, w from a x inner join b y on x.id = y.id")
        self.assertEqual(rows, [(1, "p"), (1, "q"), (3, "r")])
        with self.assertRaises(ExecutionError):
            self.db.execute("select id from a join b on a.id = b.id")  # ambiguous
        with self.assertRaises(ExecutionError):
            self.db.execute("select a.id from a join a on 1")

    def test_group(self):
        self.assertEqual(self.db.execute("select g, count(*), sum(v), avg(v) from a group by g"),
                         [("x", 2, 12, 6.0), ("y", 1, None, None), (None, 1, 1, 1.0)])
        self.assertEqual(self.db.execute("select g from a group by g having count(*) > 1"), [("x",)])
        self.assertEqual(self.db.execute("select count(*), max(v) from a where id > 100"), [(0, None)])
        self.assertEqual(self.db.execute("select g from a where id > 100 group by g"), [])
        with self.assertRaises(ExecutionError):
            self.db.execute("select id from a group by g")
        with self.assertRaises(ExecutionError):
            self.db.execute("select * from a where count(*) > 1")

    def test_order_distinct_limit(self):
        self.assertEqual(self.db.execute("select v from a order by v"), [(None,), (1,), (5,), (7,)])
        self.assertEqual(self.db.execute("select v from a order by v desc"), [(7,), (5,), (1,), (None,)])
        self.assertEqual(self.db.execute("select distinct g from a order by 1 desc limit 2"),
                         [("y",), ("x",)])
        self.assertEqual(self.db.execute("select v as q from a order by q limit 2 offset 1"),
                         [(1,), (5,)])
        self.assertEqual(self.db.execute("select id from a order by g, id desc"),
                         [(4,), (3,), (1,), (2,)])
        with self.assertRaises(ExecutionError) as cm:
            self.db.execute("select id from a order by 3")
        self.assertEqual(str(cm.exception), "ORDER BY position 3 out of range")
        with self.assertRaises(ExecutionError):
            self.db.execute("select id from a order by g + 1")

    def test_columns(self):
        self.db.execute("select ID, count( * ), v + /* c */ 1 , 1 as one from a group by ID, v")
        self.assertEqual(self.db.columns, ["id", "count( * )", "v + /* c */ 1", "one"])
        self.db.execute("select * from a")
        self.assertEqual(self.db.columns, ["id", "g", "v"])
        with self.assertRaises(ExecutionError):
            self.db.execute("select nope from a")
        self.assertEqual(self.db.columns, ["id", "g", "v"])


class TransactionTests(unittest.TestCase):
    def test_rollback(self):
        db = fresh("create table t(a integer)")
        db.execute("begin")
        self.assertTrue(db.in_transaction)
        db.execute("insert into t values (1)")
        db.execute("create table u(a integer)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values ('x')")
        self.assertTrue(db.in_transaction)
        with self.assertRaises(ExecutionError):
            db.execute("begin transaction")
        db.execute("rollback")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [])
        with self.assertRaises(ExecutionError):
            db.execute("select * from u")
        for stmt in ("commit", "rollback"):
            with self.assertRaises(ExecutionError) as cm:
                db.execute(stmt)
            self.assertEqual(str(cm.exception), "no transaction is active")

    def test_close_rolls_back(self):
        db = fresh("create table t(a integer)")
        db.execute("begin")
        db.execute("drop table t")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.mini")

    def tearDown(self):
        self.dir.cleanup()

    def test_roundtrip(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("create table T(Id integer primary key, r real default 2, s text default 'x');"
                         "insert into t(id) values (1), (2); insert into t values (3, 1.0, NULL)")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        self.assertIn('"rows": 3', lines[1])
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from t"),
                         [(1, 2.0, "x"), (2, 2.0, "x"), (3, 1.0, None)])
        self.assertEqual(db2.execute("select typeof(r) from t where id = 3"), [("real",)])
        self.assertEqual(db2.execute("select T.Id from t"), [(1,), (2,), (3,)])
        self.assertEqual(db2.columns, ["Id"])
        with self.assertRaises(ExecutionError):
            db2.execute("insert into t(id) values (1)")

    def test_transaction_writes_on_commit(self):
        db = connect(self.path)
        db.execute("create table t(a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(connect(self.path).execute("select * from t"), [])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_write_failure_undoes(self):
        db = connect(self.path)
        db.execute("create table t(a integer)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
        self.assertEqual(db.execute("select * from t"), [])
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("begin")
        db.execute("insert into t values (2)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(2,)])

    def test_corrupt_and_empty(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("select 1"), [(1,)])
        col = ('{"name": "a", "type": "INTEGER", "primary_key": false, '
               '"not_null": false, "unique": false, "default": null}')
        bad = ["garbage\n", "MINISQL 1\n{nope\n",
               'MINISQL 1\n{"table": "t", "columns": [' + col + '], "rows": 2}\n[1]\n']
        for text in bad:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))


class RegressionTests(unittest.TestCase):
    def test_names_resolved_before_joins_run(self):
        db = fresh("create table a(x integer); create table b(y text);"
                   "insert into a values (1); insert into b values ('q')")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("select * from a join b on a.x = b.y where nosuch = 1")
        self.assertEqual(str(cm.exception), "no such column: nosuch")

    def test_deep_nesting_is_clean_error(self):
        with self.assertRaises(ExecutionError):
            connect().execute("SELECT " + "(" * 5000 + "1" + ")" * 5000)

    def test_long_chains(self):
        db = connect()
        self.assertEqual(db.execute("SELECT " + "1+" * 1500 + "1"), [(1501,)])
        self.assertEqual(db.execute("SELECT 1 WHERE " + "0 OR " * 1500 + "1"), [(1,)])

    def test_invalid_paths(self):
        for bad in (5, b"x.db", "", "a\0b"):
            with self.assertRaises(ExecutionError):
                connect(bad)

    def test_like_is_linear(self):
        db = connect()
        self.assertEqual(db.execute("SELECT '" + "a" * 60 + "' LIKE '" + "%a" * 10 + "%b'"), [(0,)])

    def test_nan_is_null(self):
        self.assertEqual(connect().execute("SELECT 1e999 / 1e999"), [(None,)])
        db = fresh("create table t(x real); insert into t values (1e999), (-1e999)")
        self.assertEqual(db.execute("select sum(x), avg(x) from t"), [(None, None)])
        self.assertEqual(connect().execute("SELECT 1e999 - 1e999"), [(None,)])

    def test_loader_rejects_nan(self):
        col = ('{"name": "a", "type": "REAL", "primary_key": false, "not_null": false, '
               '"unique": false, "default": null}')
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x")
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(chr(10).join(['MINISQL 1', '{"table": "t", "columns": [' + col + '], "rows": 1}', '[NaN]']) + chr(10))
            with self.assertRaises(ExecutionError):
                connect(path)

    def test_loader_validates_constraints(self):
        nl = chr(10)
        col = ('{"name": "a", "type": "INTEGER", "primary_key": false, "not_null": false, '
               '"unique": true, "default": %s}')
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x")
            for default, rows in (("null", ["[1]", "[1]"]), ('"x"', [])):
                text = nl.join(["MINISQL 1", '{"table": "t", "columns": [' + col % default
                                + '], "rows": %d}' % len(rows)] + rows) + nl
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
                with self.assertRaises(ExecutionError) as cm:
                    connect(path)
                self.assertTrue(str(cm.exception).startswith("corrupt database file"))


if __name__ == "__main__":
    unittest.main()
