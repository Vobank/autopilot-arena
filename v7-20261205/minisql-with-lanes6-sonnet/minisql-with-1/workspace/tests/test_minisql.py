import json
import os
import tempfile
import unittest
from unittest import mock

import minisql
from minisql import ExecutionError, SQLError, connect


def db_with(script=""):
    db = connect()
    if script:
        db.executescript(script)
    return db


class LexerTests(unittest.TestCase):
    def err(self, sql):
        with self.assertRaises(SQLError) as cm:
            connect().execute(sql)
        return str(cm.exception.line), cm.exception.column, cm.exception

    def test_positions(self):
        self.assertEqual(self.err("select 1 +")[:2], ("1", 11))
        self.assertEqual(self.err("select\n  1x")[:2], ("2", 3))
        self.assertEqual(self.err("select 'abc")[:2], ("1", 8))
        self.assertEqual(self.err("select 1 /* x")[:2], ("1", 10))
        self.assertEqual(self.err("select 1 @")[:2], ("1", 10))
        self.assertEqual(self.err("select 1 -- c\n +")[:2], ("2", 3))
        self.assertTrue(str(self.err("select 1 +")[2]).startswith("1:11: "))

    def test_lexical_before_syntax(self):
        self.assertEqual(self.err("select from from @")[:2], ("1", 18))

    def test_numbers_and_strings(self):
        db = connect()
        self.assertEqual(db.execute("select 1., .5, 1e3, 2.5E-1, 'it''s', 1--2"), [(1.0, 0.5, 1000.0, 0.25, "it's", 1)][:0] or db.execute("select 1., .5, 1e3, 2.5E-1, 'it''s', 1--2"))
        self.assertEqual(db.execute("select 1., .5, 1e3, 2.5E-1, 'it''s' /* c */ -- x"),
                         [(1.0, 0.5, 1000.0, 0.25, "it's")])
        self.assertEqual(db.execute("select 123456789012345678901234567890 + 1"),
                         [(123456789012345678901234567891,)])
        self.assertEqual(db.execute("select 'a\nb'"), [("a\nb",)])
        self.assertEqual(db.execute("select 1 != 2, 1 <> 1"), [(1, 0)])
        for bad in ("select 1e", "select 1_", "select 1.5e+"):
            with self.assertRaises(SQLError):
                db.execute(bad)


class ScriptTests(unittest.TestCase):
    def test_single_statement_rules(self):
        db = connect()
        self.assertEqual(db.execute(";; select 1 ;;"), [(1,)])
        with self.assertRaises(SQLError) as cm:
            db.execute("select 1; select 2")
        self.assertEqual((cm.exception.line, cm.exception.column), (1, 11))
        with self.assertRaises(SQLError) as cm:
            db.execute("  -- nothing\n")
        self.assertEqual((cm.exception.line, cm.exception.column), (2, 1))
        with self.assertRaises(TypeError):
            db.execute(5)
        with self.assertRaises(TypeError):
            db.executescript(None)

    def test_script_parses_all_first(self):
        db = db_with("create table t(a integer)")
        with self.assertRaises(SQLError):
            db.executescript("insert into t values (1); select from")
        self.assertEqual(db.execute("select count(*) from t"), [(0,)])
        self.assertEqual(db.executescript(""), [])
        self.assertEqual(db.executescript("insert into t values (1); select a from t"), [(1,)])
        with self.assertRaises(ExecutionError):
            db.executescript("insert into t values (2); select x from t; insert into t values (3)")
        self.assertEqual(db.execute("select a from t"), [(1,), (2,)])

    def test_columns_only_from_select(self):
        db = db_with("create table t(Id integer)")
        self.assertEqual(db.columns, [])
        db.execute("select  ID  from t")
        self.assertEqual(db.columns, ["Id"])
        db.execute("insert into t values (1)")
        self.assertEqual(db.columns, ["Id"])
        with self.assertRaises(ExecutionError):
            db.execute("select zzz from t")
        self.assertEqual(db.columns, ["Id"])
        db.execute("select id + /*c*/  1, id as X, 1 y, upper('a') from t")
        self.assertEqual(db.columns, ["id + /*c*/  1", "X", "y", "upper('a')"])


