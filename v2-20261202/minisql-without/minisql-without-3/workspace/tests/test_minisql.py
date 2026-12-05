import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from minisql import ExecutionError, SQLError, connect  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def q(self, sql):
        return self.db.execute(sql)

    def err(self, sql, msg=None):
        with self.assertRaises(ExecutionError) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)


class LexParse(Base):
    def test_positions(self):
        with self.assertRaises(SQLError) as cm:
            self.q("SELECT 1\n  @")
        self.assertEqual((cm.exception.line, cm.exception.column), (2, 3))
        self.assertEqual(str(cm.exception)[:4], "2:3:")

    def test_end_of_input(self):
        with self.assertRaises(SQLError) as cm:
            self.q("SELECT 1 +  -- c\n")
        self.assertEqual((cm.exception.line, cm.exception.column), (2, 1))

    def test_lex_before_syntax(self):
        with self.assertRaises(SQLError) as cm:
            self.q("SELECT FROM 'abc")
        self.assertEqual(cm.exception.column, 13)

    def test_numbers(self):
        self.assertEqual(self.q("SELECT 1., .5, 1e3, 2.5E-1, 1--2"), [(1.0, 0.5, 1000.0, 0.25, 1)])
        with self.assertRaises(SQLError):
            self.q("SELECT 1a")

    def test_strings(self):
        self.assertEqual(self.q("SELECT 'it''s', 'a\nb'"), [("it's", "a\nb")])

    def test_extra_tokens(self):
        with self.assertRaises(SQLError) as cm:
            self.q("SELECT 1; SELECT 2")
        self.assertEqual(cm.exception.column, 11)
        with self.assertRaises(SQLError):
            self.q("  ;")
        self.assertEqual(self.q("SELECT 1;;"), [(1,)])

    def test_script_parses_all_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("CREATE TABLE t (a INTEGER); SELEC")
        self.err("SELECT * FROM t", "no such table: t")
        self.assertEqual(self.db.executescript(""), [])
        self.assertEqual(self.db.executescript("CREATE TABLE t(a INTEGER); SELECT 1;"), [(1,)])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.db.execute(1)


class Expressions(Base):
    def one(self, e):
        return self.q("SELECT " + e)[0][0]

    def test_arith(self):
        self.assertEqual(self.one("7/2"), 3)
        self.assertEqual(self.one("-7/2"), -3)
        self.assertEqual(self.one("-7 % 3"), -1)
        self.assertEqual(self.one("7.5 % 2"), 1.5)
        self.assertIsNone(self.one("1/0"))
        self.assertIsNone(self.one("1 % 0.0"))
        self.assertEqual(self.one("2 + 3 * 4"), 14)
        self.assertEqual(self.one("10000000000000000000000 * 10"), 10 ** 23)

    def test_logic(self):
        self.assertEqual(self.one("NULL AND 0"), 0)
        self.assertIsNone(self.one("NULL AND 1"))
        self.assertEqual(self.one("NULL OR 1"), 1)
        self.assertIsNone(self.one("NOT NULL"))
        self.assertIsNone(self.one("NULL = NULL"))
        self.assertEqual(self.one("NULL IS NULL"), 1)
        self.assertEqual(self.one("1 = 1.0"), 1)
        self.err("SELECT 0 AND 'a' < 1")
        self.err("SELECT 1 = 'a'")
        self.err("SELECT 'a' AND 1")

    def test_in_between_like(self):
        self.assertIsNone(self.one("1 IN (2, NULL)"))
        self.assertEqual(self.one("1 NOT IN (2, 3)"), 1)
        self.assertEqual(self.one("2 BETWEEN 1 AND 3"), 1)
        self.assertEqual(self.one("2 NOT BETWEEN 1 AND 3"), 0)
        self.assertEqual(self.one("'abc' LIKE 'a%'"), 1)
        self.assertEqual(self.one("'abc' LIKE 'a_'"), 0)
        self.assertEqual(self.one("'a\nb' LIKE 'a%b'"), 1)
        self.assertEqual(self.one("'ABC' LIKE 'abc'"), 0)
        self.assertEqual(self.one("'a' || 'b' LIKE 'a' || 'b'"), 1)
        self.assertEqual(self.one("1 = 1 = 1"), 1)

    def test_functions(self):
        self.assertEqual(self.one("UPPER('aé')"), "Aé")
        self.assertEqual(self.one("lower('AB')"), "ab")
        self.assertEqual(self.one("LENGTH('é')"), 1)
        self.assertEqual(self.one("TYPEOF(1.5)"), "real")
        self.assertEqual(self.one("COALESCE(NULL, 2, 3)"), 2)
        self.assertEqual(self.one("ABS(-2)"), 2)
        self.err("SELECT UPPER()", "wrong number of arguments to UPPER")
        self.err("SELECT nope(1)", "no such function: nope")
        self.err("SELECT 1 WHERE COUNT(*) > 0", "misuse of aggregate function COUNT")


