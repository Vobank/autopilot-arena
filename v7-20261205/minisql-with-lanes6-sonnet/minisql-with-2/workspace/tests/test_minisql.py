import json
import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def run_(self, sql):
        return self.db.execute(sql)

    def bad(self, sql, exc=ExecutionError, msg=None):
        with self.assertRaises(exc) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)
        return cm.exception


class TestLexer(Base):
    def test_positions(self):
        e = self.bad("SELECT 1 FROM\n  t WHERE @", SQLError)
        self.assertEqual((e.line, e.column), (2, 11))
        self.assertEqual(str(e).split(":")[:2], ["2", "11"])

    def test_numbers(self):
        self.assertEqual(self.run_("SELECT 1., .5, 1e3, 2.5E-1, 10"), [(1.0, 0.5, 1000.0, 0.25, 10)])
        e = self.bad("SELECT 12abc", SQLError)
        self.assertEqual((e.line, e.column), (1, 8))
        self.assertEqual(self.run_("SELECT 1--2\n"), [(1,)])

    def test_strings_and_comments(self):
        self.assertEqual(self.run_("SELECT 'it''s' /* c */ -- x"), [("it's",)])
        e = self.bad("SELECT 'abc", SQLError)
        self.assertEqual((e.line, e.column), (1, 8))
        e = self.bad("SELECT 1 /* x", SQLError)
        self.assertEqual((e.line, e.column), (1, 10))

    def test_lex_error_before_syntax_error(self):
        e = self.bad("SELECT FROM FROM #", SQLError)
        self.assertEqual(e.column, 18)

    def test_syntax_error_positions(self):
        e = self.bad("SELECT 1 +", SQLError)
        self.assertEqual((e.line, e.column), (1, 11))
        e = self.bad("SELECT 1 +  -- hi\n", SQLError)
        self.assertEqual((e.line, e.column), (2, 1))
        e = self.bad("SELECT 1 SELECT", SQLError)
        self.assertEqual(e.column, 10)
        e = self.bad("  -- nothing\n ", SQLError)
        self.assertEqual((e.line, e.column), (2, 2))
        self.bad("SELECT 1; SELECT 2", SQLError)

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.db.execute(5)
        with self.assertRaises(TypeError):
            self.db.executescript(None)


class TestDepth(Base):
    def test_deep_nesting(self):
        self.bad("SELECT " + "(" * 5000 + "1" + ")" * 5000, SQLError)
        self.bad("SELECT " + "NOT " * 5000 + "1", SQLError)
        self.bad("SELECT " + "+".join(["1"] * 5000), (SQLError, ExecutionError))
        self.assertEqual(self.run_("SELECT 1"), [(1,)])


class TestDDL(Base):
    def test_create_drop(self):
        self.run_("CREATE TABLE T (Id INTEGER PRIMARY KEY, n TEXT NOT NULL DEFAULT 'x')")
        self.bad("CREATE TABLE t (a INTEGER)", msg="table already exists: t")
        self.run_("CREATE TABLE IF NOT EXISTS t (a INTEGER)")
        self.bad("CREATE TABLE u (a INTEGER, A TEXT)", msg="duplicate column name: A")
        self.bad("CREATE TABLE u (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)",
                 msg="multiple primary keys for table u")
        self.bad("CREATE TABLE u (a INTEGER DEFAULT 'x')")
        self.run_("CREATE TABLE u (a REAL DEFAULT -1)")
        self.run_("DROP TABLE t")
        self.bad("DROP TABLE T", msg="no such table: T")
        self.run_("DROP TABLE IF EXISTS t")

    def test_script_semantics(self):
        self.bad("CREATE TABLE a (x INTEGER); SELECT FROM", SQLError)
        self.assertRaises(ExecutionError, self.db.execute, "SELECT * FROM a")
        with self.assertRaises(ExecutionError):
            self.db.executescript("CREATE TABLE a (x INTEGER); SELECT * FROM nope; DROP TABLE a")
        self.assertEqual(self.run_("SELECT * FROM a"), [])
        self.assertEqual(self.db.executescript(";;"), [])