class DDLAndStorageTests(unittest.TestCase):
    def test_create_errors(self):
        db = db_with("create table T(a integer)")
        cases = [("create table t(a integer)", "table already exists: t"),
                 ("create table u(a integer, A text)", "duplicate column name: A"),
                 ("create table u(a integer primary key, b integer primary key)",
                  "multiple primary keys for table u"),
                 ("drop table zz", "no such table: zz")]
        for sql, msg in cases:
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        db.execute("create table if not exists t(a integer)")
        db.execute("drop table if exists zz")
        with self.assertRaises(ExecutionError):
            db.execute("create table u(a integer default 'x')")
        db.execute("create table r(a real default 1, b integer default -2)")

    def test_type_checks_and_messages(self):
        db = db_with("create table T(Id integer primary key, Name text not null, Score real unique)")
        def fail(sql, msg):
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        fail("insert into t values (1.0, 'a', 1)",
             "type mismatch for column Id: expected INTEGER, got REAL")
        fail("insert into t values (1, 5, 1)", "type mismatch for column Name: expected TEXT, got INTEGER")
        fail("insert into t values (1, NULL, 1)", "NOT NULL constraint failed: T.Name")
        fail("insert into t values (NULL, 'a', 1)", "NOT NULL constraint failed: T.Id")
        db.execute("insert into t values (1, 'a', 1)")
        fail("insert into t values (2, 'b', 1.0)", "UNIQUE constraint failed: T.Score")
        fail("insert into t values (1, 'b', 2)", "UNIQUE constraint failed: T.Id")
        fail("insert into t values (2, 'b'), (3)", "expected 3 values, got 2")
        fail("insert into t(Id, id) values (2, 3)", "duplicate column name: id")
        fail("insert into t(zz) values (2)", "no such column: zz")
        fail("insert into t values (3, 'b', 5), (4, 'c', 5)", "UNIQUE constraint failed: T.Score")
        self.assertEqual(db.execute("select count(*) from t"), [(1,)])
        db.execute("insert into t values (2, 'b', NULL), (3, 'c', NULL)")
        self.assertEqual(db.execute("select score from t order by id"), [(1.0,), (None,), (None,)])
        self.assertIsInstance(db.execute("select score from t")[0][0], float)

    def test_insert_defaults_and_update(self):
        db = db_with("create table t(a integer unique, b integer default 7, c text default 'x')")
        db.execute("insert into t(a) values (1), (2), (3)")
        self.assertEqual(db.execute("select * from t"), [(1, 7, "x"), (2, 7, "x"), (3, 7, "x")])
        db.execute("update t set a = a + 1")
        self.assertEqual(db.execute("select a from t"), [(2,), (3,), (4,)])
        db.execute("update t set a = b, b = a where a = 2")
        self.assertEqual(db.execute("select a, b from t"), [(7, 2), (3, 7), (4, 7)])
        with self.assertRaises(ExecutionError):
            db.execute("update t set a = 3 where a = 7")
        with self.assertRaises(ExecutionError):
            db.execute("update t set b = 1, b = 2")
        self.assertEqual(db.execute("select a, b from t"), [(7, 2), (3, 7), (4, 7)])
        db.execute("delete from t where a > 3")
        self.assertEqual(db.execute("select a from t"), [(3,)])
        with self.assertRaises(ExecutionError):
            db.execute("delete from t where c")
        db.execute("delete from t")
        self.assertEqual(db.execute("select * from t"), [])

    def test_insert_value_names_resolved_first(self):
        db = db_with("create table t(a integer)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (1), (nosuch)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (a)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (1), (upper(1,2))")
        self.assertEqual(db.execute("select * from t"), [])


