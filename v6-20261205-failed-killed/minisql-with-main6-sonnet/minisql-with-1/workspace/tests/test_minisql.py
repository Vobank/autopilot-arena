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


class LexParseTests(unittest.TestCase):
    def err(self, sql):
        with self.assertRaises(SQLError) as cm:
            connect().execute(sql)
        return cm.exception.line, cm.exception.column, str(cm.exception)

    def test_positions(self):
        self.assertEqual(self.err("select 1 2")[:2], (1, 10))
        self.assertEqual(self.err("select 'abc")[:2], (1, 8))
        self.assertEqual(self.err("select 1\n/* x")[:2], (2, 1))
        self.assertEqual(self.err("select 12ab")[:2], (1, 8))
        self.assertEqual(self.err("select 1 -- c\n from")[:2], (2, 6))
        self.assertEqual(self.err("")[:2], (1, 1))
        self.assertEqual(self.err("select 1 from -- hi ")[:2], (1, 21))
        self.assertTrue(self.err("select @")[2].startswith("1:8: "))

    def test_lexical_before_syntax(self):
        self.assertEqual(self.err("select from 'x")[:2], (1, 13))

    def test_extra_tokens_and_semicolons(self):
        self.assertEqual(connect().execute(";select 1;;"), [(1,)])
        self.assertEqual(self.err("select 1; select 2")[:2], (1, 11))

    def test_numbers_and_comments(self):
        db = connect()
        self.assertEqual(db.execute("select 1--2\n"), [(1,)])
        self.assertEqual(db.execute("select 1., .5, 1e3, 2.5E-1"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(db.execute("select 'it''s' /* c */"), [("it's",)])
        self.assertEqual(db.execute("select 99999999999999999999 + 1"), [(100000000000000000000,)])

    def test_reserved_word_not_identifier(self):
        with self.assertRaises(SQLError):
            connect().execute("create table select (a integer)")

    def test_script_parses_all_first(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.executescript("create table t (a integer); select from")
        with self.assertRaises(ExecutionError):
            db.execute("select * from t")

    def test_type_error(self):
        with self.assertRaises(TypeError):
            connect().execute(b"select 1")
        with self.assertRaises(TypeError):
            connect().executescript(None)

    def test_errors_hierarchy(self):
        self.assertTrue(issubclass(SQLError, ValueError))
        self.assertFalse(issubclass(ExecutionError, ValueError))


class ExpressionTests(unittest.TestCase):
    def q(self, sql):
        return connect().execute("select " + sql)[0][0]

    def test_arithmetic(self):
        self.assertEqual(self.q("7/2"), 3)
        self.assertEqual(self.q("-7/2"), -3)
        self.assertEqual(self.q("-7 % 3"), -1)
        self.assertEqual(self.q("7.5 % 2"), 1.5)
        self.assertIsNone(self.q("1/0"))
        self.assertIsNone(self.q("1 % 0.0"))
        self.assertEqual(self.q("1/2.0"), 0.5)
        self.assertEqual(self.q("2 * 3 + 4"), 10)
        self.assertEqual(self.q("-(-2)"), 2)

    def test_logic(self):
        self.assertEqual(self.q("1 = 1.0"), 1)
        self.assertIsNone(self.q("NULL = NULL"))
        self.assertEqual(self.q("NULL IS NULL"), 1)
        self.assertEqual(self.q("0 AND NULL"), 0)
        self.assertIsNone(self.q("1 AND NULL"))
        self.assertEqual(self.q("1 OR NULL"), 1)
        self.assertIsNone(self.q("0 OR NULL"))
        self.assertIsNone(self.q("NOT NULL"))
        self.assertEqual(self.q("1 = 1 = 1"), 1)
        self.assertEqual(self.q("NOT 1 = 2"), 1)
        with self.assertRaises(ExecutionError):
            self.q("0 AND 'a' < 1")
        with self.assertRaises(ExecutionError):
            self.q("'a' AND 1")

    def test_in_between_like(self):
        self.assertEqual(self.q("2 IN (1, 2)"), 1)
        self.assertIsNone(self.q("3 IN (1, NULL)"))
        self.assertEqual(self.q("3 IN (1, 2)"), 0)
        self.assertIsNone(self.q("3 NOT IN (1, NULL)"))
        self.assertEqual(self.q("3 NOT IN (1, 2)"), 1)
        self.assertEqual(self.q("2 BETWEEN 1 AND 3"), 1)
        self.assertEqual(self.q("2 NOT BETWEEN 1 AND 3"), 0)
        self.assertEqual(self.q("'abc' LIKE 'a%'"), 1)
        self.assertEqual(self.q("'abc' LIKE 'A%'"), 0)
        self.assertEqual(self.q("'a\nb' LIKE 'a_b'"), 1)
        self.assertEqual(self.q("'a.c' LIKE 'a.c'"), 1)
        self.assertEqual(self.q("'abc' NOT LIKE 'a.c'"), 1)
        self.assertEqual(self.q("'a' || 'b' LIKE 'a' || 'b'"), 1)
        with self.assertRaises(ExecutionError):
            self.q("1 LIKE 1")
        with self.assertRaises(ExecutionError):
            self.q("1 = 'a'")
        with self.assertRaises(ExecutionError):
            self.q("1 IN (1, 'a')")

    def test_functions(self):
        self.assertEqual(self.q("UPPER('aé')"), "Aé")
        self.assertEqual(self.q("lower('ABC')"), "abc")
        self.assertEqual(self.q("LENGTH('héllo')"), 5)
        self.assertEqual(self.q("ABS(-2.5)"), 2.5)
        self.assertEqual(self.q("TYPEOF(1.0)"), "real")
        self.assertEqual(self.q("TYPEOF(NULL)"), "null")
        self.assertEqual(self.q("COALESCE(NULL, NULL, 3)"), 3)
        self.assertIsNone(self.q("UPPER(NULL)"))
        self.assertEqual(self.q("'a' || 'b'"), "ab")
        with self.assertRaises(ExecutionError) as cm:
            self.q("upper(1, 2)")
        self.assertEqual(str(cm.exception), "wrong number of arguments to UPPER")
        with self.assertRaises(ExecutionError) as cm:
            self.q("nofn(1)")
        self.assertEqual(str(cm.exception), "no such function: nofn")
        with self.assertRaises(ExecutionError):
            self.q("UPPER(1)")
        with self.assertRaises(ExecutionError):
            self.q("1 || 2")
        with self.assertRaises(ExecutionError):
            self.q("'a' + 1")

    def test_aggregate_misuse(self):
        db = db_with("create table t (a integer); insert into t values (1);")
        for sql in ("select * from t where count(*) > 0", "select sum(count(a)) from t",
                    "select a from t group by sum(a)", "select count(a, a) from t"):
            with self.assertRaises(ExecutionError):
                db.execute(sql)
        with self.assertRaises(ExecutionError) as cm:
            db.execute("select * from t where count(*) > 0")
        self.assertEqual(str(cm.exception), "misuse of aggregate function COUNT")
        with self.assertRaises(ExecutionError):
            db.execute("select sum(*) from t")


class DataTests(unittest.TestCase):
    def test_create_errors(self):
        db = db_with("create table T (Id integer primary key, n text not null default 'x')")
        for sql, msg in [
            ("create table t (a integer)", "table already exists: t"),
            ("create table u (a integer, A text)", "duplicate column name: A"),
            ("create table u (a integer primary key, b integer primary key)",
             "multiple primary keys for table u"),
            ("drop table zz", "no such table: zz"),
            ("create table u (a integer default 1.5)",
             "type mismatch for column a: expected INTEGER, got REAL"),
        ]:
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        db.execute("create table if not exists t (zzz integer)")
        db.execute("drop table if exists nothere")
        db.execute("drop table T")
        with self.assertRaises(ExecutionError):
            db.execute("select * from t")

    def test_insert_rules(self):
        db = db_with("""create table t (id integer primary key, r real, s text unique,
                        d integer default -5)""")
        db.execute("insert into t (id, r) values (1, 2), (2, 2.5)")
        self.assertEqual(db.execute("select * from t"), [(1, 2.0, None, -5), (2, 2.5, None, -5)])
        self.assertIsInstance(db.execute("select r from t")[0][0], float)
        db.execute("insert into t (id, s) values (3, 'a'), (4, 'A')")
        db.execute("insert into t (id) values (5)")
        msgs = {
            "insert into t values (1)": "expected 4 values, got 1",
            "insert into t (id, id) values (9, 9)": "duplicate column name: id",
            "insert into t (nope) values (1)": "no such column: nope",
            "insert into t (id) values (1)": "UNIQUE constraint failed: t.id",
            "insert into t (id) values (NULL)": "NOT NULL constraint failed: t.id",
            "insert into t (id) values (1.0)": "type mismatch for column id: expected INTEGER, got REAL",
            "insert into t (id, s) values (10, 'a')": "UNIQUE constraint failed: t.s",
            "insert into t (id, s) values (10, 'z'), (11, 'z')": "UNIQUE constraint failed: t.s",
            "insert into t (id, s) values (12, 5)": "type mismatch for column s: expected TEXT, got INTEGER",
        }
        for sql, msg in msgs.items():
            with self.assertRaises(ExecutionError, msg=sql) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        self.assertEqual(len(db.execute("select * from t")), 5)  # atomic

    def test_unique_float_int_collide(self):
        db = db_with("create table t (a real unique); insert into t values (1)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (1.0)")
        db.execute("insert into t values (NULL), (NULL)")

    def test_update(self):
        db = db_with("create table t (id integer primary key, a integer, b integer);"
                     "insert into t values (1, 1, 2), (2, 3, 4), (3, 5, 6)")
        db.execute("update t set id = id + 1")
        self.assertEqual(db.execute("select id from t"), [(2,), (3,), (4,)])
        db.execute("update t set a = b, b = a where id > 2")
        self.assertEqual(db.execute("select a, b from t"), [(1, 2), (4, 3), (6, 5)])
        with self.assertRaises(ExecutionError) as cm:
            db.execute("update t set id = 1")
        self.assertEqual(str(cm.exception), "UNIQUE constraint failed: t.id")
        self.assertEqual(db.execute("select id from t"), [(2,), (3,), (4,)])
        with self.assertRaises(ExecutionError):
            db.execute("update t set a = 'x'")
        with self.assertRaises(ExecutionError):
            db.execute("update t set a = 1, a = 2")
        with self.assertRaises(ExecutionError):
            db.execute("update t set id = NULL")

    def test_delete_and_where_truth(self):
        db = db_with("create table t (a integer); insert into t values (1), (0), (NULL), (2)")
        self.assertEqual(db.execute("select a from t where a"), [(1,), (2,)])
        with self.assertRaises(ExecutionError):
            db.execute("select a from t where 'x'")
        db.execute("delete from t where a")
        self.assertEqual(db.execute("select a from t"), [(0,), (None,)])
        db.execute("delete from t")
        self.assertEqual(db.execute("select a from t"), [])


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.db = db_with("""
            create table emp (id integer primary key, name text, dept integer, sal real);
            create table dept (id integer primary key, title text);
            insert into emp values (1, 'ann', 1, 10), (2, 'bob', 1, 20), (3, 'cy', 2, 30),
                                   (4, 'di', NULL, NULL);
            insert into dept values (1, 'eng'), (2, 'ops'), (3, 'hr');
        """)

    def test_columns(self):
        db = self.db
        db.execute("select NAME, sal as pay, count(*)  +  1, e.* from emp e group by NAME, sal, e.id, dept")
        self.assertEqual(db.columns, ["name", "pay", "count(*)  +  1", "id", "name", "dept", "sal"])
        db.execute("select 1")
        self.assertEqual(db.columns, ["1"])
        with self.assertRaises(ExecutionError):
            db.execute("select * from nothere")
        self.assertEqual(db.columns, ["1"])
        db.execute("insert into dept values (9, 'x')")
        self.assertEqual(db.columns, ["1"])

    def test_joins(self):
        r = self.db.execute("select name, title from emp join dept on emp.dept = dept.id")
        self.assertEqual(r, [("ann", "eng"), ("bob", "eng"), ("cy", "ops")])
        r = self.db.execute(
            "select title, name from dept d left outer join emp e on e.dept = d.id order by 1 desc, 2")
        self.assertEqual(r, [("ops", "cy"), ("hr", None), ("eng", "ann"), ("eng", "bob")])
        with self.assertRaises(ExecutionError):
            self.db.execute("select id from emp join dept on emp.dept = dept.id")
        with self.assertRaises(ExecutionError):
            self.db.execute("select * from emp join emp on 1")
        with self.assertRaises(ExecutionError):
            self.db.execute("select emp.id from emp e")
        with self.assertRaises(ExecutionError):
            self.db.execute("select * from emp join dept on 1 where nope = 1")

    def test_group_by(self):
        r = self.db.execute("select dept, count(*), count(sal), sum(sal), avg(sal), min(name), "
                            "max(sal) from emp group by dept")
        self.assertEqual(r, [(1, 2, 2, 30.0, 15.0, "ann", 20.0), (2, 1, 1, 30.0, 30.0, "cy", 30.0),
                             (None, 1, 0, None, None, "di", None)])
        self.assertEqual(self.db.execute("select count(*) from emp where id > 99"), [(0,)])
        self.assertEqual(self.db.execute("select dept from emp where id > 99 group by dept"), [])
        self.assertEqual(self.db.execute(
            "select dept from emp group by dept having sum(sal) > 25 order by sum(sal) desc"),
            [(1,), (2,)])
        self.assertEqual(self.db.execute("select count(*) from emp having count(*) > 9"), [])
        with self.assertRaises(ExecutionError):
            self.db.execute("select name from emp group by dept")
        with self.assertRaises(ExecutionError):
            self.db.execute("select name, count(*) from emp")
        with self.assertRaises(ExecutionError):
            self.db.execute("select min(name + sal) from emp")
        with self.assertRaises(ExecutionError):
            self.db.execute("select sum(name) from emp")
        self.assertEqual(self.db.execute("select sum(id) from emp"), [(10,)])

    def test_order_limit_distinct(self):
        db = self.db
        self.assertEqual(db.execute("select name from emp order by sal"),
                         [("di",), ("ann",), ("bob",), ("cy",)])
        self.assertEqual(db.execute("select name from emp order by sal desc"),
                         [("cy",), ("bob",), ("ann",), ("di",)])
        self.assertEqual(db.execute("select name n from emp order by n desc limit 2 offset 1"),
                         [("cy",), ("bob",)])
        self.assertEqual(db.execute("select distinct dept from emp order by dept"),
                         [(None,), (1,), (2,)])
        self.assertEqual(db.execute("select dept from emp order by dept desc, id desc"),
                         [(2,), (1,), (1,), (None,)])
        self.assertEqual(db.execute("select id from emp order by dept desc"),
                         [(3,), (1,), (2,), (4,)])  # stable
        with self.assertRaises(ExecutionError) as cm:
            db.execute("select id from emp order by 2")
        self.assertEqual(str(cm.exception), "ORDER BY position 2 out of range")
        with self.assertRaises(ExecutionError):
            db.execute("select name from emp order by name + 0 ")
        with self.assertRaises(ExecutionError):
            db.execute("select id from emp order by case_when")
        with self.assertRaises(SQLError):
            db.execute("select id from emp offset 1")
        self.assertEqual(db.execute("select id from emp limit 0"), [])

    def test_order_by_unknown_name(self):
        db = db_with("create table t (a integer); insert into t values (1)")
        with self.assertRaises(ExecutionError):
            db.execute("select a from t order by a, 'x'") if False else \
                db.execute("select * from t order by (select_no)")
        self.assertEqual(db.execute("select 1 order by 1"), [(1,)])


class TransactionTests(unittest.TestCase):
    def test_rollback_and_errors(self):
        db = db_with("create table t (a integer unique); insert into t values (1)")
        db.execute("begin transaction")
        self.assertTrue(db.in_transaction)
        db.execute("insert into t values (2)")
        db.execute("create table u (b integer)")
        db.execute("drop table t")
        with self.assertRaises(ExecutionError):
            db.execute("begin")
        db.execute("rollback")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [(1,)])
        with self.assertRaises(ExecutionError):
            db.execute("select * from u")
        for sql in ("commit", "rollback"):
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), "no transaction is active")

    def test_failed_statement_keeps_transaction(self):
        db = db_with("create table t (a integer unique)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (2), (1)")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(db.execute("select * from t"), [(1,)])

    def test_close_rolls_back(self):
        db = db_with("create table t (a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "x.db")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""create table Tb (Id integer primary key, r real default 1,
                            s text not null default 'x''y', u integer unique);
                            insert into Tb (Id, r, s) values (1, 1, 'é'), (2, 2.5, 'b');
                            create table e (a text)""")
        with open(self.path, "rb") as f:
            lines = f.read().decode("utf-8").split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        head = json.loads(lines[1])
        self.assertEqual(head["table"], "Tb")
        self.assertEqual(head["rows"], 2)
        self.assertEqual(list(head["columns"][0]),
                         ["name", "type", "primary_key", "not_null", "unique", "default"])
        self.assertEqual(lines[2], '[1, 1.0, "\\u00e9", null]')
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from tb"), db.execute("select * from Tb"))
        self.assertIsInstance(db2.execute("select r from tb")[0][0], float)
        db2.execute("select * from tb")
        self.assertEqual(db2.columns, ["Id", "r", "s", "u"])
        with self.assertRaises(ExecutionError):
            db2.execute("insert into tb (id) values (1)")
        db2.execute("insert into tb (id) values (3)")
        self.assertEqual(db2.execute("select r, s from tb where id = 3"), [(1.0, "x'y")])

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        before = open(self.path, "rb").read()
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(open(self.path, "rb").read(), before)
        db.execute("commit")
        self.assertNotEqual(open(self.path, "rb").read(), before)

    def test_empty_and_corrupt(self):
        open(self.path, "wb").close()
        self.assertEqual(connect(self.path).tables, {})
        cases = [b"NOPE\n", b"MINISQL 1\n{bad\n",
                 b'MINISQL 1\n{"table": "t", "columns": [{"name": "a", "type": "INTEGER", '
                 b'"primary_key": false, "not_null": false, "unique": false, "default": null}], '
                 b'"rows": 2}\n[1]\n']
        for data in cases:
            with open(self.path, "wb") as f:
                f.write(data)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))

    def test_write_failure_undoes_statement(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        before = open(self.path, "rb").read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
            db.execute("begin")
            db.execute("insert into t values (2)")
            with self.assertRaises(ExecutionError):
                db.execute("commit")
            self.assertTrue(db.in_transaction)
        self.assertEqual(open(self.path, "rb").read(), before)
        self.assertEqual(os.listdir(self.tmp.name), ["x.db"])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(2,)])

    def test_pathlike(self):
        import pathlib
        db = connect(pathlib.Path(self.path))
        db.execute("create table t (a integer)")
        self.assertTrue(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()


class RobustnessTests(unittest.TestCase):
    def test_huge_inputs(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.execute("select " + "9" * 5000)
        with self.assertRaises(SQLError):
            db.execute("select " + "(" * 5000 + "1" + ")" * 5000)

    def test_like_is_not_exponential(self):
        db = connect()
        pat = "%a" * 20 + "b"
        self.assertEqual(db.execute(f"select '{'a' * 60}' like '{pat}'"), [(0,)])
        self.assertEqual(db.execute("select 'abcabc' like '%c_b%'"), [(1,)])
        self.assertEqual(db.execute("select '' like '%%'"), [(1,)])

    def test_corrupt_constraints(self):
        col = ('{"name": "a", "type": "INTEGER", "primary_key": true, "not_null": true, '
               '"unique": true, "default": null}')
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.db")
            for rows in ("[1]\n[1]\n", "[null]\n[2]\n", None):
                body = ("MINISQL 1\n{\"table\": \"t\", \"columns\": [%s], \"rows\": 2}\n" % col
                        + rows) if rows else "MINISQL 1\n" + "[" * 100000 + "\n"
                with open(path, "w") as f:
                    f.write(body)
                with self.assertRaises(ExecutionError):
                    connect(path)