class TestDML(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT UNIQUE, score REAL DEFAULT 1,
                            note TEXT NOT NULL DEFAULT 'n');
            INSERT INTO t (id, name) VALUES (1, 'a'), (2, 'b'), (3, NULL), (4, NULL);""")

    def test_insert_errors(self):
        self.bad("INSERT INTO t VALUES (9)", msg="expected 4 values, got 1")
        self.bad("INSERT INTO t (id, id) VALUES (1, 2)", msg="duplicate column name: id")
        self.bad("INSERT INTO t (zz) VALUES (1)", msg="no such column: zz")
        self.bad("INSERT INTO t (id) VALUES ('x')",
                 msg="type mismatch for column id: expected INTEGER, got TEXT")
        self.bad("INSERT INTO t (id) VALUES (3.0)",
                 msg="type mismatch for column id: expected INTEGER, got REAL")
        self.bad("INSERT INTO t (name) VALUES ('q')", msg="NOT NULL constraint failed: t.id")
        self.bad("INSERT INTO t (id, name) VALUES (7, 'a')", msg="UNIQUE constraint failed: t.name")
        self.bad("INSERT INTO t (id) VALUES (7), (7)", msg="UNIQUE constraint failed: t.id")
        self.bad("INSERT INTO t (id) VALUES (id)")
        self.assertEqual(len(self.run_("SELECT * FROM t")), 4)  # atomic

    def test_real_coercion_and_unique_1_1_0(self):
        self.run_("INSERT INTO t (id, score) VALUES (5, 7)")
        self.assertEqual(self.run_("SELECT score, typeof(score) FROM t WHERE id = 5"), [(7.0, "real")])
        self.db.execute("CREATE TABLE r (x REAL UNIQUE)")
        self.db.execute("INSERT INTO r VALUES (1)")
        self.bad("INSERT INTO r VALUES (1.0)")

    def test_update(self):
        self.run_("UPDATE t SET id = id + 10")
        self.assertEqual([r[0] for r in self.run_("SELECT id FROM t")], [11, 12, 13, 14])
        self.run_("UPDATE t SET id = id - 10")
        self.bad("UPDATE t SET id = 1 WHERE id = 2", msg="UNIQUE constraint failed: t.id")
        self.bad("UPDATE t SET name = NULL, id = 'x'")
        self.bad("UPDATE t SET nope = 1", msg="no such column: nope")
        self.bad("UPDATE t SET id = 1, ID = 2", msg="duplicate column name: ID")
        self.assertEqual([r[0] for r in self.run_("SELECT id FROM t")], [1, 2, 3, 4])
        self.db.execute("CREATE TABLE s (a INTEGER, b INTEGER)")
        self.db.execute("INSERT INTO s VALUES (1, 2)")
        self.db.execute("UPDATE s SET a = b, b = a")
        self.assertEqual(self.run_("SELECT a, b FROM s"), [(2, 1)])

    def test_delete(self):
        self.run_("DELETE FROM t WHERE name IS NULL")
        self.assertEqual(self.run_("SELECT id FROM t"), [(1,), (2,)])
        self.bad("DELETE FROM t WHERE name")
        self.run_("DELETE FROM t")
        self.assertEqual(self.run_("SELECT id FROM t"), [])
        self.run_("INSERT INTO t (id) VALUES (1)")  # index rebuilt


class TestExpr(Base):
    def v(self, e):
        return self.run_("SELECT " + e)[0][0]

    def test_arith(self):
        self.assertEqual([self.v(x) for x in ("7/2", "-7/2", "-7 % 3", "7.0/2", "1/0", "1 % 0.0", "5.5 % 2")],
                         [3, -3, -1, 3.5, None, None, 1.5])
        self.assertEqual(self.v("2 + 3 * 4 - -1"), 15)
        self.assertEqual(self.v("1 + NULL"), None)

    def test_logic(self):
        self.assertEqual([self.v(x) for x in ("1 = 1.0", "NULL = NULL", "NULL IS NULL", "1 IS NOT NULL",
                                              "0 AND NULL", "1 AND NULL", "NULL OR 1", "NULL OR 0",
                                              "NOT NULL", "NOT 0", "'a' < 'b'")],
                         [1, None, 1, 1, 0, None, 1, None, None, 1, 1])
        self.bad("SELECT 0 AND 'a' < 1")
        self.bad("SELECT 1 < 'a'")
        self.bad("SELECT NOT 'a'")

    def test_in_between_like(self):
        self.assertEqual([self.v(x) for x in ("2 IN (1, 2)", "3 IN (1, NULL)", "3 NOT IN (1, 2)",
                                              "NULL IN (1)", "3 NOT IN (1, NULL)", "2 BETWEEN 1 AND 3",
                                              "2 NOT BETWEEN 1 AND 3", "'abc' LIKE 'a%'", "'abc' LIKE 'a_'",
                                              "'a\nb' LIKE '%b'", "'ABC' LIKE 'abc'", "'a' || 'b' LIKE 'ab'",
                                              "1 = 1 = 1")],
                         [1, None, 1, None, None, 1, 0, 1, 0, 1, 0, 1, 1])
        self.bad("SELECT 'a' || 1")
        self.bad("SELECT 1 NOT 2", SQLError)

    def test_functions(self):
        self.assertEqual([self.v(x) for x in ("UPPER('aé')", "lower('AB')", "LENGTH('héé')", "ABS(-2.5)",
                                              "TYPEOF(NULL)", "typeof(1.5)", "COALESCE(NULL, NULL, 3)",
                                              "UPPER(NULL)")],
                         ["Aé", "ab", 3, 2.5, "null", "real", 3, None])
        self.bad("SELECT UPPER()", msg="wrong number of arguments to UPPER")
        self.bad("SELECT nope(1)", msg="no such function: nope")
        self.bad("SELECT ABS('x')")
        self.bad("SELECT 1 WHERE count(*) > 0", msg="misuse of aggregate function COUNT")


class TestSelect(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE emp (id INTEGER PRIMARY KEY, name TEXT, dept INTEGER, sal REAL);
            CREATE TABLE dept (id INTEGER PRIMARY KEY, title TEXT);
            INSERT INTO dept VALUES (1, 'eng'), (2, 'ops'), (3, 'hr');
            INSERT INTO emp VALUES (1, 'ann', 1, 10), (2, 'bob', 1, 20), (3, 'cy', 2, NULL), (4, 'di', NULL, 5);
        """)

    def test_joins(self):
        r = self.run_("SELECT e.name, d.title FROM emp e JOIN dept d ON e.dept = d.id")
        self.assertEqual(r, [("ann", "eng"), ("bob", "eng"), ("cy", "ops")])
        r = self.run_("SELECT name, title FROM emp LEFT OUTER JOIN dept d ON dept = d.id")
        self.assertEqual(r[-1], ("di", None))
        self.assertEqual(self.db.columns, ["name", "title"])
        self.bad("SELECT id FROM emp JOIN dept ON 1", msg="ambiguous column name: id")
        self.bad("SELECT emp.id FROM emp e", msg="no such column: emp.id")
        self.bad("SELECT * FROM emp JOIN emp ON 1")

    def test_columns(self):
        self.run_("SELECT *, e.* FROM emp e WHERE 0")
        self.assertEqual(self.db.columns, ["id", "name", "dept", "sal"] * 2)
        self.run_("SELECT NAME, sal /* c */ + 1, count (*) c FROM emp GROUP BY NAME, sal")
        self.assertEqual(self.db.columns, ["name", "sal /* c */ + 1", "c"])
        self.bad("SELECT FROM", SQLError)
        self.assertEqual(self.db.columns, ["name", "sal /* c */ + 1", "c"])

    def test_aggregates(self):
        self.assertEqual(self.run_("SELECT COUNT(*), COUNT(sal), SUM(sal), AVG(sal), MIN(name), MAX(dept) FROM emp"),
                         [(4, 3, 35.0, 35.0 / 3, "ann", 2)])
        self.assertEqual(self.run_("SELECT COUNT(*), SUM(id), MAX(id) FROM emp WHERE 0"), [(0, None, None)])
        self.assertEqual(self.run_("SELECT dept FROM emp WHERE 0 GROUP BY dept"), [])
        self.assertEqual(self.run_("SELECT SUM(dept) FROM emp"), [(4,)])
        self.assertEqual(self.run_("SELECT dept, COUNT(*) FROM emp GROUP BY dept HAVING COUNT(*) >= 1 ORDER BY dept"),
                         [(None, 1), (1, 2), (2, 1)])
        self.bad("SELECT name, COUNT(*) FROM emp")
        self.bad("SELECT COUNT(SUM(id)) FROM emp")
        self.bad("SELECT MIN(id + name) FROM emp")
        self.bad("SELECT 1 FROM emp GROUP BY COUNT(*)")

    def test_order_distinct_limit(self):
        self.assertEqual(self.run_("SELECT name FROM emp ORDER BY sal DESC"), [("bob",), ("ann",), ("di",), ("cy",)])
        self.assertEqual(self.run_("SELECT name n FROM emp ORDER BY n DESC LIMIT 2 OFFSET 1"), [("cy",), ("bob",)])
        self.assertEqual(self.run_("SELECT DISTINCT dept FROM emp ORDER BY 1"), [(None,), (1,), (2,)])
        self.assertEqual(self.run_("SELECT dept FROM emp ORDER BY dept DESC, id DESC"), [(2,), (1,), (1,), (None,)])
        self.bad("SELECT name FROM emp ORDER BY 2", msg="ORDER BY position 2 out of range")
        self.bad("SELECT name FROM emp ORDER BY name, id + name", ExecutionError)
        self.bad("SELECT name FROM emp ORDER BY )", SQLError)
        self.bad("SELECT 1 OFFSET 1", SQLError)

    def test_no_from_and_where_text(self):
        self.assertEqual(self.run_("SELECT 1 + 1 AS two"), [(2,)])
        self.bad("SELECT 1 WHERE 'a'")
        self.bad("SELECT * ")
        self.bad("SELECT x FROM nothing", msg="no such table: nothing")


