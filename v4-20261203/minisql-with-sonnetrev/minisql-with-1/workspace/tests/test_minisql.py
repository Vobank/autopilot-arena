import json
import os
import pathlib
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
        return cm.exception

    def test_positions(self):
        e = self.err("SELECT 1\n  FROM @")
        self.assertEqual((e.line, e.column), (2, 8))
        self.assertTrue(str(e).startswith("2:8: "))

    def test_number_followed_by_letter(self):
        e = self.err("SELECT 12abc")
        self.assertEqual((e.line, e.column), (1, 8))
        self.assertEqual(self.err("SELECT 1e").column, 8)

    def test_unterminated(self):
        self.assertEqual(self.err("SELECT 'abc''").column, 8)
        self.assertEqual(self.err("SELECT 1 /* x").column, 10)

    def test_lexical_before_syntax(self):
        self.assertEqual(self.err("SELECT FROM FROM #").column, 18)

    def test_end_of_input_position(self):
        e = self.err("SELECT -- c\n")
        self.assertEqual((e.line, e.column), (2, 1))
        e = self.err("SELECT 1 +")
        self.assertEqual((e.line, e.column), (1, 11))

    def test_literals_and_comments(self):
        db = connect()
        self.assertEqual(db.execute("SELECT 1--2\n"), [(1,)])
        self.assertEqual(db.execute("SELECT 'it''s' /* c */"), [("it's",)])
        self.assertEqual(db.execute("SELECT 1., .5, 1e3, 2.5E-1"), [(1.0, 0.5, 1000.0, 0.25)])
        big = 123456789012345678901234567890
        self.assertEqual(db.execute("SELECT %d" % big), [(big,)])

    def test_reserved_word_not_identifier(self):
        self.err("CREATE TABLE select (a INTEGER)")


class StatementTests(unittest.TestCase):
    def test_execute_single(self):
        db = connect()
        self.assertEqual(db.execute(";SELECT 1;"), [(1,)])
        with self.assertRaises(SQLError) as cm:
            db.execute("SELECT 1; SELECT 2")
        self.assertEqual(cm.exception.column, 11)
        with self.assertRaises(SQLError):
            db.execute(" ; ")
        with self.assertRaises(TypeError):
            db.execute(b"SELECT 1")
        with self.assertRaises(TypeError):
            db.executescript(None)

    def test_script_parses_all_first(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.executescript("CREATE TABLE t (a INTEGER); SELEC 1")
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM t")
        self.assertEqual(db.executescript(""), [])
        self.assertEqual(db.executescript(
            "CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (4); SELECT a FROM t;;"), [(4,)])

    def test_script_stops_on_failure(self):
        db = connect()
        with self.assertRaises(ExecutionError):
            db.executescript("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES ('x'); CREATE TABLE u (a INTEGER)")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(0,)])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM u")

    def test_exception_hierarchy(self):
        self.assertTrue(issubclass(SQLError, ValueError))
        self.assertFalse(issubclass(ExecutionError, (SQLError, ValueError)))


class DDLTests(unittest.TestCase):
    def test_errors(self):
        db = db_with("CREATE TABLE Foo (Id INTEGER PRIMARY KEY, n TEXT)")
        for sql, msg in [
            ("CREATE TABLE FOO (a INTEGER)", "table already exists: FOO"),
            ("CREATE TABLE x (a INTEGER, A TEXT)", "duplicate column name: A"),
            ("CREATE TABLE x (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)", "multiple primary keys for table x"),
            ("DROP TABLE nope", "no such table: nope"),
            ("CREATE TABLE x (a INTEGER DEFAULT 'q')", "type mismatch for column a: expected INTEGER, got TEXT"),
        ]:
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        db.execute("CREATE TABLE IF NOT EXISTS foo (z TEXT)")
        db.execute("DROP TABLE IF EXISTS nope")
        db.execute("DROP TABLE FOO")
        db.execute("CREATE TABLE foo (z TEXT)")

    def test_declared_names_in_messages(self):
        db = db_with("CREATE TABLE Foo (Id INTEGER PRIMARY KEY, N TEXT NOT NULL UNIQUE DEFAULT 'd')")
        for sql, msg in [
            ("INSERT INTO foo (id) VALUES (NULL)", "NOT NULL constraint failed: Foo.Id"),
            ("INSERT INTO foo (id, n) VALUES (1.0, 'x')", "type mismatch for column Id: expected INTEGER, got REAL"),
            ("INSERT INTO foo (id) VALUES (1), (2)", "UNIQUE constraint failed: Foo.N"),
            ("INSERT INTO foo (id, n) VALUES (3, 'd'), (4, 'd')", "UNIQUE constraint failed: Foo.N"),
        ]:
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM foo"), [(0,)])
        db.execute("INSERT INTO foo VALUES (1, 'a')")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("INSERT INTO foo VALUES (1, 'z')")
        self.assertEqual(str(cm.exception), "UNIQUE constraint failed: Foo.Id")