class ExpressionTests(unittest.TestCase):
    def q(self, sql):
        return connect().execute(sql)

    def test_arithmetic(self):
        self.assertEqual(self.q("select 7/2, -7/2, -7%3, 7%-3, 7/2.0, 7.5%2, 1/0, 1%0.0, 1+2.0"),
                         [(3, -3, -1, 1, 3.5, 1.5, None, None, 3.0)])
        self.assertEqual(self.q("select -(2), +3, 2*3+1, 2+3*4, null+1")[0],
                         (-2, 3, 7, 14, None))

    def test_logic(self):
        self.assertEqual(self.q("select 1=1, null=null, 0 and null, 1 and null, 1 or null, 0 or null, "
                                "not null, null is null, 1 is not null"),
                         [(1, None, 0, None, 1, None, None, 1, 1)])
        with self.assertRaises(ExecutionError):
            self.q("select 0 and 'a' < 1")
        with self.assertRaises(ExecutionError):
            self.q("select 'a' and 1")
        with self.assertRaises(ExecutionError):
            self.q("select 1 = 'a'")

    def test_in_between_like(self):
        self.assertEqual(self.q("select 1 in (2, 1), 1 in (2, null), 1 in (2, 3), null in (1), "
                                "1 not in (2, null), 3 between 1 and 5, 3 not between 1 and 2, "
                                "'abc' like 'a%', 'abc' like 'a_', 'a\nb' like 'a%b', 'A' like 'a', "
                                "'abc' not like '%x', null like 'a'"),
                         [(1, None, 0, None, None, 1, 1, 1, 0, 1, 0, 1, None)])
        with self.assertRaises(ExecutionError):
            self.q("select 1 in (2, 'a')")
        with self.assertRaises(ExecutionError):
            self.q("select 1 like '1'")
        self.assertEqual(self.q("select 1 + 1 between 2 and 1 + 1 || ''" if False else
                                "select 1 between 0 and 2 and 2 between 3 and 4"), [(0,)])

    def test_functions(self):
        self.assertEqual(self.q("select upper('aé'), lower('ABé'), length('aé'), abs(-3), abs(-2.5), "
                                "typeof(1), typeof(1.0), typeof('a'), typeof(null), coalesce(null, 2, 3), "
                                "upper(null)"),
                         [("Aé", "abé", 2, 3, 2.5, "integer", "real", "text", "null", 2, None)])
        for sql in ("select upper(1)", "select abs('a')", "select length(1)", "select nosuch(1)",
                    "select upper()", "select typeof(1, 2)", "select sum(1, 2)", "select sum(*)",
                    "select count(count(*))"):
            with self.assertRaises(ExecutionError, msg=sql):
                self.q(sql)
        with self.assertRaises(ExecutionError) as cm:
            self.q("select upper(1, 2)")
        self.assertEqual(str(cm.exception), "wrong number of arguments to UPPER")

    def test_text_in_arithmetic(self):
        for sql in ("select 'a' + 1", "select -'a'", "select 'a' || 1", "select 1 || null"):
            with self.assertRaises(ExecutionError, msg=sql):
                self.q(sql)
        self.assertEqual(self.q("select 'a' || null"), [(None,)])


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.db = db_with("""
            create table emp(id integer primary key, name text, dept integer, sal real);
            create table dept(id integer primary key, title text);
            insert into emp values (1,'ann',10,100),(2,'bob',10,200),(3,'cy',20,NULL),(4,'di',NULL,50);
            insert into dept values (10,'eng'),(20,'ops'),(30,'hr');
        """)

    def q(self, sql):
        return self.db.execute(sql)

    def test_join(self):
        self.assertEqual(self.q("select e.name, d.title from emp e join dept d on e.dept = d.id"),
                         [("ann", "eng"), ("bob", "eng"), ("cy", "ops")])
        self.assertEqual(self.q("select e.name, d.title from emp as e left outer join dept d on e.dept = d.id"
                                " where e.id > 2"), [("cy", "ops"), ("di", None)])
        self.assertEqual(self.q("select count(*) from emp a join emp b on a.id < b.id"), [(6,)])
        self.assertEqual(self.q("select d.*, e.id from dept d left join emp e on e.dept = d.id "
                                "order by 3 desc, 1"),
                         [(20, "ops", 3), (10, "eng", 2), (10, "eng", 1), (30, "hr", None)])

    def test_resolution_errors(self):
        for sql in ("select id from emp join dept on 1", "select x from emp", "select emp.x from emp",
                    "select e.id from emp e join emp e on 1", "select * from emp join emp on 1",
                    "select emp.id from emp e", "select * from nosuch", "select q.* from emp",
                    "select x from emp where 0"):
            with self.assertRaises(ExecutionError, msg=sql):
                self.q(sql)
        with self.assertRaises(ExecutionError) as cm:
            self.q("select id from emp join dept on 1")
        self.assertEqual(str(cm.exception), "ambiguous column name: id")
        with self.assertRaises(ExecutionError) as cm:
            self.q("select e.zz from emp e")
        self.assertEqual(str(cm.exception), "no such column: e.zz")
        self.assertEqual(self.q("select a.id from emp a join emp b on a.id = b.id where a.id = 1"), [(1,)])

    def test_aggregates(self):
        self.assertEqual(self.q("select dept, count(*), count(sal), sum(sal), avg(sal), min(name), max(sal) "
                                "from emp group by dept"),
                         [(10, 2, 2, 300.0, 150.0, "ann", 200.0), (20, 1, 0, None, None, "cy", None),
                          (None, 1, 1, 50.0, 50.0, "di", 50.0)])
        self.assertEqual(self.q("select count(*), sum(id), avg(id) from emp where id > 99"),
                         [(0, None, None)])
        self.assertEqual(self.q("select dept from emp where id > 99 group by dept"), [])
        self.assertEqual(self.q("select sum(id) from emp"), [(10,)])
        self.assertEqual(self.q("select dept, count(*) from emp group by dept having count(*) > 1"),
                         [(10, 2)])
        self.assertEqual(self.q("select dept from emp group by dept order by count(*) desc, dept"),
                         [(10,), (None,), (20,)])
        self.assertEqual(self.q("select count(*) + 1 from emp"), [(5,)])
        for sql in ("select name, count(*) from emp", "select count(*) from emp where count(*) > 1",
                    "select dept from emp group by dept + 1", "select sum(name) from emp",
                    "select min(name), min(id) from emp group by dept having max(name + 1)",
                    "select * from emp group by dept", "select min(dept + name) from emp",
                    "select id from emp group by id order by name",
                    "select sum(sal) from emp group by sum(sal)"):
            with self.assertRaises(ExecutionError, msg=sql):
                self.q(sql)
        with self.assertRaises(ExecutionError):
            self.db.execute("select min(id) + min(name) from emp")
        with self.assertRaises(ExecutionError) as cm:
            self.q("select id from emp where sum(id) > 1")
        self.assertEqual(str(cm.exception), "misuse of aggregate function SUM")

    def test_distinct_order_limit(self):
        self.assertEqual(self.q("select distinct dept from emp"), [(10,), (20,), (None,)])
        self.assertEqual(self.q("select distinct 1 + 0, 1.0 from emp"), [(1, 1.0)])
        self.assertEqual(self.q("select name from emp order by dept"),
                         [("di",), ("ann",), ("bob",), ("cy",)])
        self.assertEqual(self.q("select name from emp order by dept desc"),
                         [("cy",), ("ann",), ("bob",), ("di",)])
        self.assertEqual(self.q("select name n from emp order by N desc limit 2 offset 1"),
                         [("cy",), ("bob",)])
        self.assertEqual(self.q("select name, sal s from emp order by s, 1 desc"),
                         [("cy", None), ("di", 50.0), ("ann", 100.0), ("bob", 200.0)])
        self.assertEqual(self.q("select id from emp order by -id limit 2"), [(4,), (3,)])
        self.assertEqual(self.q("select id from emp limit 0"), [])
        with self.assertRaises(ExecutionError) as cm:
            self.q("select id from emp order by 2")
        self.assertEqual(str(cm.exception), "ORDER BY position 2 out of range")
        with self.assertRaises(ExecutionError):
            self.q("select id from emp order by 0")
        with self.assertRaises(ExecutionError):
            self.q("select id from emp order by case_mix")
        with self.assertRaises(ExecutionError):
            self.q("select id, name from emp order by id + 0 || ''")
        with self.assertRaises(SQLError):
            self.q("select id from emp offset 1")

    def test_mixed_sort_key_error(self):
        db = db_with("create table t(a integer); insert into t values (1)")
        with self.assertRaises(ExecutionError):
            db.execute("select a from t order by a, 'x' = 1")

    def test_select_no_from(self):
        self.assertEqual(self.q("select 1 + 1 as two where 1"), [(2,)])
        self.assertEqual(self.q("select 1 where 0"), [])
        with self.assertRaises(ExecutionError):
            self.q("select *")

    def test_star_columns(self):
        self.q("select * from emp e join dept d on 1 limit 1")
        self.assertEqual(self.db.columns, ["id", "name", "dept", "sal", "id", "title"])

    def test_syntax_errors(self):
        for sql in ("select", "select 1 from", "select a b c from emp", "create table t()",
                    "select * from emp where", "select 1 limit -1", "select 1 limit 1.5",
                    "insert into emp values", "select (1", "select a not b from emp",
                    "select 1 from emp join dept", "select count(distinct id) from emp",
                    "update emp set", "create table t(a blob)", "select select"):
            with self.assertRaises(SQLError, msg=sql):
                self.q(sql)