class TestTransactions(Base):
    def test_commit_rollback(self):
        self.run_("CREATE TABLE t (a INTEGER UNIQUE)")
        self.run_("BEGIN")
        self.assertTrue(self.db.in_transaction)
        self.bad("BEGIN TRANSACTION", msg="cannot start a transaction within a transaction")
        self.run_("INSERT INTO t VALUES (1)")
        self.bad("INSERT INTO t VALUES (1)")
        self.run_("CREATE TABLE u (b INTEGER)")
        self.run_("DROP TABLE t")
        self.run_("ROLLBACK")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.run_("SELECT * FROM t"), [])
        self.bad("SELECT * FROM u")
        self.bad("COMMIT", msg="no transaction is active")
        self.bad("ROLLBACK", msg="no transaction is active")
        self.run_("BEGIN")
        self.run_("INSERT INTO t VALUES (2)")
        self.run_("COMMIT TRANSACTION")
        self.run_("BEGIN")
        self.run_("DELETE FROM t")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.run_("SELECT * FROM t"), [(2,)])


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
        db.executescript("""CREATE TABLE Tt (Id INTEGER PRIMARY KEY, r REAL DEFAULT 1.5, s TEXT);
                            INSERT INTO Tt (Id, s) VALUES (1, 'é'), (2, NULL); UPDATE Tt SET r = 1 WHERE Id = 2""")
        lines = self.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        head = json.loads(lines[1])
        self.assertEqual(head["table"], "Tt")
        self.assertEqual(head["rows"], 2)
        self.assertEqual(list(head["columns"][0]), ["name", "type", "primary_key", "not_null", "unique", "default"])
        self.assertEqual(lines[2], '[1, 1.5, "\\u00e9"]')
        self.assertEqual(lines[-1], "")
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT Id, r, s FROM tt"), [(1, 1.5, "é"), (2, 1.0, None)])
        self.assertIsInstance(db2.execute("SELECT r FROM tt")[0][0], float)
        self.assertEqual(db2.execute("SELECT * FROM tt WHERE 0"), [])
        self.assertEqual(db2.columns, ["Id", "r", "s"])
        self.assertRaises(ExecutionError, db2.execute, "INSERT INTO tt (id) VALUES (1)")

    def test_transaction_writes_only_on_commit(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        self.assertNotIn("[1]", self.read())
        db.execute("COMMIT")
        self.assertIn("[1]", self.read())

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO t VALUES (1)")
        self.assertEqual(db.execute("SELECT * FROM t"), [])
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            self.assertRaises(ExecutionError, db.execute, "COMMIT")
        self.assertTrue(db.in_transaction)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(1,)])

    def test_corrupt(self):
        for content in (b"NOPE\n", b"MINISQL 1\n{bad\n", b"\xff\xfe",
                        b'MINISQL 1\n{"table": "t", "columns": [], "rows": 1}\n'):
            with open(self.path, "wb") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertIn("corrupt database file", str(cm.exception))
        with open(self.path, "wb") as f:
            f.write(b"")
        self.assertEqual(connect(self.path).tables, {})
        good = ('MINISQL 1\n{"table": "t", "columns": [{"name": "a", "type": "INTEGER", "primary_key": false,'
                ' "not_null": false, "unique": false, "default": null}], "rows": 2}\n[1]\n')
        with open(self.path, "w") as f:
            f.write(good)
        self.assertRaises(ExecutionError, connect, self.path)

    def test_deep_json_is_corrupt(self):
        with open(self.path, "w") as f:
            f.write("MINISQL 1\n" + "[" * 100000 + "\n")
        self.assertRaises(ExecutionError, connect, self.path)

    def test_pathlike(self):
        import pathlib
        db = connect(pathlib.Path(self.path))
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertTrue(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
