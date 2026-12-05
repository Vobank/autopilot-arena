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

    def fails(self, sql, message=None, exc=ExecutionError):
        with self.assertRaises(exc) as cm:
            self.db.execute(sql)
        if message is not None:
            self.assertEqual(str(cm.exception), message)
        return cm.exception


class TestLexAndParse(Base):
    def test_positions(self):
        e = self.fails("SELECT 1,\n  @", exc=SQLError)
        self.assertEqual((e.line, e.column), (2, 3))
        self.assertEqual(str(e).split(" ")[0], "2:3:")

    def test_lexical_before_syntax(self):
        e = self.fails("SELECT FROM 'abc", exc=SQLError)
        self.assertEqual((e.line, e.column), (1, 13))

    def test_end_of_input_position(self):
        e = self.fails("SELECT 1 +  -- c\n", exc=SQLError)
        self.assertEqual((e.line, e.column), (2, 1))
        e = self.fails("", exc=SQLError)
        self.assertEqual((e.line, e.column), (1, 1))

    def test_numbers(self):
        self.assertEqual(self.q("SELECT 1., .5, 1e3, 2.5E-1, 1--2"), [(1.0, 0.5, 1000.0, 0.25, 1)])
        e = self.fails("SELECT 12abc", exc=SQLError)
        self.assertEqual(e.column, 8)
        self.assertEqual(self.q("SELECT 123456789012345678901234567890 + 1"),
                         [(123456789012345678901234567891,)])

    def test_strings_and_comments(self):
        self.assertEqual(self.q("SELECT 'it''s' /* a */ -- b"), [("it's",)])
        self.fails("SELECT /* x", exc=SQLError)

    def test_extra_tokens(self):
        self.assertEqual(self.q(";; SELECT 1;;"), [(1,)])
        e = self.fails("SELECT 1; SELECT 2", exc=SQLError)
        self.assertEqual(e.column, 11)

    def test_script_parses_everything_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("CREATE TABLE t(a INTEGER); SELECT FROM")
        self.fails("SELECT * FROM t", "no such table: t")
        self.assertEqual(self.db.executescript(""), [])

    def test_non_str(self):
        with self.assertRaises(TypeError):
            self.db.execute(b"SELECT 1")
        with self.assertRaises(TypeError):
            self.db.executescript(None)

    def test_error_classes(self):
        self.assertFalse(issubclass(ExecutionError, ValueError))
        self.assertTrue(issubclass(SQLError, ValueError))


class TestExpressions(Base):
    def test_arith(self):
        self.assertEqual(self.q("SELECT 7/2, -7/2, -7 % 3, 7.0/2, 1/0, 1 % 0.0, 5.5 % 2"),
                         [(3, -3, -1, 3.5, None, None, 1.5)])

    def test_three_valued(self):
        self.assertEqual(self.q("SELECT NULL = NULL, NULL AND 0, NULL OR 1, NOT NULL, 1 = 1.0, NULL IS NULL"),
                         [(None, 0, 1, None, 1, 1)])
        self.fails("SELECT 0 AND 'a' < 1")
        self.fails("SELECT 'a' AND 1")

    def test_in_between_like(self):
        self.assertEqual(self.q("SELECT 1 IN (2, NULL), 1 NOT IN (2, 3), 3 IN (1, 3, NULL), 5 BETWEEN 1 AND 10,"
                                " 'abc' LIKE 'a%', 'abc' LIKE 'A%', 'a\nb' LIKE 'a_b', 'x' NOT LIKE 'y'"),
                         [(None, 1, 1, 1, 1, 0, 1, 1)])
        self.fails("SELECT 1 = 'a'")
        self.fails("SELECT 1 LIKE 2")

    def test_precedence(self):
        self.assertEqual(self.q("SELECT 1 + 2 * 3, 'a' || 'b' = 'ab', NOT 1 = 2, 1 = 1 = 1"),
                         [(7, 1, 1, 1)])

    def test_functions(self):
        self.assertEqual(self.q("SELECT UPPER('aé'), lower('ABC'), LENGTH('héé'), ABS(-3), TYPEOF(1.0), "
                                "TYPEOF(NULL), COALESCE(NULL, 2, 3)"),
                         [("Aé", "abc", 3, 3, "real", "null", 2)])
        self.fails("SELECT UPPER(1, 2)", "wrong number of arguments to UPPER")
        self.fails("SELECT nope(1)", "no such function: nope")
        self.fails("SELECT ABS('x')")


