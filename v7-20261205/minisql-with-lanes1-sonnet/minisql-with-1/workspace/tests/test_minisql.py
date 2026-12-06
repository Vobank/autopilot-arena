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


class LexParse(unittest.TestCase):
    def err(self, sql):
        with self.assertRaises(SQLError) as c:
            connect().execute(sql)
        return str(c.exception)

    def test_positions(self):
        self.assertEqual(self.err("select 1 +"), "1:11: expected expression")
        self.assertEqual(self.err("select 1\n  1"), "2:3: unexpected token after statement")
        self.assertEqual(self.err("select 'a\nb"), "1:8: unterminated string")
        self.assertEqual(self.err("select 1x"), "1:8: malformed number")
        self.assertEqual(self.err("select 1 /* x"), "1:10: unterminated comment")
        self.assertEqual(self.err("select @"), "1:8: unexpected character '@'")
        self.assertEqual(self.err(""), "1:1: no statement")
        self.assertEqual(self.err("-- c\n"), "2:1: no statement")
        self.assertEqual(self.err("select 1; select 2"), "1:11: unexpected token after statement")

    def test_lexical_before_syntax(self):
        self.assertTrue(self.err("select from from @").startswith("1:18"))

    def test_literals_and_comments(self):
        self.assertEqual(q("select 1--2"), [(1,)])
        self.assertEqual(q("select /* a */ 'it''s' -- x"), [("it's",)])
        self.assertEqual(q("select 1., .5, 1e3, 2.5E-1"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(q("select 99999999999999999999 + 1"), [(100000000000000000000,)])
        self.assertEqual(q("select 1 != 2"), [(1,)])

    def test_script_parses_everything_first(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.executescript("create table t(a integer); select from")
        with self.assertRaises(ExecutionError):
            db.execute("select * from t")
        self.assertEqual(db.executescript(";;"), [])
        self.assertEqual(db.executescript("create table t(a integer); insert into t values (1);;select a from t"), [(1,)])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            connect().execute(1)
        with self.assertRaises(TypeError):
            connect().executescript(None)


class Expressions(unittest.TestCase):
    def test_arith(self):
        self.assertEqual(q("select 7/2, -7/2, -7 % 3, 7.5 % 2, 1/0, 1 % 0.0, 2 + 1.5, 1 + NULL"),
                         [(3, -3, -1, 1.5, None, None, 3.5, None)])

    def test_logic(self):
        self.assertEqual(q("select NULL = NULL, NULL IS NULL, 0 AND NULL, 1 OR NULL, NOT NULL, 1 AND NULL"),
                         [(None, 1, 0, 1, None, None)])
        with self.assertRaises(ExecutionError):
            q("select 0 AND 'a' < 1")
        with self.assertRaises(ExecutionError):
            q("select 1 = 'a'")

    def test_in_between_like(self):
        self.assertEqual(q("select 1 IN (2, NULL), 1 NOT IN (2, NULL), 1 IN (1, NULL), NULL IN (1), 3 IN (1,2)"),
                         [(None, None, 1, None, 0)])
        self.assertEqual(q("select 2 BETWEEN 1 AND 3, 5 NOT BETWEEN 1 AND 3, NULL BETWEEN 1 AND 2"), [(1, 1, None)])
        self.assertEqual(q("select 'abc' LIKE 'a%', 'abc' LIKE 'a_', 'a\nb' LIKE 'a%', 'ABC' LIKE 'abc', 'a.c' LIKE 'a.c'"),
                         [(1, 0, 1, 0, 1)])
        with self.assertRaises(ExecutionError):
            q("select 1 LIKE 'a'")

    def test_functions(self):
        self.assertEqual(q("select upper('aé'), lower('AÉ'), length('aé'), abs(-2.5), typeof(1), typeof(1.0), "
                           "typeof('a'), typeof(NULL), coalesce(NULL, NULL, 3), upper(NULL), 'a' || 'b'"),
                         [("Aé", "aÉ", 2, 2.5, "integer", "real", "text", "null", 3, None, "ab")])
        for bad in ("select upper()", "select nope(1)", "select abs('a')", "select 1 || 2", "select count(1, 2)"):
            with self.assertRaises(ExecutionError):
                q(bad)

    def test_precedence(self):
        self.assertEqual(q("select 1 = 1 = 1, 1 + 2 * 3, -2 * 3, NOT 0 AND 0, 1 OR 0 AND 0"), [(1, 7, -6, 0, 1)])
        self.assertEqual(q("select 'a' || 'b' LIKE 'ab'"), [(1,)])

    def test_aggregate_misuse(self):
        with self.assertRaises(ExecutionError) as c:
            q("select 1 from t where count(*) > 0", "create table t(a integer)")
        self.assertEqual(str(c.exception), "misuse of aggregate function COUNT")


SETUP = """
create table Emp (id integer primary key, name text not null, dept text, sal real);
insert into emp values (1,'ann','x',10),(2,'bob','y',20),(3,'cy','x',NULL),(4,'di',NULL,5);
create table dept (code text, title text);
insert into dept values ('x','Ex'),('z','Zed');
"""


class Select(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.db.executescript(SETUP)

    def test_star_and_columns(self):
        rows = self.db.execute("select e.*, d.title from emp e join dept d on e.dept = d.code")
        self.assertEqual(rows, [(1, "ann", "x", 10.0, "Ex"), (3, "cy", "x", None, "Ex")])
        self.assertEqual(self.db.columns, ["id", "name", "dept", "sal", "title"])
        self.db.execute("select ID, NAME  n, sal +  1 , count(*) from emp group by id, name, sal")
        self.assertEqual(self.db.columns, ["id", "n", "sal +  1", "count(*)"])

    def test_left_join(self):
        rows = self.db.execute("select name, title from emp left join dept on dept = code order by id")
        self.assertEqual(rows, [("ann", "Ex"), ("bob", None), ("cy", "Ex"), ("di", None)])

    def test_resolution(self):
        for bad in ("select nope from emp", "select id from emp a join emp b on 1", "select x.id from emp",
                    "select * from emp e join emp e on 1", "select * from emp join emp on 1",
                    "select emp.id from emp e", "select * from zz"):
            with self.assertRaises(ExecutionError):
                self.db.execute(bad)
        with self.assertRaises(ExecutionError) as c:
            self.db.execute("select a.id from emp a join dept b on a.id = b.nope")
        self.assertEqual(str(c.exception), "no such column: b.nope")
        with self.assertRaises(ExecutionError) as c:
            self.db.execute("select title from emp join emp2 on 1")
        self.assertEqual(str(c.exception), "no such table: emp2")

    def test_group(self):
        rows = self.db.execute("select dept, count(*), count(sal), sum(sal), avg(sal), min(name), max(id) "
                               "from emp group by dept")
        self.assertEqual(rows, [("x", 2, 1, 10.0, 10.0, "ann", 3), ("y", 1, 1, 20.0, 20.0, "bob", 2),
                                (None, 1, 1, 5.0, 5.0, "di", 4)])
        self.assertEqual(self.db.execute("select dept from emp group by dept having count(*) > 1"), [("x",)])
        self.assertEqual(self.db.execute("select count(*), sum(id), max(name) from emp where id > 9"),
                         [(0, None, None)])
        self.assertEqual(self.db.execute("select dept from emp where id > 9 group by dept"), [])
        with self.assertRaises(ExecutionError):
            self.db.execute("select name from emp group by dept")
        with self.assertRaises(ExecutionError):
            self.db.execute("select sum(name) from emp")
        with self.assertRaises(ExecutionError):
            self.db.execute("select max(name), max(id) from emp group by id having max(sum(id)) > 0")

    def test_order_limit_distinct(self):
        e = self.db.execute
        self.assertEqual(e("select name from emp order by sal"), [("cy",), ("di",), ("ann",), ("bob",)])
        self.assertEqual(e("select name from emp order by sal desc"), [("bob",), ("ann",), ("di",), ("cy",)])
        self.assertEqual(e("select name n from emp order by n desc limit 2 offset 1"), [("cy",), ("bob",)])
        self.assertEqual(e("select name, id from emp order by 2 desc limit 1"), [("di", 4)])
        self.assertEqual(e("select distinct dept from emp order by dept"), [(None,), ("x",), ("y",)])
        self.assertEqual(e("select count(*) from emp group by dept order by count(*) desc, dept"),
                         [(2,), (1,), (1,)])
        with self.assertRaises(ExecutionError) as c:
            e("select name from emp order by 3")
        self.assertEqual(str(c.exception), "ORDER BY position 3 out of range")
        with self.assertRaises(ExecutionError):
            e("select name from emp order by name + id")
        with self.assertRaises(SQLError):
            e("select name from emp offset 1")

    def test_no_from(self):
        self.assertEqual(self.db.execute("select 1 where 0"), [])
        with self.assertRaises(ExecutionError):
            self.db.execute("select *")

    def test_columns_only_on_success(self):
        self.db.execute("select 1 as one")
        with self.assertRaises(ExecutionError):
            self.db.execute("select nope")
        self.db.execute("delete from emp")
        self.assertEqual(self.db.columns, ["one"])


class Dml(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.db.executescript("create table T (id integer primary key, v real default 1, s text unique, "
                              "n integer not null default 0)")

    def fails(self, sql, msg):
        with self.assertRaises(ExecutionError) as c:
            self.db.execute(sql)
        self.assertEqual(str(c.exception), msg)

    def test_ddl_errors(self):
        self.fails("create table t (a integer)", "table already exists: t")
        self.db.execute("create table if not exists t (a integer)")
        self.fails("create table u (a integer, A text)", "duplicate column name: A")
        self.fails("create table u (a integer primary key, b integer primary key)",
                   "multiple primary keys for table u")
        self.fails("create table u (a integer default 'x')",
                   "type mismatch for column a: expected INTEGER, got TEXT")
        self.fails("drop table nope", "no such table: nope")
        self.db.execute("drop table if exists nope")
        self.db.execute("drop table T")
        self.fails("select * from t", "no such table: t")

    def test_insert_checks(self):
        self.db.execute("insert into t (id, s) values (1, 'a')")
        self.assertEqual(self.db.execute("select * from t"), [(1, 1.0, "a", 0)])
        self.fails("insert into t (id) values (1)", "UNIQUE constraint failed: T.id")
        self.fails("insert into t (id) values (2), (2)", "UNIQUE constraint failed: T.id")
        self.fails("insert into t (id, s) values (3, 'a')", "UNIQUE constraint failed: T.s")
        self.fails("insert into t (id) values (3.0)", "type mismatch for column id: expected INTEGER, got REAL")
        self.fails("insert into t (id) values (NULL)", "NOT NULL constraint failed: T.id")
        self.fails("insert into t (id, n) values (4, NULL)", "NOT NULL constraint failed: T.n")
        self.fails("insert into t values (4)", "expected 4 values, got 1")
        self.fails("insert into t (nope) values (4)", "no such column: nope")
        self.fails("insert into t (id, ID) values (4, 5)", "duplicate column name: ID")
        self.fails("insert into t (id) values (id)", "no such column: id")
        self.db.execute("insert into t (id, s) values (5, NULL), (6, NULL)")
        self.db.execute("insert into t (id, v) values (7, 3)")
        self.assertEqual(self.db.execute("select typeof(v) from t where id = 7"), [("real",)])
        self.assertEqual(self.db.execute("select count(*) from t"), [(4,)])

    def test_update(self):
        self.db.execute("insert into t (id, s, v) values (1,'a',1),(2,'b',2),(3,'c',3)")
        self.db.execute("update t set id = id + 1")
        self.assertEqual(self.db.execute("select id from t"), [(2,), (3,), (4,)])
        self.db.execute("update t set v = id where id > 2")
        self.assertEqual(self.db.execute("select id, v from t"), [(2, 1.0), (3, 3.0), (4, 4.0)])
        self.fails("update t set s = 'a'", "UNIQUE constraint failed: T.s")
        self.fails("update t set n = 'x'", "type mismatch for column n: expected INTEGER, got TEXT")
        self.fails("update t set nope = 1", "no such column: nope")
        self.fails("update t set n = 1, N = 2", "duplicate column name: N")

    def test_update_swap_and_atomic(self):
        db = connect()
        db.executescript("create table p (a integer, b integer); insert into p values (1, 2), (3, 4)")
        db.execute("update p set a = b, b = a")
        self.assertEqual(db.execute("select * from p"), [(2, 1), (4, 3)])
        with self.assertRaises(ExecutionError):
            db.execute("update p set a = 'x' where a = 4")
        with self.assertRaises(ExecutionError):
            db.execute("insert into p values (1, 1), ('x', 2)")
        self.assertEqual(db.execute("select * from p"), [(2, 1), (4, 3)])

    def test_delete_where(self):
        self.db.execute("insert into t (id) values (1),(2),(3)")
        self.db.execute("delete from t where id > 1")
        self.assertEqual(self.db.execute("select id from t"), [(1,)])
        with self.assertRaises(ExecutionError):
            self.db.execute("delete from t where 'a'")
        self.db.execute("delete from t where NULL")
        self.db.execute("delete from t")
        self.assertEqual(self.db.execute("select id from t"), [])


class Transactions(unittest.TestCase):
    def test_flow(self):
        db = connect()
        db.execute("create table t (a integer unique)")
        db.execute("begin")
        self.assertTrue(db.in_transaction)
        db.execute("insert into t values (1)")
        with self.assertRaises(ExecutionError):
            db.execute("insert into t values (2), (1)")
        db.execute("create table u (a integer)")
        db.execute("drop table t")
        with self.assertRaises(ExecutionError):
            db.execute("begin transaction")
        db.execute("rollback")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [])
        with self.assertRaises(ExecutionError):
            db.execute("select * from u")
        for stmt in ("commit", "rollback"):
            with self.assertRaises(ExecutionError) as c:
                db.execute(stmt)
            self.assertEqual(str(c.exception), "no transaction is active")
        db.executescript("begin; insert into t values (5); commit transaction")
        self.assertEqual(db.execute("select * from t"), [(5,)])
        db.execute("begin")
        db.execute("delete from t")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("select * from t"), [(5,)])


class Persistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.mini")

    def tearDown(self):
        self.dir.cleanup()

    def raw(self):
        with open(self.path, "rb") as f:
            return f.read()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("create table T (Id integer primary key, v real default 2, s text default 'é'); "
                         "insert into T (id, v) values (1, 1.0), (2, 3)")
        lines = self.raw().decode("utf-8").split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        meta = json.loads(lines[1])
        self.assertEqual(meta["table"], "T")
        self.assertEqual(meta["rows"], 2)
        self.assertEqual(meta["columns"][1],
                         {"name": "v", "type": "REAL", "primary_key": False, "not_null": False,
                          "unique": False, "default": 2.0})
        self.assertEqual(lines[2], '[1, 1.0, "\\u00e9"]')
        db2 = connect(self.path)
        rows = db2.execute("select * from t")
        self.assertEqual(rows, [(1, 1.0, "é"), (2, 3.0, "é")])
        self.assertIsInstance(rows[0][1], float)
        self.assertEqual(db2.execute("select id from t"), [(1,), (2,)])
        self.assertEqual(db2.columns, ["Id"])
        with self.assertRaises(ExecutionError):
            db2.execute("insert into t (id) values (1)")

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.executescript("create table t (a integer); begin; insert into t values (1)")
        self.assertNotIn(b"[1]", self.raw())
        db.execute("commit")
        self.assertIn(b"[1]", self.raw())
        db.execute("begin")
        db.execute("delete from t")
        db.execute("rollback")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        before = self.raw()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
        self.assertEqual(db.execute("select * from t"), [])
        self.assertEqual(self.raw(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("begin")
        db.execute("insert into t values (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_corrupt(self):
        cases = ["", "MINISQL 1\n"]
        for bad in ("garbage\n", "MINISQL 1\nnot json\n",
                    'MINISQL 1\n{"table": "t", "columns": [], "rows": 1}\n',
                    'MINISQL 2\n'):
            with open(self.path, "w") as f:
                f.write(bad)
            with self.assertRaises(ExecutionError) as c:
                connect(self.path)
            self.assertTrue(str(c.exception).startswith("corrupt database file"))
        col = '{"name": "a", "type": "INTEGER", "primary_key": false, "not_null": false, "unique": false, "default": null}'
        with open(self.path, "w") as f:
            f.write('MINISQL 1\n{"table": "t", "columns": [%s], "rows": 2}\n[1]\n' % col)
        with self.assertRaises(ExecutionError):
            connect(self.path)
        for ok in cases:
            with open(self.path, "w") as f:
                f.write(ok)
            self.assertEqual(connect(self.path)._tables, {})
        with open(self.path, "w") as f:
            f.write('MINISQL 1\n  {"table":"t","columns":[%s],\t"rows":1}\n [ 7 ] \n' % col)
        self.assertEqual(connect(self.path).execute("select * from t"), [(7,)])


if __name__ == "__main__":
    unittest.main()


class Hardening(unittest.TestCase):
    def test_truncated_and_huge(self):
        for sql in ("SELECT", "SELECT 1,", "SELECT 1 FROM t WHERE", "SELECT " + "9" * 5000,
                    "SELECT " + "(" * 5000 + "1" + ")" * 5000):
            with self.assertRaises(SQLError):
                connect().execute(sql)
        with self.assertRaises((ExecutionError, SQLError)):
            connect().execute("SELECT " + "+".join(["1"] * 5000))

    def test_like_linear(self):
        self.assertEqual(q("select '" + "a" * 60 + "' like '" + "%a" * 12 + "%b'"), [(0,)])
        self.assertEqual(q("select 'abcabc' like '%b_a%', 'ab' like 'a', '' like '%', '' like '_'"), [(1, 0, 1, 0)])

    def test_loader_validation(self):
        col = '{"name": "a", "type": "TEXT", "primary_key": false, "not_null": false, "unique": true, "default": null}'
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x")
            for body in ('[[1, 2]]\n', '["a"]\n["a"]\n', "[" * 100000 + "\n"):
                n = body.count("\n")
                with open(path, "w") as f:
                    f.write('MINISQL 1\n{"table": "t", "columns": [%s], "rows": %d}\n%s' % (col, n, body))
                with self.assertRaises(ExecutionError):
                    connect(path)

    def test_save_edge_cases(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x")
            db = connect(path)
            db.execute("CREATE TABLE t (a INTEGER)")
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO t VALUES (" + "9" * 3000 + "*" + "9" * 3000 + ")")
            self.assertEqual(db.execute("SELECT * FROM t"), [])
            with open(path, "w") as f:
                f.write("\n  \n")
            self.assertEqual(connect(path).execute("SELECT 1"), [(1,)])
        self.assertEqual(q("select 1e999 - 1e999, 1e999 - 1e999 = 5"), [(None, None)])

    def test_sum_nan_and_tmp_cleanup(self):
        db = connect()
        db.executescript("create table t (b real); insert into t values (1e999), (-1e999)")
        self.assertEqual(db.execute("select sum(b), avg(b) from t"), [(None, None)])
        with tempfile.TemporaryDirectory() as d:
            db = connect(os.path.join(d, "x"))
            db.execute("create table t (a integer)")
            with mock.patch("os.fsync", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    db.execute("insert into t values (1)")
            self.assertEqual(os.listdir(d), ["x"])
            self.assertEqual(db.execute("select * from t"), [])


class PathType(unittest.TestCase):
    def test_bytes_path_rejected(self):
        with self.assertRaises(TypeError):
            connect(b"x.db")