class Tables(Base):
    def setUp(self):
        super().setUp()
        self.q("CREATE TABLE Users (Id INTEGER PRIMARY KEY, Name TEXT NOT NULL, "
               "score REAL DEFAULT 1, tag TEXT UNIQUE)")

    def test_create_errors(self):
        self.err("CREATE TABLE USERS (a INTEGER)", "table already exists: USERS")
        self.q("CREATE TABLE IF NOT EXISTS users (a INTEGER)")
        self.err("CREATE TABLE x (a INTEGER, A TEXT)", "duplicate column name: A")
        self.err("CREATE TABLE x (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)",
                 "multiple primary keys for table x")
        self.err("CREATE TABLE x (a INTEGER DEFAULT 'a')")
        self.err("DROP TABLE zz", "no such table: zz")
        self.q("DROP TABLE IF EXISTS zz")

    def test_insert_and_types(self):
        self.q("INSERT INTO users (id, name) VALUES (1, 'a'), (2, 'b')")
        self.assertEqual(self.q("SELECT * FROM users"), [(1, "a", 1.0, None), (2, "b", 1.0, None)])
        self.assertEqual(self.db.columns, ["Id", "Name", "score", "tag"])
        self.assertIsInstance(self.q("SELECT score FROM users")[0][0], float)
        self.err("INSERT INTO users VALUES (3.0, 'x', 1, NULL)",
                 "type mismatch for column Id: expected INTEGER, got REAL")
        self.err("INSERT INTO users (id) VALUES (3)", "NOT NULL constraint failed: Users.Name")
        self.err("INSERT INTO users (id, name) VALUES (1, 'z')",
                 "UNIQUE constraint failed: Users.Id")
        self.err("INSERT INTO users (id, name) VALUES (5, 'a'), (6, 'b'), (5, 'c')")
        self.assertEqual(len(self.q("SELECT * FROM users")), 2)  # atomic
        self.err("INSERT INTO users VALUES (1, 2)", "expected 4 values, got 2")
        self.err("INSERT INTO users (nope) VALUES (1)", "no such column: nope")
        self.err("INSERT INTO users (id, ID) VALUES (1, 2)", "duplicate column name: ID")
        self.q("INSERT INTO users (id, name, tag) VALUES (7,'q',NULL), (8,'q',NULL)")

    def test_update(self):
        self.q("INSERT INTO users (id, name) VALUES (1, 'a'), (2, 'b'), (3, 'c')")
        self.q("UPDATE users SET id = id + 1")
        self.assertEqual([r[0] for r in self.q("SELECT * FROM users")], [2, 3, 4])
        self.err("UPDATE users SET id = 1")
        self.q("CREATE TABLE s (a INTEGER, b INTEGER)")
        self.q("INSERT INTO s VALUES (1, 2)")
        self.q("UPDATE s SET a = b, b = a")
        self.assertEqual(self.q("SELECT a, b FROM s"), [(2, 1)])
        self.err("UPDATE users SET name = NULL")
        self.q("DELETE FROM users WHERE id > 2")
        self.assertEqual(self.q("SELECT COUNT(*) FROM users"), [(1,)])
        self.err("DELETE FROM users WHERE name")