class TestTables(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE Users (Id INTEGER PRIMARY KEY, Name TEXT NOT NULL, Score REAL DEFAULT 1, Tag TEXT UNIQUE);
            INSERT INTO users (id, name, tag) VALUES (1, 'a', 'x'), (2, 'b', NULL), (3, 'c', NULL);
        """)

    def test_defaults_and_types(self):
        r = self.q("SELECT Score, TYPEOF(Score) FROM users")
        self.assertEqual(r[0], (1.0, "real"))
        self.fails("INSERT INTO users (id, name) VALUES (9, 5)",
                   "type mismatch for column Name: expected TEXT, got INTEGER")
        self.fails("INSERT INTO users (id, name, score) VALUES (9, 'q', 'z')")
        self.fails("INSERT INTO users (id) VALUES (9)", "NOT NULL constraint failed: Users.Name")
        self.fails("INSERT INTO users VALUES (1)", "expected 4 values, got 1")

    def test_unique_and_atomic(self):
        self.fails("INSERT INTO users (id, name) VALUES (7, 'z'), (1, 'y')",
                   "UNIQUE constraint failed: Users.Id")
        self.assertEqual(self.q("SELECT COUNT(*) FROM users"), [(3,)])
        self.fails("INSERT INTO users (id, name, tag) VALUES (8, 'q', 'x')",
                   "UNIQUE constraint failed: Users.Tag")

    def test_update(self):
        self.q("UPDATE users SET id = id + 1")
        self.assertEqual(self.q("SELECT id FROM users"), [(2,), (3,), (4,)])
        self.fails("UPDATE users SET id = 5 WHERE id > 2", "UNIQUE constraint failed: Users.Id")
        self.assertEqual(self.q("SELECT id FROM users"), [(2,), (3,), (4,)])
        self.q("CREATE TABLE s (a INTEGER, b INTEGER)")
        self.q("INSERT INTO s VALUES (1, 2)")
        self.q("UPDATE s SET a = b, b = a")
        self.assertEqual(self.q("SELECT a, b FROM s"), [(2, 1)])

    def test_delete_drop_create(self):
        self.q("DELETE FROM users WHERE id >= 2")
        self.assertEqual(self.q("SELECT id FROM users"), [(1,)])
        self.fails("CREATE TABLE USERS (a INTEGER)", "table already exists: USERS")
        self.q("CREATE TABLE IF NOT EXISTS users (a INTEGER)")
        self.fails("CREATE TABLE z (a INTEGER, A TEXT)", "duplicate column name: A")
        self.fails("CREATE TABLE z (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)",
                   "multiple primary keys for table z")
        self.fails("CREATE TABLE z (a INTEGER DEFAULT 'x')")
        self.q("DROP TABLE users")
        self.fails("DROP TABLE users", "no such table: users")
        self.q("DROP TABLE IF EXISTS users")


class TestSelect(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE t (id INTEGER, g TEXT, v INTEGER);
            INSERT INTO t VALUES (1, 'a', 10), (2, 'b', NULL), (3, 'a', 5), (4, NULL, 7);
            CREATE TABLE u (id INTEGER, w TEXT);
            INSERT INTO u VALUES (1, 'one'), (3, 'three'), (3, 'drei');
        """)

    def test_columns(self):
        self.q("SELECT ID, v +  1, count( * ) AS n, 7 x FROM t GROUP BY id, v")
        self.assertEqual(self.db.columns, ["id", "v +  1", "n", "x"])
        self.q("SELECT * FROM t")
        self.assertEqual(self.db.columns, ["id", "g", "v"])
        self.fails("SELECT nope FROM t")
        self.assertEqual(self.db.columns, ["id", "g", "v"])

    def test_join(self):
        self.assertEqual(self.q("SELECT t.id, w FROM t LEFT JOIN u ON t.id = u.id ORDER BY t.id, w"),
                         [(1, "one"), (2, None), (3, "drei"), (3, "three"), (4, None)])
        self.fails("SELECT id FROM t JOIN u ON t.id = u.id", "ambiguous column name: id")
        self.fails("SELECT x.id FROM t x JOIN u ON x.id = u.id WHERE t.id = 1", "no such column: t.id")
        self.fails("SELECT 1 FROM t JOIN t ON 1")

    def test_aggregates(self):
        self.assertEqual(self.q("SELECT COUNT(*), COUNT(v), SUM(v), AVG(v), MIN(g), MAX(v) FROM t"),
                         [(4, 3, 22, 22 / 3, "a", 10)])
        self.assertEqual(self.q("SELECT COUNT(*), SUM(v) FROM t WHERE id > 99"), [(0, None)])
        self.assertEqual(self.q("SELECT g, COUNT(*) FROM t GROUP BY g HAVING COUNT(*) >= 1 ORDER BY g DESC"),
                         [("b", 1), ("a", 2), (None, 1)])
        self.assertEqual(self.q("SELECT g FROM t WHERE id > 99 GROUP BY g"), [])
        self.fails("SELECT id, COUNT(*) FROM t")
        self.fails("SELECT id FROM t WHERE COUNT(*) > 1", "misuse of aggregate function COUNT")
        self.fails("SELECT SUM(COUNT(*)) FROM t")

    def test_order_limit_distinct(self):
        self.assertEqual(self.q("SELECT v FROM t ORDER BY v"), [(None,), (5,), (7,), (10,)])
        self.assertEqual(self.q("SELECT v AS x FROM t ORDER BY x DESC LIMIT 2 OFFSET 1"), [(7,), (5,)])
        self.assertEqual(self.q("SELECT DISTINCT g FROM t"), [("a",), ("b",), (None,)])
        self.assertEqual(self.q("SELECT id FROM t ORDER BY 1 DESC LIMIT 1"), [(4,)])
        self.fails("SELECT id FROM t ORDER BY 2", "ORDER BY position 2 out of range")
        self.assertEqual(self.q("SELECT 1 LIMIT 0"), [])
        self.fails("SELECT 1 OFFSET 1", exc=SQLError)

    def test_no_from(self):
        self.assertEqual(self.q("SELECT 1, 'a'"), [(1, "a")])
        self.assertEqual(self.q("SELECT COUNT(*)"), [(1,)])


