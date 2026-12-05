import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def new(script=""):
    db = connect()
    if script:
        db.executescript(script)
    return db


class LexerParserTests(unittest.TestCase):
    def err(self, sql):
        with self.assertRaises(SQLError) as cm:
            new().execute(sql)
        return str(cm.exception)

    def test_positions(self):
        self.assertEqual(self.err("SELECT 1 ?"), "1:10: unexpected character '?'")
        self.assertTrue(self.err("SELECT\n  1x").startswith("2:3:"))
        self.assertTrue(self.err("SELECT 'abc").startswith("1:8:"))
        self.assertTrue(self.err("SELECT 1 /* x").startswith("1:10:"))
        self.assertTrue(self.err("SELECT 1 FROM").startswith("1:14:"))
        self.assertTrue(self.err("-- c\n").startswith("2:1:"))
        self.assertTrue(self.err("SELECT 1 SELECT 2").startswith("1:10:"))
        self.assertTrue(self.err("SELECT 1;;").startswith("1:10:"))

    def test_lexical_before_syntax(self):
        self.assertTrue(self.err("SELECT FROM FROM ?").startswith("1:18:"))

    def test_numbers_and_comments(self):
        db = new()
        self.assertEqual(db.execute("SELECT 1--2\n"), [(1,)])
        self.assertEqual(db.execute("SELECT 1., .5, 1e3, 2.5E-1"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(db.execute("SELECT 'it''s' /* c */"), [("it's",)])
        self.assertEqual(db.columns, ["'it''s'"])

    def test_script_parses_all_first(self):
        db = new("CREATE TABLE t (a INTEGER)")
        with self.assertRaises(SQLError):
            db.executescript("INSERT INTO t VALUES (1); SELECT FROM")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(0,)])
        self.assertEqual(db.executescript(";;"), [])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            new().execute(b"SELECT 1")


class ExpressionTests(unittest.TestCase):
    def q(self, sql):
        return new().execute(sql)

    def test_arithmetic(self):
        self.assertEqual(self.q("SELECT 7/2, -7/2, -7 % 3, 7/0, 1.0/0, 5 % 0.0"),
                         [(3, -3, -1, None, None, None)])
        self.assertEqual(self.q("SELECT 1 + 1.5, 2 * 3"), [(2.5, 6)])

    def test_logic(self):
        self.assertEqual(self.q("SELECT NULL AND 0, NULL OR 1, NOT NULL, 1 = 1.0, NULL = NULL"),
                         [(0, 1, None, 1, None)])
        with self.assertRaises(ExecutionError):
            self.q("SELECT 0 AND 'a' < 1")
        with self.assertRaises(ExecutionError):
            self.q("SELECT 1 < 'a'")

    def test_in_between_like(self):
        self.assertEqual(self.q("SELECT 1 IN (2, NULL), 1 NOT IN (2, 3), 2 IN (1, 2), "
                                "5 BETWEEN 1 AND 5, 'a%b' LIKE 'a\\%b', 'abc' LIKE 'a_c', "
                                "'x\ny' LIKE 'x%'"),
                         [(None, 1, 1, 1, 0, 1, 1)])
        self.assertEqual(self.q("SELECT 1 IS NULL, NULL IS NOT NULL"), [(0, 0)])

    def test_functions(self):
        self.assertEqual(self.q("SELECT upper('aé'), length('é'), abs(-2), typeof(1.0), "
                                "coalesce(NULL, 3), typeof(NULL)"),
                         [("Aé", 1, 2, "real", 3, "null")])
        for bad in ("SELECT nope(1)", "SELECT upper()", "SELECT upper(1)", "SELECT count(1) + sum(*)"):
            with self.assertRaises(ExecutionError):
                self.q(bad)

    def test_concat(self):
        self.assertEqual(self.q("SELECT 'a' || 'b', 'a' || NULL"), [("ab", None)])
        with self.assertRaises(ExecutionError):
            self.q("SELECT 'a' || 1")