class Selects(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE a (id INTEGER, g TEXT, v INTEGER);
            CREATE TABLE b (aid INTEGER, w TEXT);
            INSERT INTO a VALUES (1,'x',10),(2,'y',20),(3,'x',NULL),(4,NULL,5);
            INSERT INTO b VALUES (1,'p'),(1,'q'),(3,'r');
        """)

    def test_joins(self):
        self.assertEqual(self.q("SELECT a.id, w FROM a JOIN b ON a.id = b.aid"),
                         [(1, "p"), (1, "q"), (3, "r")])
        self.assertEqual(self.q("SELECT x.id, w FROM a x LEFT JOIN b ON x.id = aid"),
                         [(1, "p"), (1, "q"), (2, None), (3, "r"), (4, None)])
        self.err("SELECT a.id FROM a x", "no such column: a.id")
        self.err("SELECT * FROM a JOIN a ON 1")
        self.db.executescript("CREATE TABLE c (id INTEGER)")
        self.err("SELECT id FROM a JOIN c ON 1", "ambiguous column name: id")

    def test_group(self):
        self.assertEqual(self.q("SELECT g, COUNT(*), SUM(v), AVG(v), MIN(v), MAX(v) FROM a "
                                "GROUP BY g"),
                         [("x", 2, 10, 10.0, 10, 10), ("y", 1, 20, 20.0, 20, 20),
                          (None, 1, 5, 5.0, 5, 5)])
        self.assertEqual(self.q("SELECT COUNT(*), SUM(v) FROM a WHERE id > 99"), [(0, None)])
        self.assertEqual(self.q("SELECT g FROM a GROUP BY g HAVING COUNT(*) > 1"), [("x",)])
        self.assertEqual(self.q("SELECT g, COUNT(v) c FROM a GROUP BY g ORDER BY c DESC, g"),
                         
                         [(None, 1), ("x", 1), ("y", 1)])
        self.err("SELECT id, COUNT(*) FROM a")
        self.err("SELECT SUM(COUNT(*)) FROM a")
        self.assertEqual(self.q("SELECT g FROM a WHERE 0 GROUP BY g"), [])

    def test_order_limit_distinct(self):
        self.assertEqual(self.q("SELECT v FROM a ORDER BY v"), [(None,), (5,), (10,), (20,)])
        self.assertEqual(self.q("SELECT v FROM a ORDER BY 1 DESC"), [(20,), (10,), (5,), (None,)])
        self.assertEqual(self.q("SELECT id AS k FROM a ORDER BY k DESC LIMIT 2 OFFSET 1"),
                         [(3,), (2,)])
        self.assertEqual(self.q("SELECT DISTINCT g FROM a ORDER BY g"),
                         [(None,), ("x",), ("y",)])
        self.err("SELECT id FROM a ORDER BY 2", "ORDER BY position 2 out of range")
        with self.assertRaises(SQLError):
            self.q("SELECT id FROM a OFFSET 1")

    def test_column_names(self):
        self.q("SELECT ID, id +  /* c */ 1, UPPER(g) AS u, 5 five FROM a")
        self.assertEqual(self.db.columns, ["id", "id +  /* c */ 1", "u", "five"])
        self.q("SELECT count(*) FROM a")
        self.assertEqual(self.db.columns, ["count(*)"])
        self.err("SELECT nope FROM a")
        self.assertEqual(self.db.columns, ["count(*)"])  # unchanged by failure
        self.assertEqual(self.q("SELECT COUNT(*) FROM a WHERE 0"), [(0,)])

    def test_from_less(self):
        self.assertEqual(self.q("SELECT 1 + 1 AS two"), [(2,)])
        self.err("SELECT *")


class Transactions(Base):
    def test_rollback(self):
        self.q("CREATE TABLE t (a INTEGER)")
        self.q("BEGIN")
        self.assertTrue(self.db.in_transaction)
        self.q("INSERT INTO t VALUES (1)")
        self.q("CREATE TABLE u (a INTEGER)")
        self.err("INSERT INTO t VALUES ('x')")
        self.assertEqual(self.q("SELECT * FROM t"), [(1,)])
        self.q("DROP TABLE t")
        self.q("ROLLBACK")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("SELECT * FROM t"), [])
        self.err("SELECT * FROM u")
        self.err("COMMIT", "no transaction is active")
        self.q("BEGIN TRANSACTION")
        self.err("BEGIN", "cannot start a transaction within a transaction")
        self.q("COMMIT TRANSACTION")

    def test_close_rolls_back(self):
        self.q("BEGIN")
        self.q("CREATE TABLE t (a INTEGER)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.err("SELECT * FROM t")


class Persistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.txt")

    def tearDown(self):
        self.dir.cleanup()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("CREATE TABLE T (a INTEGER PRIMARY KEY, b REAL DEFAULT 2, c TEXT);"
                         "INSERT INTO t VALUES (1, 1, 'é'), (2, NULL, NULL)")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertIn('"rows": 2', lines[1])
        self.assertEqual(lines[-1], "")
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t"), [(1, 1.0, "é"), (2, None, None)])
        self.assertIsInstance(db2.execute("SELECT b FROM t")[0][0], float)
        self.assertEqual(db2.execute("SELECT b FROM t WHERE a = 2"), [(None,)])
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO t VALUES (1, 1, 'x')")
        db2.execute("INSERT INTO t (a) VALUES (3)")
        self.assertEqual(connect(self.path).execute("SELECT b FROM t WHERE a = 3"), [(2.0,)])

    def test_transaction_writes_on_commit(self):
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

    def test_corrupt(self):
        for content in ("garbage\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table":"t","columns":[],"rows":2}\n[]\n'):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])


if __name__ == "__main__":
    unittest.main()
