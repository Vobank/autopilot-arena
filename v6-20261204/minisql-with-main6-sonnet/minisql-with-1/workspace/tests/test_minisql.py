import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def q(self, sql):
        return self.db.execute(sql)


class TestSyntax(Base):
    def test_error_positions(self):
        for sql, pos in [("SELECT 1 $", "1:10"), ("SELECT\n  1x", "2:3"), ("SELECT 'abc", "1:8"),
                         ("SELECT 1 /* x", "1:10"), ("SELECT FROM", "1:8"), ("SELECT 1 2", "1:10"),
                         ("", "1:1"), ("SELECT 1 -- c\n", "2:1")]:
            with self.assertRaises(SQLError) as c:
                self.q(sql)
            self.assertTrue(str(c.exception).startswith(pos + ": "), (sql, str(c.exception)))

    def test_lexical_before_syntax(self):
        with self.assertRaises(SQLError) as c:
            self.q("SELECT FROM #")
        self.assertEqual((c.exception.line, c.exception.column), (1, 13))

    def test_numbers_and_comments(self):
        self.assertEqual(self.q("SELECT 1--2"), [(1,)])
        self.assertEqual(self.q("SELECT 1., .5, 1e3, 'it''s'"), [(1.0, 0.5, 1000.0, "it's")])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.q(1)

    def test_script_parse_all_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("CREATE TABLE t(a INTEGER); SELECT FROM")
        with self.assertRaises(ExecutionError):
            self.q("SELECT * FROM t")


class TestExpr(Base):
    def test_values(self):
        for sql, want in [("1 = 1.0", 1), ("NULL = NULL", None), ("7/2", 3), ("-7/2", -3), ("-7 % 3", -1),
                          ("1/0", None), ("1 IN (2, NULL)", None), ("1 NOT IN (2, 3)", 1),
                          ("2 BETWEEN 1 AND 3", 1), ("'abc' LIKE 'a%'", 1), ("'a\nb' LIKE 'a_b'", 1),
                          ("'a' || 'b'", "ab"), ("UPPER('aé')", "Aé"), ("TYPEOF(1.5)", "real"),
                          ("COALESCE(NULL, 2)", 2), ("NULL AND 0", 0), ("NULL OR 1", 1), ("NOT NULL", None),
                          ("1 + 2 * 3", 7), ("1 < 2 = 1", 1)]:
            self.assertEqual(self.q("SELECT " + sql), [(want,)], sql)

    def test_errors(self):
        for sql in ["0 AND 'a' < 1", "1 + 'a'", "1 = 'a'", "'a' || 1", "NOPE(1)", "ABS()", "COUNT(1)",
                    "SUM(1) + COUNT(*) FROM nothing", "x"]:
            with self.assertRaises(ExecutionError, msg=sql):
                self.q("SELECT " + sql)


