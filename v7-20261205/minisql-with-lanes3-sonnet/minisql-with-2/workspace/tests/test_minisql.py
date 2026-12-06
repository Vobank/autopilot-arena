import json
import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def q(sql, setup=""):
    db = connect()
    if setup:
        db.executescript(setup)
    return db.execute(sql)


class LexSyntax(unittest.TestCase):
    def pos(self, sql, script=False):
        db = connect()
        with self.assertRaises(SQLError) as cm:
            (db.executescript if script else db.execute)(sql)
        return cm.exception.line, cm.exception.column, str(cm.exception)

    def test_positions(self):
        self.assertEqual(self.pos("select 1 $")[:2], (1, 10))
        self.assertEqual(self.pos("select\n  'abc")[:2], (2, 3))
        self.assertEqual(self.pos("select 12abc")[:2], (1, 8))
        self.assertEqual(self.pos("select 1 /* x")[:2], (1, 10))
        self.assertEqual(self.pos("select")[:2], (1, 7))
        self.assertEqual(self.pos("select 1 + -- c\n")[:2], (2, 1))
        self.assertEqual(self.pos("")[:2], (1, 1))
        self.assertEqual(self.pos("select 1 select")[:2], (1, 10))
        self.assertTrue(self.pos("select from")[2].startswith("1:8: "))

    def test_lexical_before_syntax(self):
        self.assertEqual(self.pos("select from from #")[:2], (1, 18))

    def test_numbers_and_comments(self):
        self.assertEqual(q("select 1--2\n"), [(1,)])
        self.assertEqual(q("select 1., .5, 1e3, 2.5E-1"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(q("select 'it''s' /* c */ -- x"), [("it's",)])
        self.assertEqual(q("select 'a\nb'"), [("a\nb",)])
        self.assertEqual(q("select 123456789012345678901234567890 + 1"), [(123456789012345678901234567891,)])

    def test_stray_semicolons_and_multiple(self):
        db = connect()
        self.assertEqual(db.execute(";select 1;;"), [(1,)])
        with self.assertRaises(SQLError):
            db.execute("select 1; select 2")
        self.assertEqual(db.executescript(""), [])
        self.assertEqual(db.executescript("select 1; select 2"), [(2,)])

    def test_script_parses_all_first(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.executescript("create table t(a integer); select from")
        with self.assertRaises(ExecutionError):
            db.execute("select * from t")

    def test_reserved_and_types(self):
        with self.assertRaises(SQLError):
            q("create table select (a integer)")
        db = connect()
        with self.assertRaises(TypeError):
            db.execute(1)
        with self.assertRaises(TypeError):
            db.executescript(None)
        self.assertFalse(issubclass(ExecutionError, ValueError))


class Expressions(unittest.TestCase):
    def test_arith(self):
        self.assertEqual(q("select 7/2, -7/2, -7 % 3, 7 % -3, 7.0/2, 1/0, 1 % 0, 1.5 % 0.0"),
                         [(3, -3, -1, 1, 3.5, None, None, None)])
        self.assertEqual(q("select 1 + 1.0, typeof(1+1), typeof(1+1.0), -(-3), +4"), [(2.0, "integer", "real", 3, 4)])
        with self.assertRaises(ExecutionError):
            q("select 'a' + 1")

    def test_three_valued(self):
        self.assertEqual(q("select null = null, null is null, 1 is not null, null and 0, null or 1, null and 1, "
                           "not null, 0 or null"), [(None, 1, 1, 0, 1, None, None, None)])
        with self.assertRaises(ExecutionError):
            q("select 0 and 'a' < 1")
        with self.assertRaises(ExecutionError):
            q("select 'a' and 1")

    def test_compare_in_between_like(self):
        self.assertEqual(q("select 1 = 1.0, 'a' < 'b', 1 = 2 = 0"), [(1, 1, 1)])
        with self.assertRaises(ExecutionError):
            q("select 1 < 'a'")
        self.assertEqual(q("select 2 in (1, 2), 3 in (1, null), 3 in (1, 2), 3 not in (1, 2), null in (1), "
                           "3 not in (1, null)"), [(1, None, 0, 1, None, None)])
        with self.assertRaises(ExecutionError):
            q("select 1 in (1, 'a')")
        self.assertEqual(q("select 2 between 1 and 3, 2 not between 1 and 3, null between 1 and 2"), [(1, 0, None)])
        self.assertEqual(q("select 'abc' like 'a%', 'abc' like 'a_', 'a\nb' like 'a%b', 'ABC' like 'abc', "
                           "'a.c' like 'a.c', 'abc' like 'a.c', 'x' not like 'y', null like 'a'"),
                         [(1, 0, 1, 0, 1, 0, 1, None)])
        with self.assertRaises(ExecutionError):
            q("select 1 like 'a'")
        self.assertEqual(q("select 'a' || 'b', 'a' || null"),
                         [("ab", None)])
        with self.assertRaises(ExecutionError):
            q("select 'a' || 1")

    def test_functions(self):
        self.assertEqual(q("select upper('aé'), lower('ABé'), length('héé'), abs(-2), abs(-2.5), typeof(null), "
                           "typeof('a'), coalesce(null, null, 3), upper(null)"),
                         [("Aé", "abé", 3, 2, 2.5, "null", "text", 3, None)])
        for bad in ("select upper(1, 2)", "select nosuch(1)", "select abs('a')", "select length(1)",
                    "select count(*, 1) from (select 1)", "select upper(*)"):
            with self.assertRaises((ExecutionError, SQLError)):
                q(bad)
        with self.assertRaises(ExecutionError) as cm:
            q("select upper(1, 2)")
        self.assertEqual(str(cm.exception), "wrong number of arguments to UPPER")
        with self.assertRaises(ExecutionError) as cm:
            q("select Foo(1)")
        self.assertEqual(str(cm.exception), "no such function: Foo")


SETUP = """
create table t (id integer primary key, name text, v real, g text);
insert into t values (1, 'a', 1.5, 'x'), (2, 'b', null, 'y'), (3, 'c', 2.5, 'x'), (4, null, 4, null);
"""


class Select(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.db.executescript(SETUP)

    def test_basic_columns(self):
        db = self.db
        self.assertEqual(db.execute("select ID, name n, v + 1 AS  w, v +  1 from T"), [
            (1, "a", 2.5, 2.5), (2, "b", None, None), (3, "c", 3.5, 3.5), (4, None, 5.0, 5.0)])
        self.assertEqual(db.columns, ["id", "n", "w", "v +  1"])
        db.execute("select * from t")
        self.assertEqual(db.columns, ["id", "name", "v", "g"])
        db.execute("select count(*), SUM(v) from t")
        self.assertEqual(db.columns, ["count(*)", "SUM(v)"])
        with self.assertRaises(ExecutionError):
            db.execute("select nope from t")
        self.assertEqual(db.columns, ["count(*)", "SUM(v)"])
        db.execute("select 1")
        self.assertEqual(db.columns, ["1"])
        db.execute("create table z (a integer)")
        self.assertEqual(db.columns, ["1"])

    def test_where_truthiness(self):
        self.assertEqual(q("select id from t where v", SETUP), [(1,), (3,), (4,)])
        with self.assertRaises(ExecutionError):
            q("select id from t where name", SETUP)

    def test_order_distinct_limit(self):
        db = self.db
        self.assertEqual(db.execute("select name from t order by name"), [(None,), ("a",), ("b",), ("c",)])
        self.assertEqual(db.execute("select name from t order by 1 desc"), [("c",), ("b",), ("a",), (None,)])
        self.assertEqual(db.execute("select g, id from t order by g desc, id desc"),
                         [("y", 2), ("x", 3), ("x", 1), (None, 4)])
        self.assertEqual(db.execute("select id as k from t order by k desc limit 2 offset 1"), [(3,), (2,)])
        self.assertEqual(db.execute("select distinct g from t"), [("x",), ("y",), (None,)])
        self.assertEqual(db.execute("select id from t order by -id limit 1"), [(4,)])
        with self.assertRaises(ExecutionError):
            db.execute("select id from t order by 5")
        with self.assertRaises(ExecutionError):
            db.execute("select id from t order by id + name")
        with self.assertRaises(SQLError):
            db.execute("select id from t offset 1")

    def test_mixed_sort_keys(self):
        db = connect()
        db.executescript("create table m (a integer); insert into m values (1), (2)")
        with self.assertRaises(ExecutionError):
            db.execute("select a from m order by a || 'x'")

    def test_aggregates(self):
        db = self.db
        self.assertEqual(db.execute("select count(*), count(v), sum(v), avg(v), min(name), max(id) from t"),
                         [(4, 3, 8.0, 8.0 / 3, "a", 4)])
        self.assertEqual(db.execute("select sum(id), typeof(sum(id)), avg(id) from t"), [(10, "integer", 2.5)])
        self.assertEqual(q("select count(*), sum(a), min(a) from e", "create table e (a integer)"), [(0, None, None)])
        self.assertEqual(q("select a from e group by a", "create table e (a integer)"), [])
        self.assertEqual(db.execute("select g, count(*) from t group by g order by count(*) desc, g"),
                         [("x", 2), (None, 1), ("y", 1)])
        self.assertEqual(db.execute("select g from t group by g having count(*) > 1"), [("x",)])
        self.assertEqual(db.execute("select count(*) from t having count(*) > 10"), [])
        for bad in ("select name, count(*) from t", "select id from t group by g",
                    "select * from t group by g", "select count(count(*)) from t",
                    "select id from t where count(*) > 1", "select sum(name) from t",
                    "select max(name), max(id) from t group by g having max(name + 1) > 0"):
            with self.assertRaises(ExecutionError, msg=bad):
                db.execute(bad)
        with self.assertRaises(ExecutionError):
            db.execute("select max(id + 'a') from t")
        db2 = connect()
        db2.executescript("create table m (a integer, b text); insert into m values (1, 'a')")
        with self.assertRaises(ExecutionError):
            db2.execute("select a from m group by a, b having min(a) = 'x'")

    def test_group_one_vs_float(self):
        db = connect()
        db.executescript("create table r (x real); insert into r values (1), (1.0), (null), (null)")
        self.assertEqual(db.execute("select x, count(*) from r group by x"), [(1.0, 2), (None, 2)])

    def test_joins(self):
        db = connect()
        db.executescript("""
        create table a (id integer, n text); create table b (aid integer, m text);
        insert into a values (1, 'a1'), (2, 'a2'), (3, 'a3');
        insert into b values (1, 'b1'), (1, 'b2'), (3, 'b3'), (9, 'b9');
        """)
        self.assertEqual(db.execute("select n, m from a join b on a.id = b.aid"),
                         [("a1", "b1"), ("a1", "b2"), ("a3", "b3")])
        self.assertEqual(db.execute("select n, m from a left outer join b on id = aid where 1"),
                         [("a1", "b1"), ("a1", "b2"), ("a2", None), ("a3", "b3")])
        self.assertEqual(db.execute("select x.n, y.* from a as x inner join b y on x.id = y.aid order by y.m desc"),
                         [("a3", 3, "b3"), ("a1", 1, "b2"), ("a1", 1, "b1")])
        self.assertEqual(db.columns, ["n", "aid", "m"])
        db.execute("select * from a join b on 1")
        self.assertEqual(db.columns, ["id", "n", "aid", "m"])
        self.assertEqual(len(db.execute("select * from a join b on 1")), 12)
        self.assertEqual(db.execute("select count(*) from a left join b on a.id = b.aid"), [(4,)])
        for bad in ("select * from a join a on 1", "select id from a join a x on 1", "select a.x from a",
                    "select * from a x join b on a.id = 1", "select z.* from a", "select * from nope",
                    "select * from a join b on id = nonexistent"):
            with self.assertRaises(ExecutionError, msg=bad):
                db.execute(bad)
        db.execute("select * from a x join a y on x.id = y.id")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("select id from a x join a y on 1")
        self.assertEqual(str(cm.exception), "ambiguous column name: id")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("select a.id from a x")
        self.assertEqual(str(cm.exception), "no such column: a.id")

    def test_resolution_on_empty_table(self):
        db = connect()
        db.execute("create table e (a integer)")
        with self.assertRaises(ExecutionError):
            db.execute("select b from e")


class Dml(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def err(self, sql):
        with self.assertRaises(ExecutionError) as cm:
            self.db.execute(sql)
        return str(cm.exception)

    def test_ddl_errors(self):
        db = self.db
        db.execute("create table T (A integer primary key, b text not null default 'x', c real unique default -1)")
        self.assertEqual(self.err("create table t (a integer)"), "table already exists: t")
        db.execute("create table if not exists T (zzz integer)")
        self.assertEqual(self.err("create table u (a integer, A text)"), "duplicate column name: A")
        self.assertEqual(self.err("create table u (a integer primary key, b integer primary key)"),
                         "multiple primary keys for table u")
        self.assertTrue(self.err("create table u (a integer default 1.5)").startswith("type mismatch"))
        self.assertEqual(self.err("drop table nope"), "no such table: nope")
        db.execute("drop table if exists nope")
        db.execute("drop table t")
        self.assertEqual(self.err("select * from t"), "no such table: t")

    def test_insert_rules(self):
        db = self.db
        db.execute("create table T (A integer primary key, b text not null default 'x', c real unique default -1, d integer)")
        db.execute("insert into t (a) values (1)")
        self.assertEqual(db.execute("select * from t"), [(1, "x", -1.0, None)])
        self.assertEqual(self.err("insert into t (a) values (1)"), "UNIQUE constraint failed: T.A")
        self.assertEqual(self.err("insert into t (a, c) values (2, -1)"), "UNIQUE constraint failed: T.c")
        self.assertEqual(self.err("insert into t (a) values (null)"), "NOT NULL constraint failed: T.A")
        self.assertEqual(self.err("insert into t (a, b) values (2, null)"), "NOT NULL constraint failed: T.b")
        self.assertEqual(self.err("insert into t (a) values (2.0)"),
                         "type mismatch for column A: expected INTEGER, got REAL")
        self.assertEqual(self.err("insert into t (a, b) values (2, 5)"),
                         "type mismatch for column b: expected TEXT, got INTEGER")
        self.assertEqual(self.err("insert into t (a, a) values (2, 3)"), "duplicate column name: a")
        self.assertEqual(self.err("insert into t (zz) values (2)"), "no such column: zz")
        self.assertEqual(self.err("insert into t (a, b) values (2)"), "expected 2 values, got 1")
        self.assertEqual(self.err("insert into t values (3, 'x', 0.5)"), "expected 4 values, got 3")
        self.assertEqual(self.err("insert into t (a) values (a)"), "no such column: a")
        # atomic: second row fails, first row not kept
        self.assertEqual(self.err("insert into t (a, c) values (5, 5), (6, 5)"), "UNIQUE constraint failed: T.c")
        self.assertEqual(self.err("insert into t (a, c) values (7, null), (7, null)"), "UNIQUE constraint failed: T.A")
        self.assertEqual(db.execute("select count(*) from t"), [(1,)])
        db.execute("insert into t (a, c, d) values (2, null, 1), (3, null, 2)")
        db.execute("insert into t (a, c) values (4, 1)")
        self.assertEqual(self.err("insert into t (a, c) values (5, 1.0)"), "UNIQUE constraint failed: T.c")
        self.assertEqual(db.execute("select typeof(c) from t where a = 4"), [("real",)])
        self.assertEqual(self.err("insert into t (a) values (count(*))"), "misuse of aggregate function COUNT")

    def test_update_delete(self):
        db = self.db
        db.executescript("create table t (id integer unique, a integer, b integer);"
                         "insert into t values (1, 10, 20), (2, 30, 40), (3, 50, 60)")
        db.execute("update t set id = id + 1")
        self.assertEqual(db.execute("select id from t"), [(2,), (3,), (4,)])
        db.execute("update t set a = b, b = a where id > 2")
        self.assertEqual(db.execute("select a, b from t"), [(10, 20), (40, 30), (60, 50)])
        self.assertEqual(self.err("update t set id = 5"), "UNIQUE constraint failed: t.id")
        self.assertEqual(self.err("update t set a = 'x'"), "type mismatch for column a: expected INTEGER, got TEXT")
        self.assertEqual(self.err("update t set zz = 1"), "no such column: zz")
        self.assertEqual(self.err("update t set a = 1, A = 2"), "duplicate column name: A")
        self.assertEqual(db.execute("select id from t"), [(2,), (3,), (4,)])
        db.execute("delete from t where id = 3")
        self.assertEqual(db.execute("select id from t"), [(2,), (4,)])
        db.execute("delete from t")
        self.assertEqual(db.execute("select id from t"), [])

    def test_transactions(self):
        db = self.db
        self.assertEqual(self.err("commit"), "no transaction is active")
        self.assertEqual(self.err("rollback transaction"), "no transaction is active")
        db.execute("create table t (a integer primary key)")
        db.execute("begin")
        self.assertTrue(db.in_transaction)
        self.assertEqual(self.err("begin transaction"), "cannot start a transaction within a transaction")
        db.execute("insert into t values (1)")
        self.err("insert into t values (1)")
        self.assertTrue(db.in_transaction)
        db.execute("create table u (a integer)")
        db.execute("drop table t")
        db.execute("rollback")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [])
        self.assertEqual(self.err("select * from u"), "no such table: u")
        db.execute("begin")
        db.execute("insert into t values (1)")
        db.execute("commit")
        db.execute("begin")
        db.execute("delete from t")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [(1,)])

    def test_script_partial(self):
        db = self.db
        with self.assertRaises(ExecutionError):
            db.executescript("create table t (a integer); insert into t values ('x'); create table u (a integer)")
        self.assertEqual(db.execute("select * from t"), [])
        self.err("select * from u")


class Persistence(unittest.TestCase):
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
        db.executescript("create table T (A integer primary key, b text not null default 'é', c real default 1);"
                         "insert into T (a, c) values (1, 2), (2, 1.0); create table e (x text)")
        with open(self.path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        head = json.loads(lines[1])
        self.assertEqual(head["table"], "T")
        self.assertEqual(head["rows"], 2)
        self.assertEqual(head["columns"][0], {"name": "A", "type": "INTEGER", "primary_key": True,
                                              "not_null": True, "unique": True, "default": None})
        self.assertEqual(json.loads(lines[3]), [2, "é", 1.0])
        self.assertIn("\\u00e9", lines[1])
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from t"), [(1, "é", 2.0), (2, "é", 1.0)])
        self.assertIsInstance(db2.execute("select c from t")[0][0], float)
        self.assertEqual(db2.execute("select * from e"), [])
        with self.assertRaises(ExecutionError):
            db2.execute("insert into t (a) values (1)")
        self.assertEqual(connect(self.path).execute("select count(*) from t"), [(2,)])

    def test_transactions_write_on_commit(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        before = self.read()
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(self.read(), before)
        db.execute("commit")
        self.assertNotEqual(self.read(), before)

    def test_empty_file_and_corrupt(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("select 1"), [(1,)])
        cases = ["NOPE\n", "MINISQL 1\n{bad\n",
                 'MINISQL 1\n{"table": "t", "columns": [{"name": "a", "type": "INTEGER", "primary_key": false, '
                 '"not_null": false, "unique": false, "default": null}], "rows": 2}\n[1]\n']
        for c in cases:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(c)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        before = self.read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
            self.assertEqual(db.execute("select count(*) from t"), [(0,)])
            db.execute("begin")
            db.execute("insert into t values (2)")
            with self.assertRaises(ExecutionError):
                db.execute("commit")
            self.assertTrue(db.in_transaction)
        self.assertEqual(self.read(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(2,)])

    def test_pathlike(self):
        import pathlib
        db = connect(pathlib.Path(self.path))
        db.execute("create table t (a integer)")
        self.assertTrue(os.path.exists(self.path))


class Robustness(unittest.TestCase):
    def test_deep_nesting(self):
        self.assertEqual(q("select " + "(" * 200 + "1" + ")" * 200), [(1,)])
        self.assertEqual(q("select " + "+".join(["1"] * 1500)), [(1500,)])
        self.assertEqual(q("select " + "not " * 2000 + "1"), [(1,)])

    def test_like_not_exponential(self):
        self.assertEqual(q("select '" + "a" * 60 + "' like '" + "%a" * 30 + " b'"), [(0,)])
        self.assertEqual(q("select 'abcabc' like '%c_b%', 'ab' like '%%%', '' like '%', '' like '_'"), [(1, 1, 1, 0)])

    def test_nan_rejected(self):
        db = connect()
        db.execute("create table r (x real)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into r values (1e999 - 1e999)")

    def test_commit_saves_once(self):
        with tempfile.TemporaryDirectory() as d:
            db = connect(os.path.join(d, "x"))
            db.execute("begin")
            with mock.patch("minisql.storage.save") as m:
                db.execute("commit")
            self.assertEqual(m.call_count, 1)

    def test_corrupt_invariants(self):
        col = '{"name": "a", "type": "INTEGER", "primary_key": true, "not_null": true, "unique": true, "default": null}'
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x")
            with open(path, "w") as f:
                f.write('MINISQL 1\n{"table": "t", "columns": [%s], "rows": 2}\n[1]\n[1]\n' % col)
            with self.assertRaises(ExecutionError):
                connect(path)


if __name__ == "__main__":
    unittest.main()