class TableTests(unittest.TestCase):
    def test_constraints(self):
        db = new("CREATE TABLE T (Id INTEGER PRIMARY KEY, n TEXT NOT NULL DEFAULT 'x', "
                 "r REAL, u INTEGER UNIQUE)")
        db.execute("INSERT INTO t (id, r) VALUES (1, 2)")
        self.assertEqual(db.execute("SELECT * FROM t"), [(1, "x", 2.0, None)])
        self.assertEqual(db.columns, ["Id", "n", "r", "u"])
        cases = [
            ("INSERT INTO t (id) VALUES (1)", "UNIQUE constraint failed: T.Id"),
            ("INSERT INTO t (id) VALUES (NULL)", "NOT NULL constraint failed: T.Id"),
            ("INSERT INTO t (id) VALUES (2.0)", "type mismatch for column Id: expected INTEGER, got REAL"),
            ("INSERT INTO t (id, n) VALUES (2, NULL)", "NOT NULL constraint failed: T.n"),
            ("INSERT INTO t VALUES (2)", "expected 4 values, got 1"),
            ("INSERT INTO t (zz) VALUES (2)", "no such column: zz"),
            ("INSERT INTO t (id, ID) VALUES (2, 3)", "duplicate column name: ID"),
            ("CREATE TABLE t (a INTEGER)", "table already exists: t"),
            ("CREATE TABLE z (a INTEGER, A TEXT)", "duplicate column name: A"),
            ("CREATE TABLE z (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)",
             "multiple primary keys for table z"),
            ("CREATE TABLE z (a INTEGER DEFAULT 'x')", "type mismatch for column a: expected INTEGER, got TEXT"),
            ("DROP TABLE nope", "no such table: nope"),
            ("SELECT * FROM nope", "no such table: nope"),
        ]
        for sql, msg in cases:
            with self.assertRaises(ExecutionError, msg=sql) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        db.execute("INSERT INTO t (id, u) VALUES (2, NULL), (3, NULL)")
        with self.assertRaises(ExecutionError):  # atomic: 4 is rolled back
            db.execute("INSERT INTO t (id) VALUES (4), (4)")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(3,)])
        db.execute("CREATE TABLE IF NOT EXISTS t (a INTEGER)")
        db.execute("DROP TABLE IF EXISTS nope")

    def test_update_delete(self):
        db = new("CREATE TABLE t (id INTEGER PRIMARY KEY, a INTEGER, b INTEGER);"
                 "INSERT INTO t VALUES (1, 10, 20), (2, 30, 40), (3, 50, 60)")
        db.execute("UPDATE t SET id = id + 1")
        db.execute("UPDATE t SET a = b, b = a WHERE id > 2")
        self.assertEqual(db.execute("SELECT * FROM t"), [(2, 10, 20), (3, 40, 30), (4, 60, 50)])
        with self.assertRaises(ExecutionError):
            db.execute("UPDATE t SET id = 1")
        self.assertEqual(db.execute("SELECT id FROM t"), [(2,), (3,), (4,)])
        db.execute("DELETE FROM t WHERE a = 40")
        self.assertEqual(db.execute("SELECT id FROM t"), [(2,), (4,)])
        with self.assertRaises(ExecutionError):
            db.execute("DELETE FROM t WHERE 'a'")
        db.execute("DELETE FROM t")
        self.assertEqual(db.execute("SELECT * FROM t"), [])


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.db = new("""
            CREATE TABLE e (id INTEGER, dept TEXT, sal REAL);
            CREATE TABLE d (name TEXT, boss TEXT);
            INSERT INTO e VALUES (1, 'a', 10), (2, 'a', 20), (3, 'b', 5), (4, NULL, NULL);
            INSERT INTO d VALUES ('a', 'x'), ('c', 'y');""")

    def test_join(self):
        self.assertEqual(self.db.execute(
            "SELECT e.id, boss FROM e JOIN d ON e.dept = d.name"), [(1, "x"), (2, "x")])
        self.assertEqual(self.db.execute(
            "SELECT id, boss FROM e LEFT OUTER JOIN d ON dept = name ORDER BY id DESC LIMIT 2"),
            [(4, None), (3, None)])
        self.assertEqual(
            self.db.execute("SELECT x.id FROM e x INNER JOIN d ON 1 = 1 LIMIT 1 OFFSET 1"), [(1,)])
        for bad in ("SELECT name FROM e JOIN e ON 1", "SELECT dept FROM e JOIN d ON id = nope",
                    "SELECT e.id FROM e x"):
            with self.assertRaises(ExecutionError):
                self.db.execute(bad)

    def test_ambiguous(self):
        db = new("CREATE TABLE a (x INTEGER); CREATE TABLE b (x INTEGER)")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("SELECT x FROM a JOIN b ON 1")
        self.assertEqual(str(cm.exception), "ambiguous column name: x")

    def test_group(self):
        r = self.db.execute("SELECT dept, COUNT(*), SUM(sal), AVG(sal), MIN(id) FROM e "
                            "GROUP BY dept HAVING COUNT(*) >= 1 ORDER BY dept")
        self.assertEqual(r, [(None, 1, None, None, 4), ("a", 2, 30.0, 15.0, 1), ("b", 1, 5.0, 5.0, 3)])
        self.assertEqual(self.db.execute("SELECT COUNT(*), MAX(id) FROM e WHERE id > 9"), [(0, None)])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM e WHERE id > 9 GROUP BY dept"), [])
        for bad in ("SELECT id, COUNT(*) FROM e", "SELECT COUNT(*) FROM e WHERE COUNT(*) > 1",
                    "SELECT SUM(COUNT(*)) FROM e", "SELECT MIN(dept + 1) FROM e"):
            with self.assertRaises(ExecutionError, msg=bad):
                self.db.execute(bad)

    def test_columns_and_order(self):
        self.db.execute("SELECT  count( * ),id +  1 , Dept AS Z, DEPT FROM e GROUP BY id, dept")
        self.assertEqual(self.db.columns, ["count( * )", "id +  1", "Z", "dept"])
        self.assertEqual(self.db.execute("SELECT id AS k FROM e ORDER BY k DESC LIMIT 2"), [(4,), (3,)])
        self.assertEqual(self.db.execute("SELECT dept FROM e ORDER BY 1 DESC"),
                         [("b",), ("a",), ("a",), (None,)])
        self.assertEqual(self.db.execute("SELECT DISTINCT dept FROM e ORDER BY dept"),
                         [(None,), ("a",), ("b",)])
        with self.assertRaises(ExecutionError) as cm:
            self.db.execute("SELECT id FROM e ORDER BY 2")
        self.assertEqual(str(cm.exception), "ORDER BY position 2 out of range")
        with self.assertRaises(ExecutionError):
            self.db.execute("SELECT id FROM e ORDER BY dept + id")
        self.assertEqual(self.db.execute("SELECT 1"), [(1,)])
        self.assertEqual(self.db.columns, ["1"])

    def test_failed_select_keeps_columns(self):
        self.db.execute("SELECT id FROM e")
        with self.assertRaises(ExecutionError):
            self.db.execute("SELECT nope FROM e")
        self.assertEqual(self.db.columns, ["id"])