class DMLTests(unittest.TestCase):
    def test_insert_rules(self):
        db = db_with("CREATE TABLE t (a INTEGER, b REAL DEFAULT 2, c TEXT UNIQUE)")
        db.execute("INSERT INTO t (a, c) VALUES (1, 'x'), (2, NULL), (3, NULL)")
        self.assertEqual(db.execute("SELECT * FROM t"), [(1, 2.0, "x"), (2, 2.0, None), (3, 2.0, None)])
        self.assertIsInstance(db.execute("SELECT b FROM t")[0][0], float)
        for sql, msg in [
            ("INSERT INTO t VALUES (1, 2)", "expected 3 values, got 2"),
            ("INSERT INTO t (a, z) VALUES (1, 2)", "no such column: z"),
            ("INSERT INTO t (a, A) VALUES (1, 2)", "duplicate column name: A"),
            ("INSERT INTO t (a) VALUES (b)", "no such column: b"),
            ("INSERT INTO t (c) VALUES ('X'), ('X')", "UNIQUE constraint failed: t.c"),
        ]:
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        db.execute("INSERT INTO t (c) VALUES ('X')")  # text is case-sensitive
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(4,)])

    def test_unique_int_float_collide(self):
        db = db_with("CREATE TABLE t (a REAL UNIQUE)")
        db.execute("INSERT INTO t VALUES (1)")
        with self.assertRaises(ExecutionError):
            db.execute("INSERT INTO t VALUES (1.0)")

    def test_update(self):
        db = db_with("CREATE TABLE t (id INTEGER UNIQUE, a INTEGER, b INTEGER);"
                     "INSERT INTO t VALUES (1, 10, 20), (2, 30, 40), (3, 50, 60)")
        db.execute("UPDATE t SET id = id + 1")
        db.execute("UPDATE t SET a = b, b = a WHERE id > 2")
        self.assertEqual(db.execute("SELECT * FROM t"), [(2, 10, 20), (3, 40, 30), (4, 60, 50)])
        with self.assertRaises(ExecutionError) as cm:
            db.execute("UPDATE t SET id = 7, a = 'x'")
        self.assertIn("type mismatch", str(cm.exception))
        with self.assertRaises(ExecutionError) as cm:
            db.execute("UPDATE t SET id = 1")
        self.assertEqual(str(cm.exception), "UNIQUE constraint failed: t.id")
        self.assertEqual(db.execute("SELECT id FROM t"), [(2,), (3,), (4,)])
        with self.assertRaises(ExecutionError):
            db.execute("UPDATE t SET a = 1, A = 2")

    def test_delete_and_where_truth(self):
        db = db_with("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (0), (1), (NULL), (5)")
        with self.assertRaises(ExecutionError):
            db.execute("DELETE FROM t WHERE 'x'")
        db.execute("DELETE FROM t WHERE a")
        self.assertEqual(db.execute("SELECT a FROM t"), [(0,), (None,)])
        db.execute("DELETE FROM t")
        self.assertEqual(db.execute("SELECT a FROM t"), [])


class ExpressionTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def q(self, expr):
        return self.db.execute("SELECT " + expr)[0][0]

    def test_arithmetic(self):
        self.assertEqual(self.q("7/2"), 3)
        self.assertEqual(self.q("-7/2"), -3)
        self.assertEqual(self.q("-7 % 3"), -1)
        self.assertEqual(self.q("7.5 % 2"), 1.5)
        self.assertIsNone(self.q("1/0"))
        self.assertIsNone(self.q("1 % 0.0"))
        self.assertIsInstance(self.q("1 + 2.0"), float)
        self.assertEqual(self.q("2 * 3 + 4 * 5"), 26)
        self.assertEqual(self.q("- - 3"), 3)
        with self.assertRaises(ExecutionError):
            self.q("'a' + 1")
        with self.assertRaises(ExecutionError):
            self.q("NULL + 'a'")

    def test_three_valued_logic(self):
        self.assertEqual(self.q("1 = 1.0"), 1)
        self.assertIsNone(self.q("NULL = NULL"))
        self.assertEqual(self.q("NULL IS NULL"), 1)
        self.assertEqual(self.q("0 AND NULL"), 0)
        self.assertIsNone(self.q("1 AND NULL"))
        self.assertEqual(self.q("1 OR NULL"), 1)
        self.assertIsNone(self.q("0 OR NULL"))
        self.assertIsNone(self.q("NOT NULL"))
        self.assertEqual(self.q("NOT 0 = 1"), 1)
        self.assertEqual(self.q("1 = 1 = 1"), 1)
        with self.assertRaises(ExecutionError):
            self.q("0 AND 'a' < 1")
        with self.assertRaises(ExecutionError):
            self.q("1 < 'a'")

    def test_in_between_like(self):
        self.assertEqual(self.q("2 IN (1, 2, NULL)"), 1)
        self.assertIsNone(self.q("3 IN (1, 2, NULL)"))
        self.assertEqual(self.q("3 IN (1, 2)"), 0)
        self.assertEqual(self.q("3 NOT IN (1, 2)"), 1)
        self.assertIsNone(self.q("NULL IN (1)"))
        with self.assertRaises(ExecutionError):
            self.q("1 IN (2, 'a')")
        self.assertEqual(self.q("5 BETWEEN 1 AND 10"), 1)
        self.assertEqual(self.q("5 NOT BETWEEN 1 AND 4 + 1"), 0)
        self.assertEqual(self.q("'abc' LIKE 'a_c'"), 1)
        self.assertEqual(self.q("'a\nb' LIKE 'a%'"), 1)
        self.assertEqual(self.q("'ABC' LIKE 'abc'"), 0)
        self.assertEqual(self.q("'abc' NOT LIKE 'a.c'"), 1)
        self.assertEqual(self.q("'abc' LIKE 'a' || '%'"), 1)
        with self.assertRaises(ExecutionError):
            self.q("1 LIKE '1'")

    def test_concat(self):
        self.assertEqual(self.q("'a' || 'b' || 'c'"), "abc")
        self.assertIsNone(self.q("'a' || NULL"))
        with self.assertRaises(ExecutionError):
            self.q("'a' || 1")

    def test_functions(self):
        self.assertEqual(self.q("UPPER('aéz')"), "AéZ")
        self.assertEqual(self.q("lower('ABÉ')"), "abÉ")
        self.assertEqual(self.q("LENGTH('héllo')"), 5)
        self.assertEqual(self.q("ABS(-2.5)"), 2.5)
        self.assertEqual(self.q("TYPEOF(1) || TYPEOF(1.0) || TYPEOF('') || TYPEOF(NULL)"), "integerrealtextnull")
        self.assertEqual(self.q("COALESCE(NULL, NULL, 3, 4)"), 3)
        self.assertIsNone(self.q("UPPER(NULL)"))
        with self.assertRaises(ExecutionError) as cm:
            self.q("upper(1, 2)")
        self.assertEqual(str(cm.exception), "wrong number of arguments to UPPER")
        with self.assertRaises(ExecutionError) as cm:
            self.q("Nope(1)")
        self.assertEqual(str(cm.exception), "no such function: Nope")
        with self.assertRaises(ExecutionError):
            self.q("LENGTH(1)")

    def test_aggregate_misuse(self):
        db = db_with("CREATE TABLE t (a INTEGER)")
        for sql in ["SELECT a FROM t WHERE COUNT(*) > 1", "SELECT SUM(COUNT(a)) FROM t",
                    "SELECT a FROM t GROUP BY MAX(a)", "SELECT a FROM t JOIN t u ON SUM(1)"]:
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertIn("misuse of aggregate function", str(cm.exception))


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.db = db_with("""
            CREATE TABLE emp (id INTEGER PRIMARY KEY, name TEXT, dept INTEGER, sal REAL);
            CREATE TABLE dept (id INTEGER PRIMARY KEY, title TEXT);
            INSERT INTO dept VALUES (1, 'eng'), (2, 'ops'), (3, 'empty');
            INSERT INTO emp VALUES (1, 'ann', 1, 10), (2, 'bob', 1, 20), (3, 'cy', 2, NULL), (4, 'di', NULL, 5);
        """)

    def test_columns(self):
        self.db.execute("SELECT EMP.NAME, id AS Ident, count(*),  sal +  1 /* c */ FROM emp GROUP BY name, id, sal")
        self.assertEqual(self.db.columns, ["name", "Ident", "count(*)", "sal +  1"])
        self.db.execute("SELECT * FROM emp e JOIN dept d ON d.id = e.dept")
        self.assertEqual(self.db.columns, ["id", "name", "dept", "sal", "id", "title"])
        self.db.execute("SELECT d.* FROM emp e JOIN dept d ON d.id = e.dept")
        self.assertEqual(self.db.columns, ["id", "title"])
        with self.assertRaises(ExecutionError):
            self.db.execute("SELECT zzz FROM emp")
        self.assertEqual(self.db.columns, ["id", "title"])

    def test_joins(self):
        r = self.db.execute("SELECT e.name, d.title FROM emp e LEFT JOIN dept d ON d.id = e.dept ORDER BY e.id")
        self.assertEqual(r, [("ann", "eng"), ("bob", "eng"), ("cy", "ops"), ("di", None)])
        r = self.db.execute("SELECT d.title, e.name FROM dept d INNER JOIN emp e ON d.id = e.dept")
        self.assertEqual(r, [("eng", "ann"), ("eng", "bob"), ("ops", "cy")])
        r = self.db.execute(
            "SELECT d.title, e.name FROM dept d LEFT OUTER JOIN emp e ON d.id = e.dept WHERE e.name IS NULL")
        self.assertEqual(r, [("empty", None)])

    def test_name_resolution(self):
        for sql, msg in [
            ("SELECT id FROM emp JOIN dept ON 1", "ambiguous column name: id"),
            ("SELECT x.id FROM emp", "no such column: x.id"),
            ("SELECT emp.id FROM emp e", "no such column: emp.id"),
            ("SELECT * FROM nope", "no such table: nope"),
            ("SELECT 1 FROM emp WHERE q = 1 AND 1", "no such column: q"),
        ]:
            with self.assertRaises(ExecutionError) as cm:
                self.db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        with self.assertRaises(ExecutionError):
            self.db.execute("SELECT 1 FROM emp JOIN emp ON 1")
        self.db.execute("SELECT 1 FROM emp a JOIN emp b ON a.id = b.id")
        with self.assertRaises(ExecutionError):
            self.db.execute("DELETE FROM emp WHERE zz = 1")

    def test_group_by(self):
        r = self.db.execute("SELECT dept, COUNT(*), COUNT(sal), SUM(sal), AVG(sal), MIN(name), MAX(sal) "
                            "FROM emp GROUP BY dept")
        self.assertEqual(r, [(1, 2, 2, 30.0, 15.0, "ann", 20.0), (2, 1, 0, None, None, "cy", None),
                             (None, 1, 1, 5.0, 5.0, "di", 5.0)])
        self.assertEqual(self.db.execute("SELECT dept FROM emp GROUP BY dept HAVING COUNT(*) > 1"), [(1,)])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM emp WHERE id > 99"), [(0,)])
        self.assertEqual(self.db.execute("SELECT SUM(id), MAX(id) FROM emp WHERE id > 99"), [(None, None)])
        self.assertEqual(self.db.execute("SELECT dept FROM emp WHERE id > 99 GROUP BY dept"), [])
        self.assertEqual(self.db.execute("SELECT SUM(id) FROM emp"), [(10,)])
        for sql in ["SELECT name, COUNT(*) FROM emp", "SELECT name FROM emp GROUP BY dept",
                    "SELECT SUM(name) FROM emp", "SELECT MAX(name), MAX(id) FROM emp WHERE id < 3 AND MAX(id)"]:
            with self.assertRaises(ExecutionError):
                self.db.execute(sql)

    def test_order_distinct_limit(self):
        r = self.db.execute("SELECT name FROM emp ORDER BY sal")
        self.assertEqual(r, [("cy",), ("di",), ("ann",), ("bob",)])
        r = self.db.execute("SELECT name FROM emp ORDER BY sal DESC")
        self.assertEqual(r, [("bob",), ("ann",), ("di",), ("cy",)])
        r = self.db.execute("SELECT dept AS d, name FROM emp ORDER BY d DESC, 2 DESC")
        self.assertEqual(r, [(2, "cy"), (1, "bob"), (1, "ann"), (None, "di")])
        self.assertEqual(self.db.execute("SELECT DISTINCT dept FROM emp ORDER BY dept"), [(None,), (1,), (2,)])
        self.assertEqual(self.db.execute("SELECT id FROM emp ORDER BY id LIMIT 2 OFFSET 1"), [(2,), (3,)])
        self.assertEqual(self.db.execute("SELECT id FROM emp LIMIT 0"), [])
        self.assertEqual(self.db.execute("SELECT dept FROM emp GROUP BY dept ORDER BY COUNT(*) DESC, dept"),
                         [(1,), (None,), (2,)])
        with self.assertRaises(ExecutionError) as cm:
            self.db.execute("SELECT id FROM emp ORDER BY 2")
        self.assertEqual(str(cm.exception), "ORDER BY position 2 out of range")
        with self.assertRaises(ExecutionError):
            self.db.execute("SELECT id, name FROM emp ORDER BY id + name")
        with self.assertRaises(SQLError):
            self.db.execute("SELECT id FROM emp OFFSET 1")

    def test_no_from(self):
        self.assertEqual(self.db.execute("SELECT 1 WHERE 0"), [])
        self.assertEqual(self.db.execute("SELECT COUNT(*)"), [(1,)])