class TestTables(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT UNIQUE, v REAL DEFAULT 1);
            INSERT INTO t(id, name) VALUES (1,'a'), (2,'b'), (3, NULL), (4, NULL);""")

    def msg(self, sql):
        with self.assertRaises(ExecutionError) as c:
            self.q(sql)
        return str(c.exception)

    def test_constraints(self):
        self.assertEqual(self.q("SELECT v FROM t WHERE id = 1"), [(1.0,)])
        self.assertEqual(self.msg("INSERT INTO t VALUES (1, 'z', 1)"), "UNIQUE constraint failed: t.id")
        self.assertEqual(self.msg("INSERT INTO t VALUES (9, 'a', 1)"), "UNIQUE constraint failed: t.name")
        self.assertEqual(self.msg("INSERT INTO t VALUES (NULL, 'a', 1)"), "NOT NULL constraint failed: t.id")
        self.assertEqual(self.msg("INSERT INTO t VALUES (1.0, 'a', 1)"),
                         "type mismatch for column id: expected INTEGER, got REAL")
        self.assertEqual(self.msg("INSERT INTO t VALUES (9)"), "expected 3 values, got 1")
        self.assertEqual(self.msg("CREATE TABLE T(a INTEGER)"), "table already exists: T")
        self.assertEqual(self.msg("DROP TABLE nope"), "no such table: nope")
        self.assertEqual(self.q("SELECT COUNT(*) FROM t"), [(4,)])

    def test_update_semantics(self):
        self.q("UPDATE t SET id = id + 1")
        self.assertEqual(self.q("SELECT id FROM t"), [(2,), (3,), (4,), (5,)])
        self.assertEqual(self.msg("UPDATE t SET id = 1"), "UNIQUE constraint failed: t.id")
        self.assertEqual(self.q("SELECT id FROM t"), [(2,), (3,), (4,), (5,)])

    def test_select_pipeline(self):
        self.assertEqual(self.q("SELECT name FROM t ORDER BY name DESC LIMIT 2"), [("b",), ("a",)])
        self.assertEqual(self.q("SELECT id AS x FROM t ORDER BY x DESC LIMIT 1 OFFSET 1"), [(3,)])
        self.assertEqual(self.q("SELECT COUNT(name), COUNT(*) FROM t WHERE id > 100"), [(0, 0)])
        self.assertEqual(self.msg("SELECT name, COUNT(*) FROM t"),
                         "column must appear in GROUP BY or be used in an aggregate")
        self.q("SELECT count(*)  +1 FROM t")
        self.assertEqual(self.db.columns, ["count(*)  +1"])
        self.q("SELECT ID, T.* FROM t")
        self.assertEqual(self.db.columns, ["id", "id", "name", "v"])

    def test_joins(self):
        self.db.executescript("CREATE TABLE u(id INTEGER, w TEXT); INSERT INTO u VALUES (1,'p'),(1,'q'),(7,'r')")
        self.assertEqual(self.q("SELECT t.id, w FROM t LEFT JOIN u ON t.id = u.id WHERE t.id < 3"),
                         [(1, "p"), (1, "q"), (2, None)])
        self.assertEqual(self.msg("SELECT id FROM t JOIN u ON 1"), "ambiguous column name: id")
        self.assertEqual(self.msg("SELECT x.id FROM t"), "no such column: x.id")


class TestTransactions(Base):
    def test_rollback(self):
        self.q("CREATE TABLE t(a INTEGER)")
        self.q("BEGIN")
        self.assertTrue(self.db.in_transaction)
        self.q("INSERT INTO t VALUES (1)")
        with self.assertRaises(ExecutionError):
            self.q("INSERT INTO t VALUES (2), ('x')")
        self.q("DROP TABLE t")
        self.q("ROLLBACK")
        self.assertEqual(self.q("SELECT * FROM t"), [])
        with self.assertRaises(ExecutionError):
            self.q("COMMIT")
        self.q("BEGIN")
        with self.assertRaises(ExecutionError):
            self.q("BEGIN")
        self.db.close()
        self.assertFalse(self.db.in_transaction)


class TestPersistence(unittest.TestCase):
    def test_roundtrip_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "db.sql")
            db = connect(p)
            self.assertFalse(os.path.exists(p))
            db.executescript("CREATE TABLE T(A REAL DEFAULT 1, b TEXT NOT NULL); INSERT INTO T(b) VALUES ('é')")
            with open(p, encoding="utf-8") as f:
                lines = f.read().split("\n")
            self.assertEqual(lines[0], "MINISQL 1")
            self.assertEqual(lines[2], '[1.0, "\\u00e9"]')
            db2 = connect(p)
            self.assertEqual(db2.execute("SELECT * FROM t"), [(1.0, "é")])
            self.assertEqual(db2.columns, ["A", "b"])
            before = open(p, "rb").read()
            with mock.patch("os.replace", side_effect=OSError("boom")):
                with self.assertRaises(ExecutionError):
                    db2.execute("INSERT INTO t(b) VALUES ('x')")
            self.assertEqual(open(p, "rb").read(), before)
            self.assertEqual(len(db2.execute("SELECT * FROM t")), 1)
            self.assertEqual(os.listdir(d), ["db.sql"])

    def test_corrupt(self):
        with tempfile.TemporaryDirectory() as d:
            for text in ["nope\n", 'MINISQL 1\n{"table": "t", "columns": [], "rows": 2}\n[]\n', "MINISQL 1\n{"]:
                p = os.path.join(d, "c")
                with open(p, "w") as f:
                    f.write(text)
                with self.assertRaises(ExecutionError):
                    connect(p)
            open(p, "w").close()
            self.assertEqual(connect(p).execute("SELECT 1"), [(1,)])


if __name__ == "__main__":
    unittest.main()