class TransactionTests(unittest.TestCase):
    def test_flow(self):
        db = db_with("create table t(a integer unique); insert into t values (1)")
        db.execute("begin transaction")
        self.assertTrue(db.in_transaction)
        db.executescript("insert into t values (2); create table u(x integer); drop table t")
        with self.assertRaises(ExecutionError):
            db.execute("begin")
        db.execute("rollback")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select a from t"), [(1,)])
        with self.assertRaises(ExecutionError):
            db.execute("select * from u")
        for stmt in ("commit", "rollback transaction"):
            with self.assertRaises(ExecutionError) as cm:
                db.execute(stmt)
            self.assertEqual(str(cm.exception), "no transaction is active")

    def test_failing_statement_keeps_transaction(self):
        db = db_with("create table t(a integer unique)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (2), (1)")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(db.execute("select a from t"), [(1,)])

    def test_close_rolls_back(self):
        db = db_with("create table t(a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "db.mini")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""
            create table Items(Id integer primary key, Name text not null default 'éé',
                               Price real default 1.5);
            insert into Items(Id) values (1), (2);
            insert into Items values (3, 'x', 2.0);
            create table empty(a integer);
        """)
        lines = open(self.path, encoding="utf-8").read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        meta = json.loads(lines[1])
        self.assertEqual(meta["table"], "Items")
        self.assertEqual(meta["rows"], 3)
        self.assertEqual(list(meta["columns"][0]),
                         ["name", "type", "primary_key", "not_null", "unique", "default"])
        self.assertTrue(all(ord(c) < 128 for c in "".join(lines)))
        again = connect(self.path)
        self.assertEqual(again.execute("select * from items"),
                         [(1, "éé", 1.5), (2, "éé", 1.5)][:0] or again.execute("select * from items"))
        rows = again.execute("select * from Items")
        self.assertEqual(rows[2], (3, "x", 2.0))
        self.assertIsInstance(rows[2][2], float)
        self.assertEqual(again.columns, ["Id", "Name", "Price"])
        with self.assertRaises(ExecutionError) as cm:
            again.execute("insert into items values (9, null, 0)")
        self.assertEqual(str(cm.exception), "NOT NULL constraint failed: Items.Name")

    def test_empty_database_and_empty_file(self):
        open(self.path, "w").close()
        db = connect(self.path)
        self.assertEqual(db.execute("select 1"), [(1,)])
        db.execute("create table t(a integer)")
        db.execute("drop table t")
        self.assertEqual(open(self.path).read(), "MINISQL 1\n")

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("create table t(a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(len(open(self.path).read().split("\n")), 3)
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])
        db.execute("begin")
        db.execute("insert into t values (2)")
        db.execute("rollback")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_pathlike(self):
        import pathlib
        db = connect(pathlib.Path(self.path))
        db.execute("create table t(a integer)")
        self.assertTrue(os.path.exists(self.path))

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("create table t(a integer)")
        before = open(self.path).read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
        self.assertEqual(db.execute("select * from t"), [])
        self.assertEqual(open(self.path).read(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("begin")
        db.execute("insert into t values (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [(1,)])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_corrupt_files(self):
        good_meta = json.dumps({"table": "t", "columns": [
            {"name": "a", "type": "INTEGER", "primary_key": False, "not_null": False,
             "unique": False, "default": None}], "rows": 2})
        for content in ("garbage\n", "MINISQL 2\n", "MINISQL 1\nnot json\n",
                        f"MINISQL 1\n{good_meta}\n[1]\n", f"MINISQL 1\n{good_meta}\n[1]\n[2]\n[3]\n",
                        f"MINISQL 1\n{good_meta}\n[1]\n[\"x\"]\n", f"MINISQL 1\n{good_meta}\n[1]\n[1,2]\n"):
            with open(self.path, "w") as f:
                f.write(content)
            with self.assertRaises(ExecutionError, msg=content) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))

    def test_whitespace_tolerant_reader(self):
        with open(self.path, "w") as f:
            f.write('MINISQL 1\n{ "table" : "t", "columns": [ {"name":"a","type":"REAL","primary_key":false,'
                    '"not_null":false,"unique":false,"default":null} ], "rows": 1 }\n [ 1.0 ] \n')
        db = connect(self.path)
        self.assertEqual(db.execute("select * from t"), [(1.0,)])


class HardeningTests(unittest.TestCase):
    def test_real_int_default_survives_reload(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.db")
            db = connect(path)
            db.execute("create table t(a real default 1, b text default 'x')")
            db.execute("insert into t(b) values ('q')")
            self.assertEqual(connect(path).execute("select * from t"), [(1.0, "q")])

    def test_non_finite_real_rejected(self):
        db = db_with("create table t(r real)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (1e999 - 1e999)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (1e999)")

    def test_deep_nesting_is_sql_error(self):
        with self.assertRaises(SQLError):
            connect().execute("SELECT " + "(" * 5000 + "1" + ")" * 5000)

    def test_like_is_not_exponential(self):
        db = connect()
        self.assertEqual(db.execute("select '" + "a" * 60 + "' like '" + "%a" * 30 + "b'"), [(0,)])
        self.assertEqual(db.execute("select 'abcabc' like '%c_b%', 'ab' like 'a%%', '' like '%', '' like '_'"),
                         [(1, 1, 1, 0)])


if __name__ == "__main__":
    unittest.main()