class TransactionTests(unittest.TestCase):
    def test_rollback_and_errors(self):
        db = new("CREATE TABLE t (a INTEGER UNIQUE)")
        db.execute("BEGIN")
        self.assertTrue(db.in_transaction)
        db.execute("INSERT INTO t VALUES (1)")
        with self.assertRaises(ExecutionError):
            db.execute("INSERT INTO t VALUES (1)")
        db.execute("DROP TABLE t")
        with self.assertRaises(ExecutionError):
            db.execute("BEGIN TRANSACTION")
        db.execute("ROLLBACK")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT * FROM t"), [])
        with self.assertRaises(ExecutionError):
            db.execute("COMMIT")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (2)")
        db.close()
        self.assertEqual(db.execute("SELECT * FROM t"), [])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.mini")

    def tearDown(self):
        self.dir.cleanup()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("CREATE TABLE T (a INTEGER PRIMARY KEY, b REAL DEFAULT 1, c TEXT);"
                         "INSERT INTO T VALUES (1, 1.0, 'é\n'), (2, NULL, NULL)")
        lines = open(self.path, encoding="utf-8").read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertTrue(lines[1].startswith('{"table": "T", "columns": [{"name": "a"'))
        self.assertEqual(lines[2], '[1, 1.0, "\\u00e9\\n"]')
        self.assertEqual(lines[-1], "")
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t"), [(1, 1.0, "é\n"), (2, None, None)])
        self.assertIsInstance(db2.execute("SELECT b FROM t")[0][0], float)
        db2.execute("INSERT INTO t (a) VALUES (3)")
        self.assertEqual(db2.execute("SELECT b FROM t WHERE a = 3"), [(1.0,)])

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(1,)])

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
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
        self.assertTrue(db.in_transaction)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(1,)])

    def test_corrupt(self):
        for content in ("garbage\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table": "t", "columns": [], "rows": 1}\n',
                        'MINISQL 1\n{"table": "t", "columns": [{"name": "a", "type": "INTEGER", '
                        '"primary_key": false, "not_null": false, "unique": false, "default": null}],'
                        ' "rows": 2}\n[1]\n'):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])


if __name__ == "__main__":
    unittest.main()
