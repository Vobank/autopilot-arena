import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def make():
    db = connect()
    db.executescript("""
        CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT UNIQUE, v REAL DEFAULT 1.5);
        INSERT INTO t (id, name) VALUES (1, 'a'), (2, 'b'), (3, NULL);
    """)
    return db


class Lexing(unittest.TestCase):
    def err(self, sql):
        with self.assertRaises(SQLError) as c:
            connect().execute(sql)
        return str(c.exception)

    def test_positions(self):
        self.assertEqual(self.err("select 1 +"), "1:11: unexpected end of input, expected expression")
        self.assertTrue(self.err("select\n  1e").startswith("2:3:"))
        self.assertTrue(self.err("select 'abc").startswith("1:8:"))
        self.assertTrue(self.err("select /* x").startswith("1:8:"))
        self.assertTrue(self.err("select 1 ; select 2").startswith("1:12:"))
        self.assertTrue(self.err("-- c\n").startswith("2:1:"))
        self.assertTrue(self.err("select 1 # x").startswith("1:10:"))

    def test_lexical_before_syntax(self):
        self.assertTrue(self.err("select from # ").startswith("1:13:"))

    def test_literals(self):
        db = connect()
        self.assertEqual(db.execute("select 1--2\n"), [(1,)])
        self.assertEqual(db.execute("select 'it''s', 1., .5, 1e3, 2.5E-1"),
                         [("it's", 1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(db.execute("select 123456789012345678901234567890 + 1"),
                         [(123456789012345678901234567891,)])
        self.assertEqual(db.execute("select 1 != 2, 1 <> 1"), [(1, 0)])


class Expressions(unittest.TestCase):
    def q(self, sql):
        return connect().execute("select " + sql)[0][0]

    def test_arith(self):
        self.assertEqual(self.q("7/2"), 3)
        self.assertEqual(self.q("-7/2"), -3)
        self.assertEqual(self.q("-7 % 3"), -1)
        self.assertIsNone(self.q("1/0"))
        self.assertIsNone(self.q("1 % 0.0"))
        self.assertEqual(self.q("7.0/2"), 3.5)

    def test_logic(self):
        self.assertIsNone(self.q("NULL = NULL"))
        self.assertEqual(self.q("0 AND NULL"), 0)
        self.assertIsNone(self.q("1 AND NULL"))
        self.assertEqual(self.q("1 OR NULL"), 1)
        self.assertIsNone(self.q("NOT NULL"))
        self.assertEqual(self.q("NULL IS NULL"), 1)
        with self.assertRaises(ExecutionError):
            self.q("0 AND 'a' < 1")

    def test_in_between_like(self):
        self.assertIsNone(self.q("2 IN (1, NULL)"))
        self.assertEqual(self.q("2 NOT IN (1, 3)"), 1)
        self.assertEqual(self.q("2 BETWEEN 1 AND 3"), 1)
        self.assertEqual(self.q("'a\nb' LIKE 'a%b'"), 1)
        self.assertEqual(self.q("'abc' LIKE 'A%'"), 0)
        self.assertEqual(self.q("'abc' NOT LIKE 'a_c'"), 0)
        with self.assertRaises(ExecutionError):
            self.q("1 LIKE 1")

    def test_functions(self):
        self.assertEqual(self.q("UPPER('aé')"), "Aé")
        self.assertEqual(self.q("typeof(1) || typeof(1.0) || typeof('') || typeof(NULL)"),
                         "integerrealtextnull")
        self.assertEqual(self.q("COALESCE(NULL, 2, 3)"), 2)
        with self.assertRaises(ExecutionError) as c:
            self.q("abs(1, 2)")
        self.assertEqual(str(c.exception), "wrong number of arguments to ABS")
        with self.assertRaises(ExecutionError) as c:
            self.q("nope(1)")
        self.assertEqual(str(c.exception), "no such function: nope")

    def test_type_errors(self):
        for e in ["1 + 'a'", "'a' || 1", "-'a'", "1 = 'a'", "length(1)"]:
            with self.assertRaises(ExecutionError, msg=e):
                self.q(e)


class DML(unittest.TestCase):
    def fails(self, db, sql, msg):
        with self.assertRaises(ExecutionError) as c:
            db.execute(sql)
        self.assertEqual(str(c.exception), msg)

    def test_constraints(self):
        db = make()
        self.fails(db, "INSERT INTO t VALUES (1, 'z', 1)", "UNIQUE constraint failed: t.id")
        self.fails(db, "INSERT INTO t (name) VALUES ('z')", "NOT NULL constraint failed: t.id")
        self.fails(db, "INSERT INTO t VALUES (9, 5, 1)",
                   "type mismatch for column name: expected TEXT, got INTEGER")
        self.fails(db, "INSERT INTO t VALUES (9.0, 'q', 1)",
                   "type mismatch for column id: expected INTEGER, got REAL")
        self.fails(db, "INSERT INTO t VALUES (9, 'q')", "expected 3 values, got 2")
        self.fails(db, "INSERT INTO t (id, id) VALUES (9, 9)", "duplicate column name: id")
        self.fails(db, "INSERT INTO t (zz) VALUES (9)", "no such column: zz")
        self.fails(db, "INSERT INTO t VALUES (7, 'x', 1), (7, 'y', 1)", "UNIQUE constraint failed: t.id")
        self.assertEqual(len(db.execute("select * from t")), 3)  # atomic
        db.execute("INSERT INTO t VALUES (7, NULL, 2)")
        self.assertEqual(db.execute("select typeof(v) from t where id=7"), [("real",)])

    def test_update_delete(self):
        db = make()
        db.execute("UPDATE t SET id = id + 1")
        self.assertEqual(db.execute("select id from t"), [(2,), (3,), (4,)])
        db.execute("CREATE TABLE s (a INTEGER, b INTEGER)")
        db.execute("INSERT INTO s VALUES (1, 2)")
        db.execute("UPDATE s SET a = b, b = a")
        self.assertEqual(db.execute("select a, b from s"), [(2, 1)])
        self.fails(db, "UPDATE t SET id = 2", "UNIQUE constraint failed: t.id")
        self.assertEqual(db.execute("select id from t"), [(2,), (3,), (4,)])
        db.execute("DELETE FROM t WHERE id > 2")
        self.assertEqual(db.execute("select id from t"), [(2,)])
        db.execute("DELETE FROM t")
        self.assertEqual(db.execute("select * from t"), [])

    def test_ddl(self):
        db = make()
        self.fails(db, "CREATE TABLE T (a INTEGER)", "table already exists: T")
        db.execute("CREATE TABLE IF NOT EXISTS T (a INTEGER)")
        self.fails(db, "CREATE TABLE x (a INTEGER, A TEXT)", "duplicate column name: A")
        self.fails(db, "CREATE TABLE x (a INTEGER PRIMARY KEY, b TEXT PRIMARY KEY)",
                   "multiple primary keys for table x")
        self.fails(db, "CREATE TABLE x (a INTEGER DEFAULT 'q')",
                   "type mismatch for column a: expected INTEGER, got TEXT")
        self.fails(db, "DROP TABLE nope", "no such table: nope")
        db.execute("DROP TABLE IF EXISTS nope")
        db.execute("DROP TABLE T")
        self.fails(db, "select * from t", "no such table: t")


class Select(unittest.TestCase):
    def test_columns_and_star(self):
        db = make()
        db.execute("select ID, name n, v + 1,  count(*)  from T group by id, name, v")
        self.assertEqual(db.columns, ["id", "n", "v + 1", "count(*)"])
        db.execute("select * from t")
        self.assertEqual(db.columns, ["id", "name", "v"])
        with self.assertRaises(ExecutionError):
            db.execute("select nope from t")
        self.assertEqual(db.columns, ["id", "name", "v"])

    def test_join(self):
        db = make()
        r = db.execute("select a.id, b.id from t a left join t b on b.id = a.id + 1")
        self.assertEqual(r, [(1, 2), (2, 3), (3, None)])
        r = db.execute("select x.name from t x join t y on x.id = y.id where y.id < 3")
        self.assertEqual(r, [("a",), ("b",)])
        with self.assertRaises(ExecutionError):
            db.execute("select id from t a join t b on 1")  # ambiguous
        with self.assertRaises(ExecutionError):
            db.execute("select * from t join t on 1")

    def test_aggregates(self):
        db = make()
        db.execute("create table e (x INTEGER)")
        self.assertEqual(db.execute("select count(*), sum(x), max(x) from e"), [(0, None, None)])
        self.assertEqual(db.execute("select count(*) from e group by x"), [])
        self.assertEqual(db.execute("select count(name), avg(id), sum(v) from t"), [(2, 2.0, 4.5)])
        with self.assertRaises(ExecutionError):
            db.execute("select id, count(*) from t")
        with self.assertRaises(ExecutionError):
            db.execute("select count(*) from t where count(*) > 1")
        with self.assertRaises(ExecutionError):
            db.execute("select sum(count(*)) from t")
        self.assertEqual(db.execute("select id from t group by id having id > 1 order by id desc"),
                         [(3,), (2,)])

    def test_order_limit_distinct(self):
        db = make()
        self.assertEqual(db.execute("select name from t order by name"), [(None,), ("a",), ("b",)])
        self.assertEqual(db.execute("select name from t order by 1 desc"), [("b",), ("a",), (None,)])
        self.assertEqual(db.execute("select id as k from t order by k desc limit 2 offset 1"),
                         [(2,), (1,)])
        self.assertEqual(db.execute("select distinct v from t"), [(1.5,)])
        with self.assertRaises(ExecutionError) as c:
            db.execute("select id from t order by 3")
        self.assertEqual(str(c.exception), "ORDER BY position 3 out of range")
        with self.assertRaises(SQLError):
            db.execute("select 1 offset 1")

    def test_no_from(self):
        db = connect()
        self.assertEqual(db.execute("select 1 where 0"), [])
        self.assertEqual(db.execute("select 1, 'x'"), [(1, "x")])


class Transactions(unittest.TestCase):
    def test_rollback_commit(self):
        db = make()
        db.execute("BEGIN")
        self.assertTrue(db.in_transaction)
        with self.assertRaises(ExecutionError):
            db.execute("BEGIN TRANSACTION")
        db.execute("DROP TABLE t")
        db.execute("CREATE TABLE u (a INTEGER)")
        with self.assertRaises(ExecutionError):
            db.execute("CREATE TABLE u (a INTEGER)")
        self.assertTrue(db.in_transaction)
        db.execute("ROLLBACK")
        self.assertFalse(db.in_transaction)
        self.assertEqual(len(db.execute("select * from t")), 3)
        with self.assertRaises(ExecutionError) as c:
            db.execute("COMMIT")
        self.assertEqual(str(c.exception), "no transaction is active")
        db.execute("BEGIN")
        db.execute("DELETE FROM t")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(len(db.execute("select * from t")), 3)


class Scripts(unittest.TestCase):
    def test_script(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.executescript("create table a (x integer); select from")
        with self.assertRaises(ExecutionError):
            db.execute("select * from a")
        self.assertEqual(db.executescript(""), [])
        self.assertEqual(db.executescript(";;create table a (x integer);; insert into a values (1);"
                                          "select x from a"), [(1,)])
        with self.assertRaises(ExecutionError):
            db.executescript("insert into a values (2); insert into a values ('x'); insert into a values (3)")
        self.assertEqual(db.execute("select count(*) from a"), [(2,)])
        with self.assertRaises(TypeError):
            db.execute(1)
        with self.assertRaises(TypeError):
            db.executescript(b"x")


class Persistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.mini")

    def tearDown(self):
        self.dir.cleanup()

    def slurp(self):
        with open(self.path, "rb") as f:
            return f.read().decode("utf-8")

    def spit(self, content):
        with open(self.path, "wb") as f:
            f.write(content.encode("utf-8"))

    def test_roundtrip(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""CREATE TABLE T (Id INTEGER PRIMARY KEY, r REAL DEFAULT 1, s TEXT NOT NULL DEFAULT 'é');
                            INSERT INTO T (Id, r) VALUES (1, 1.0), (2, 2.5)""")
        lines = self.slurp().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertTrue(lines[1].startswith('{"table": "T", "columns": [{"name": "Id"'))
        self.assertEqual(lines[3], '[2, 2.5, "\\u00e9"]')
        self.assertEqual(lines[-1], "")
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from t"), [(1, 1.0, "é"), (2, 2.5, "é")])
        self.assertIsInstance(db2.execute("select r from t")[0][0], float)
        self.assertEqual(db2.execute("select * from t"), db.execute("select * from t"))
        self.assertEqual(db2.columns, ["Id", "r", "s"])

    def test_transaction_writes_only_on_commit(self):
        db = connect(self.path)
        db.execute("create table a (x integer)")
        before = self.slurp()
        db.execute("begin")
        db.execute("insert into a values (1)")
        self.assertEqual(self.slurp(), before)
        db.execute("commit")
        self.assertNotEqual(self.slurp(), before)

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("create table a (x integer)")
        before = self.slurp()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into a values (1)")
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        self.assertEqual(self.slurp(), before)
        self.assertEqual(db.execute("select * from a"), [])
        db.execute("begin")
        db.execute("insert into a values (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from a"), [(1,)])

    def test_corrupt_and_empty(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("create table a (x integer)"), [])
        for content in ["bogus\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table": "a", "columns": [{"name": "x", "type": "INTEGER", '
                        '"primary_key": false, "not_null": false, "unique": false, "default": null}], '
                        '"rows": 2}\n[1]\n']:
            self.spit(content)
            with self.assertRaises(ExecutionError) as c:
                connect(self.path)
            self.assertTrue(str(c.exception).startswith("corrupt database file"))
        self.spit("MINISQL 1\n")
        self.assertEqual(connect(self.path).execute("select 1"), [(1,)])


class Hardening(unittest.TestCase):
    def test_like_is_not_exponential(self):
        db = connect()
        self.assertEqual(db.execute("select ? like ?".replace("?", "'%s'") %
                                    ("a" * 60, "%a" * 12 + "b")), [(0,)])
        self.assertEqual(db.execute("select 'abcabc' like '%c_b%', 'ab' like 'a%%b%'"), [(1, 1)])

    def test_deep_nesting_is_an_error_class(self):
        db = connect()
        for sql in ["select " + "(" * 5000 + "1" + ")" * 5000, "select " + "not " * 5000 + "1"]:
            with self.assertRaises((SQLError, ExecutionError)):
                db.execute(sql)

    def test_parenthesised_column_name_is_source_text(self):
        db = make()
        db.execute("select (id), ID from t")
        self.assertEqual(db.columns, ["(id)", "id"])

    def test_non_finite_floats_not_persisted(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.db")
            db = connect(path)
            db.execute("create table a (r real)")
            with self.assertRaises(ExecutionError):
                db.execute("insert into a values (1e308 * 10)")
            self.assertEqual(db.execute("select * from a"), [])

    def test_existing_tmp_file_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.db")
            with open(path + ".tmp", "w") as f:
                f.write("USER DATA")
            connect(path).execute("create table a (r real)")
            with open(path + ".tmp") as f:
                self.assertEqual(f.read(), "USER DATA")

    def test_corrupt_values(self):
        head = ('MINISQL 1\n{"table": "a", "columns": [{"name": "x", "type": "REAL", "primary_key": '
                'true, "not_null": true, "unique": true, "default": null}], "rows": 2}\n')
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.db")
            for rows in ["[1]\n[1]\n", "[null]\n[2]\n", "[%s]\n[2]\n" % ("9" * 400)]:
                with open(path, "wb") as f:
                    f.write((head + rows).encode())
                with self.assertRaises(ExecutionError):
                    connect(path)


if __name__ == "__main__":
    unittest.main()
