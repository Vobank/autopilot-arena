import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def q(sql):
    return connect().execute(sql)


class LexerParserTests(unittest.TestCase):
    def pos(self, sql):
        with self.assertRaises(SQLError) as c:
            connect().execute(sql)
        return f"{c.exception.line}:{c.exception.column}"

    def test_positions(self):
        self.assertEqual(self.pos("SELECT 1 #"), "1:10")
        self.assertEqual(self.pos("SELECT\n  'abc"), "2:3")
        self.assertEqual(self.pos("SELECT 12ab"), "1:8")
        self.assertEqual(self.pos("SELECT 1 /* x"), "1:10")
        self.assertEqual(self.pos("SELECT 1 FROM"), "1:14")
        self.assertEqual(self.pos(""), "1:1")
        self.assertEqual(self.pos("SELECT 1 FROM -- c\n"), "2:1")
        self.assertEqual(self.pos("SELECT 1; SELECT 2"), "1:11")

    def test_message_format(self):
        with self.assertRaises(SQLError) as c:
            q("SELECT @")
        self.assertTrue(str(c.exception).startswith("1:8: "))

    def test_lex_error_before_syntax(self):
        self.assertEqual(self.pos("SELECT FROM FROM @"), "1:18")

    def test_numbers_and_comments(self):
        self.assertEqual(q("SELECT 1--2"), [(1,)])
        self.assertEqual(q("SELECT 1., .5, 1e3, 2.5E-1"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(q("SELECT /* a */ 'it''s' -- x"), [("it's",)])
        self.assertEqual(q("SELECT 12345678901234567890123"), [(12345678901234567890123,)])

    def test_script_parses_everything_first(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.executescript("CREATE TABLE t(a INTEGER); SELECT FROM")
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM t")
        self.assertEqual(db.executescript(";;"), [])
        with self.assertRaises(TypeError):
            db.execute(1)
        self.assertFalse(issubclass(ExecutionError, ValueError))


class ExpressionTests(unittest.TestCase):
    def test_arith(self):
        self.assertEqual(q("SELECT 7/2, -7/2, -7%3, 7.5%2, 1/0, 1%0.0, 1+1.5"),
                         [(3, -3, -1, 1.5, None, None, 2.5)])

    def test_three_valued(self):
        self.assertEqual(
            q("SELECT NULL=NULL, 1=1.0, NULL AND 0, NULL OR 1, NOT NULL, NULL IS NULL"),
            [(None, 1, 0, 1, None, 1)])
        with self.assertRaises(ExecutionError):
            q("SELECT 0 AND 'a' < 1")

    def test_in_between_like(self):
        self.assertEqual(
            q("SELECT 1 IN (2, NULL), 1 NOT IN (2, 3), 5 BETWEEN 1 AND 10, "
              "'abc' LIKE 'a_c%', 'ABC' LIKE 'a%', NULL LIKE 'a'"),
            [(None, 1, 1, 1, 0, None)])
        with self.assertRaises(ExecutionError):
            q("SELECT 1 = 'a'")

    def test_functions(self):
        self.assertEqual(
            q("SELECT UPPER('aé'), LOWER('AÉ'), LENGTH('héé'), ABS(-2), "
              "TYPEOF(1.5), COALESCE(NULL, 3), TYPEOF(NULL)"),
            [("Aé", "aÉ", 3, 2, "real", 3, "null")])
        for bad in ("SELECT NOPE(1)", "SELECT UPPER()", "SELECT COUNT(1, 2)",
                    "SELECT SUM(COUNT(*))"):
            with self.assertRaises(ExecutionError):
                q(bad)

    def test_concat(self):
        self.assertEqual(q("SELECT 'a' || 'b' || NULL, 'a' || 'b'"), [(None, "ab")])
        with self.assertRaises(ExecutionError):
            q("SELECT 'a' || 1")


SETUP = """CREATE TABLE T(Id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 1,
 tag TEXT UNIQUE);
INSERT INTO t VALUES (1,'a',1.5,'x'),(2,'b',NULL,NULL),(3,'a',3,NULL);"""


class DataTests(unittest.TestCase):
    def err(self, sql, msg=None):
        db = connect()
        db.executescript(SETUP)
        with self.assertRaises(ExecutionError) as c:
            db.execute(sql)
        if msg:
            self.assertEqual(str(c.exception), msg)
        return db

    def test_constraints(self):
        self.err("INSERT INTO t VALUES (1,'z',1,NULL)", "UNIQUE constraint failed: T.Id")
        self.err("INSERT INTO t(id) VALUES (9)", "NOT NULL constraint failed: T.name")
        self.err("INSERT INTO t VALUES (9,'z',1.0,'x')", "UNIQUE constraint failed: T.tag")
        self.err("INSERT INTO t VALUES (9.0,'z',1,NULL)",
                 "type mismatch for column Id: expected INTEGER, got REAL")
        self.err("INSERT INTO t VALUES (9)", "expected 4 values, got 1")
        self.err("INSERT INTO t(nope) VALUES (9)", "no such column: nope")
        self.err("INSERT INTO t(id,ID) VALUES (9,9)", "duplicate column name: ID")
        self.err("CREATE TABLE t(a INTEGER)", "table already exists: t")
        self.err("DROP TABLE nope", "no such table: nope")
        self.err("CREATE TABLE z(a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)",
                 "multiple primary keys for table z")
        self.err("CREATE TABLE z(a INTEGER, A TEXT)", "duplicate column name: A")
        self.err("CREATE TABLE z(a INTEGER DEFAULT 'x')")

    def test_atomic_insert(self):
        db = self.err("INSERT INTO t VALUES (7,'q',1,NULL),(1,'q',1,NULL)")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(3,)])

    def test_default_and_real_storage(self):
        db = connect()
        db.executescript(SETUP)
        db.execute("INSERT INTO t(id, name) VALUES (4, 'd')")
        self.assertEqual(db.execute("SELECT score, TYPEOF(score) FROM t WHERE id=4"),
                         [(1.0, "real")])

    def test_update_swap_and_shift(self):
        db = connect()
        db.executescript("CREATE TABLE u(id INTEGER UNIQUE, a INTEGER, b INTEGER);"
                         "INSERT INTO u VALUES (1,1,2),(2,3,4),(3,5,6);"
                         "UPDATE u SET a = b, b = a; UPDATE u SET id = id + 1;")
        self.assertEqual(db.execute("SELECT * FROM u"), [(2, 2, 1), (3, 4, 3), (4, 6, 5)])
        with self.assertRaises(ExecutionError):
            db.execute("UPDATE u SET id = 5")
        self.assertEqual(db.execute("SELECT id FROM u"), [(2,), (3,), (4,)])

    def test_delete(self):
        db = connect()
        db.executescript(SETUP)
        db.execute("DELETE FROM t WHERE name = 'a'")
        self.assertEqual(db.execute("SELECT id FROM t"), [(2,)])
        with self.assertRaises(ExecutionError):
            db.execute("DELETE FROM t WHERE name")


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.db.executescript(SETUP + """
CREATE TABLE o(oid INTEGER, tid INTEGER, amt INTEGER);
INSERT INTO o VALUES (1,1,10),(2,1,20),(3,3,5),(4,9,7);""")

    def test_joins(self):
        r = self.db.execute("SELECT t.id, o.amt FROM t LEFT JOIN o ON o.tid = t.id "
                            "ORDER BY t.id, o.amt DESC")
        self.assertEqual(r, [(1, 20), (1, 10), (2, None), (3, 5)])
        r = self.db.execute("SELECT x.name, COUNT(y.oid) FROM t x JOIN o y ON y.tid = x.id "
                            "GROUP BY x.name")
        self.assertEqual(r, [("a", 3)])
        with self.assertRaises(ExecutionError):
            self.db.execute("SELECT t.id FROM t x")  # table name hidden by alias
        with self.assertRaises(ExecutionError):
            self.db.execute("SELECT id FROM t JOIN t ON 1")

    def test_names_and_columns(self):
        self.db.execute("SELECT ID, name  ||  'x', count(*)   AS c FROM t GROUP BY id, name")
        self.assertEqual(self.db.columns, ["Id", "name  ||  'x'", "c"])
        self.db.execute("SELECT * FROM o")
        self.assertEqual(self.db.columns, ["oid", "tid", "amt"])
        with self.assertRaises(ExecutionError) as c:
            self.db.execute("SELECT nope FROM t")
        self.assertEqual(str(c.exception), "no such column: nope")
        with self.assertRaises(ExecutionError) as c:
            self.db.execute("SELECT tid FROM o JOIN o p ON 1")
        self.assertEqual(str(c.exception), "ambiguous column name: tid")
        self.assertEqual(self.db.columns, ["oid", "tid", "amt"])  # unchanged by failure

    def test_aggregates(self):
        self.assertEqual(
            self.db.execute("SELECT COUNT(*), COUNT(tid), SUM(amt), AVG(amt), MIN(tid), "
                            "MAX(tid) FROM o"),
            [(4, 4, 42, 10.5, 1, 9)])
        self.assertEqual(
            self.db.execute("SELECT COUNT(*), SUM(amt), MAX(amt) FROM o WHERE amt > 100"),
            [(0, None, None)])
        self.assertEqual(self.db.execute("SELECT amt FROM o WHERE amt > 100 GROUP BY amt"), [])
        self.assertEqual(
            self.db.execute("SELECT tid, SUM(amt) s FROM o GROUP BY tid HAVING SUM(amt) > 6 "
                            "ORDER BY s DESC"),
            [(1, 30), (9, 7)])
        for bad in ("SELECT tid, COUNT(*) FROM o", "SELECT 1 FROM o WHERE COUNT(*) > 1",
                    "SELECT tid + 1 FROM o GROUP BY tid + 1"):
            with self.assertRaises(ExecutionError):
                self.db.execute(bad)

    def test_order_distinct_limit(self):
        d = self.db
        self.assertEqual(d.execute("SELECT DISTINCT name FROM t ORDER BY name DESC"),
                         [("b",), ("a",)])
        self.assertEqual(d.execute("SELECT tag FROM t ORDER BY tag"),
                         [(None,), (None,), ("x",)])
        self.assertEqual(d.execute("SELECT tag FROM t ORDER BY 1 DESC"),
                         [("x",), (None,), (None,)])
        self.assertEqual(d.execute("SELECT id FROM t ORDER BY id DESC LIMIT 1 OFFSET 1"), [(2,)])
        self.assertEqual(d.execute("SELECT name n FROM t ORDER BY n, id DESC"),
                         [("a",), ("a",), ("b",)])
        self.assertEqual(d.execute("SELECT 1 + 1"), [(2,)])
        with self.assertRaises(ExecutionError):
            d.execute("SELECT id FROM t ORDER BY 5")
        with self.assertRaises(SQLError):
            d.execute("SELECT id FROM t OFFSET 1")
        with self.assertRaises(ExecutionError):
            d.execute("SELECT 1 FROM t ORDER BY CASE_")


class TransactionTests(unittest.TestCase):
    def test_rollback_schema(self):
        db = connect()
        db.execute("CREATE TABLE a(x INTEGER)")
        db.execute("BEGIN TRANSACTION")
        self.assertTrue(db.in_transaction)
        db.executescript("INSERT INTO a VALUES (1); DROP TABLE a; CREATE TABLE b(y TEXT)")
        with self.assertRaises(ExecutionError):
            db.execute("BEGIN")
        with self.assertRaises(ExecutionError):
            db.execute("INSERT INTO b VALUES (1)")
        self.assertTrue(db.in_transaction)
        db.execute("ROLLBACK")
        self.assertEqual(db.execute("SELECT * FROM a"), [])
        with self.assertRaises(ExecutionError):
            db.execute("COMMIT")
        db.execute("BEGIN")
        db.execute("INSERT INTO a VALUES (5)")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT * FROM a"), [])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.mini")

    def tearDown(self):
        self.dir.cleanup()

    def test_roundtrip(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("CREATE TABLE T(a INTEGER PRIMARY KEY, r REAL DEFAULT 2, s TEXT);"
                         "INSERT INTO T VALUES (1, 1.0, 'é\n'), (2, NULL, NULL)")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        self.assertTrue(lines[1].startswith('{"table": "T"'))
        db2 = connect(self.path)
        rows = db2.execute("SELECT * FROM t")
        self.assertEqual(rows, [(1, 1.0, "é\n"), (2, None, None)])
        self.assertIsInstance(rows[0][1], float)
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO t(a) VALUES (1)")
        db2.execute("INSERT INTO t(a) VALUES (3)")
        self.assertEqual(db2.execute("SELECT r FROM t WHERE a = 3"), [(2.0,)])

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("BEGIN")
        db.execute("CREATE TABLE a(x INTEGER)")
        self.assertFalse(os.path.exists(self.path))
        db.execute("COMMIT")
        self.assertTrue(os.path.exists(self.path))

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("CREATE TABLE a(x INTEGER)")
        with open(self.path) as f:
            before = f.read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO a VALUES (1)")
            db.execute("BEGIN")
            db.execute("INSERT INTO a VALUES (2)")
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
            self.assertTrue(db.in_transaction)
        db.execute("ROLLBACK")
        self.assertEqual(db.execute("SELECT * FROM a"), [])
        with open(self.path) as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])

    def test_corrupt(self):
        for content in ("garbage\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table": "a", "columns": [], "rows": 1}\n'):
            with open(self.path, "w") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as c:
                connect(self.path)
            self.assertTrue(str(c.exception).startswith("corrupt database file"))
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])


if __name__ == "__main__":
    unittest.main()