class TestTransactions(Base):
    def test_rollback(self):
        self.q("CREATE TABLE t (a INTEGER UNIQUE)")
        self.q("BEGIN")
        self.assertTrue(self.db.in_transaction)
        self.q("INSERT INTO t VALUES (1)")
        self.fails("INSERT INTO t VALUES (1)")
        self.assertTrue(self.db.in_transaction)
        self.q("DROP TABLE t")
        self.fails("BEGIN TRANSACTION", "cannot start a transaction within a transaction")
        self.q("ROLLBACK")
        self.assertEqual(self.q("SELECT COUNT(*) FROM t"), [(0,)])
        self.fails("COMMIT", "no transaction is active")

    def test_close_rolls_back(self):
        self.q("CREATE TABLE t (a INTEGER)")
        self.q("BEGIN")
        self.q("INSERT INTO t VALUES (1)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("SELECT COUNT(*) FROM t"), [(0,)])


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "db.txt")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""CREATE TABLE T (A REAL PRIMARY KEY, b TEXT DEFAULT 'é');
                            INSERT INTO t (a) VALUES (1), (2.5)""")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        self.assertIn('"rows": 2', lines[1])
        self.assertEqual(lines[2], '[1.0, "\\u00e9"]')
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t"), [(1.0, "é"), (2.5, "é")])
        self.assertEqual(db2.columns, ["A", "b"])
        self.assertIsInstance(db2.execute("SELECT a FROM t")[0][0], float)
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO t (a) VALUES (1)")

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
        self.assertEqual(os.listdir(self.dir.name), ["db.txt"])
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
        self.assertTrue(db.in_transaction)
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(1,)])

    def test_corrupt(self):
        for content in ["garbage\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table": "t", "columns": [], "rows": 1}\n']:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])


if __name__ == "__main__":
    unittest.main()