class TransactionTests(unittest.TestCase):
    def test_rollback_restores_schema(self):
        db = db_with("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (1)")
        db.execute("BEGIN TRANSACTION")
        self.assertTrue(db.in_transaction)
        db.executescript("INSERT INTO t VALUES (2); CREATE TABLE u (a INTEGER); DROP TABLE t")
        db.execute("ROLLBACK")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT a FROM t"), [(1,)])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM u")

    def test_errors_and_failed_statement(self):
        db = db_with("CREATE TABLE t (a INTEGER UNIQUE)")
        for sql in ("COMMIT", "ROLLBACK TRANSACTION"):
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), "no transaction is active")
        db.execute("BEGIN")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("BEGIN")
        self.assertEqual(str(cm.exception), "cannot start a transaction within a transaction")
        db.execute("INSERT INTO t VALUES (1)")
        with self.assertRaises(ExecutionError):
            db.execute("INSERT INTO t VALUES (2), (1)")
        self.assertTrue(db.in_transaction)
        db.execute("COMMIT")
        self.assertEqual(db.execute("SELECT a FROM t"), [(1,)])

    def test_close_rolls_back(self):
        db = db_with("CREATE TABLE t (a INTEGER)")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(0,)])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "db.mini")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("CREATE TABLE T1 (Id INTEGER PRIMARY KEY, r REAL DEFAULT -1.5, s TEXT NOT NULL DEFAULT 'x');"
                         "INSERT INTO t1 (id, r, s) VALUES (1, 1.0, 'x'), (2, NULL, 'y\"é');"
                         "CREATE TABLE e (a INTEGER)")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        head = json.loads(lines[1])
        self.assertEqual(list(head), ["table", "columns", "rows"])
        self.assertEqual((head["table"], head["rows"]), ("T1", 2))
        self.assertEqual(list(head["columns"][0]),
                         ["name", "type", "primary_key", "not_null", "unique", "default"])
        self.assertEqual(head["columns"][1]["default"], -1.5)
        self.assertEqual(lines[2], '[1, 1.0, "x"]')
        self.assertTrue(lines[3].isascii())
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t1"), [(1, 1.0, "x"), (2, None, 'y"é')])
        self.assertIsInstance(db2.execute("SELECT r FROM t1")[0][0], float)
        self.assertEqual(db2.execute("SELECT count(*) FROM e"), [(0,)])
        db2.execute("INSERT INTO t1 (id) VALUES (3)")
        self.assertEqual(db2.execute("SELECT r, s FROM t1 WHERE id = 3"), [(-1.5, "x")])
        db2.execute("SELECT * FROM T1")
        self.assertEqual(db2.columns, ["Id", "r", "s"])
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO t1 (id) VALUES (1)")

    def test_transaction_writes_only_on_commit(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        self.assertEqual(connect(self.path).execute("SELECT COUNT(*) FROM t"), [(0,)])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT COUNT(*) FROM t"), [(1,)])

    def test_empty_and_corrupt(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])
        col = {"name": "a", "type": "INTEGER", "primary_key": False, "not_null": False,
               "unique": False, "default": None}
        good = "MINISQL 1\n" + json.dumps({"table": "t", "columns": [col], "rows": 2}) + "\n[1]\n[2]\n"
        with open(self.path, "w") as f:
            f.write(good)
        self.assertEqual(connect(self.path).execute("SELECT a FROM t"), [(1,), (2,)])
        for bad in ["MINISQL 2\n", "hello", good.replace("[2]\n", ""), good.replace("[2]", "[2"),
                    good + "junk\n", good.replace("[2]", '["x"]'), good.replace("[2]", "[2, 3]")]:
            with open(self.path, "w") as f:
                f.write(bad)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertIn("corrupt database file", str(cm.exception))

    def test_failed_write_undoes_statement(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        with open(self.path) as f:
            before = f.read()
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO t VALUES (1)")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(0,)])
            db.execute("BEGIN")
            db.execute("INSERT INTO t VALUES (2)")
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
            self.assertTrue(db.in_transaction)
        with open(self.path) as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT a FROM t"), [(2,)])

    def test_pathlike(self):
        db = connect(pathlib.Path(self.path))
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertTrue(os.path.exists(self.path))


class ApiTests(unittest.TestCase):
    def test_exports(self):
        self.assertEqual(sorted(minisql.__all__), ["Database", "ExecutionError", "SQLError", "connect"])
        db = connect()
        self.assertEqual(db.columns, [])
        self.assertIs(db.in_transaction, False)

    def test_columns_only_on_select(self):
        db = connect()
        db.execute("SELECT 1 AS a")
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertEqual(db.columns, ["a"])


if __name__ == "__main__":
    unittest.main()


class RegressionTests(unittest.TestCase):
    def test_like_is_linear(self):
        db = connect()
        self.assertEqual(db.execute("SELECT '%s' LIKE '%%a%%a%%a%%a%%a%%b'" % ("a" * 3000)), [(0,)])
        self.assertEqual(db.execute("SELECT 'abcabc' LIKE '%c_b%c'"), [(1,)])

    def test_resolution_before_join_rows(self):
        db = db_with("CREATE TABLE a (x INTEGER, s TEXT); CREATE TABLE b (y INTEGER);"
                     "INSERT INTO a VALUES (1,'p'); INSERT INTO b VALUES (1)")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("SELECT nope FROM a JOIN b ON a.s = b.y")
        self.assertEqual(str(cm.exception), "no such column: nope")

    def test_rollback_does_not_write_and_paren_name(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x")
            db = connect(p)
            db.execute("BEGIN")
            db.execute("ROLLBACK")
            self.assertFalse(os.path.exists(p))
        db = db_with("CREATE TABLE T (Id INTEGER)")
        db.execute("SELECT (id), id FROM t")
        self.assertEqual(db.columns, ["(id)", "Id"])
