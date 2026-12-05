import json
import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def q(sql, db=None):
    db = db or connect()
    return db.execute(sql)


class LexParseTests(unittest.TestCase):
    def err(self, sql):
        with self.assertRaises(SQLError) as cm:
            connect().execute(sql)
        return cm.exception

    def test_positions(self):
        e = self.err("SELECT 1 +")
        self.assertEqual((e.line, e.column), (1, 11))
        self.assertEqual(str(e).split(" ")[0], "1:11:")
        e = self.err("SELECT 1\n  -- c\n  @")
        self.assertEqual((e.line, e.column), (3, 3))
        e = self.err("SELECT 'a\nb")
        self.assertEqual((e.line, e.column), (1, 8))
        e = self.err("SELECT /* x\n y")
        self.assertEqual((e.line, e.column), (1, 8))
        e = self.err("SELECT 12ab")
        self.assertEqual((e.line, e.column), (1, 8))

    def test_lex_before_syntax(self):
        e = self.err("SELECT FROM FROM #")
        self.assertEqual(e.column, 18)

    def test_trailing_and_empty(self):
        self.assertEqual(self.err("SELECT 1 SELECT 2").column, 10)
        self.assertEqual(self.err("  -- hi").column, 8)
        self.assertEqual(q("SELECT 1;"), [(1,)])

    def test_numbers_strings(self):
        self.assertEqual(q("SELECT 1., .5, 1e3, 2.5E-1, 'it''s', 1--2\n"),
                         [(1.0, 0.5, 1000.0, 0.25, "it's", 1)])

    def test_type_errors(self):
        with self.assertRaises(TypeError):
            connect().execute(5)
        with self.assertRaises(TypeError):
            connect().executescript(b"x")

    def test_exception_hierarchy(self):
        self.assertTrue(issubclass(SQLError, ValueError))
        self.assertFalse(issubclass(ExecutionError, ValueError))


class ExprTests(unittest.TestCase):
    def v(self, expr):
        return q("SELECT " + expr)[0][0]

    def test_arith(self):
        self.assertEqual(self.v("7/2"), 3)
        self.assertEqual(self.v("-7/2"), -3)
        self.assertEqual(self.v("-7 % 3"), -1)
        self.assertEqual(self.v("7.5 % 2"), 1.5)
        self.assertIsNone(self.v("1/0"))
        self.assertIsNone(self.v("1 % 0.0"))
        self.assertEqual(self.v("1 + 2 * 3"), 7)
        self.assertIsInstance(self.v("1 + 1.0"), float)

    def test_three_valued(self):
        self.assertIsNone(self.v("NULL = NULL"))
        self.assertEqual(self.v("NULL AND 0"), 0)
        self.assertIsNone(self.v("NULL AND 1"))
        self.assertEqual(self.v("NULL OR 1"), 1)
        self.assertIsNone(self.v("NOT NULL"))
        self.assertEqual(self.v("NULL IS NULL"), 1)
        self.assertEqual(self.v("1 IN (2, NULL, 1)"), 1)
        self.assertIsNone(self.v("1 IN (2, NULL)"))
        self.assertEqual(self.v("1 NOT IN (2, 3)"), 1)
        self.assertEqual(self.v("5 BETWEEN 1 AND 9"), 1)
        self.assertEqual(self.v("5 NOT BETWEEN 1 AND 4"), 1)
        self.assertEqual(self.v("1 = 1.0"), 1)

    def test_text(self):
        self.assertEqual(self.v("'a' || 'b'"), "ab")
        self.assertEqual(self.v("'abc' LIKE 'a%'"), 1)
        self.assertEqual(self.v("'a\nc' LIKE 'a_c'"), 1)
        self.assertEqual(self.v("'abc' LIKE 'ABC'"), 0)
        self.assertEqual(self.v("UPPER('aé')"), "Aé")
        self.assertEqual(self.v("TYPEOF(1.5)"), "real")
        self.assertEqual(self.v("COALESCE(NULL, 2, 3)"), 2)
        self.assertEqual(self.v("LENGTH('héllo')"), 5)

    def test_errors(self):
        for bad in ["1 + 'a'", "'a' < 1", "0 AND 'a' < 1", "'a' || 1", "1 LIKE 1",
                    "UPPER(1)", "NOSUCH(1)", "UPPER()", "COUNT()", "SUM(*)", "x"]:
            with self.assertRaises(ExecutionError, msg=bad):
                self.v(bad)
        with self.assertRaisesRegex(ExecutionError, "^wrong number of arguments to UPPER$"):
            self.v("upper(1, 2)")
        with self.assertRaisesRegex(ExecutionError, "^no such function: nope$"):
            self.v("nope(1)")


class TableTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.db.executescript("""
            CREATE TABLE Users (id INTEGER PRIMARY KEY, Name TEXT NOT NULL, age INTEGER DEFAULT 7,
                                score REAL, email TEXT UNIQUE);
            INSERT INTO users (id, name, age, score) VALUES (1,'ann',30,1.5),(2,'bob',NULL,2),(3,'cy',25,NULL);
        """)

    def msg(self, sql):
        with self.assertRaises(ExecutionError) as cm:
            self.db.execute(sql)
        return str(cm.exception)

    def test_ddl_errors(self):
        self.assertEqual(self.msg("CREATE TABLE USERS (a INTEGER)"), "table already exists: USERS")
        self.db.execute("CREATE TABLE IF NOT EXISTS users (a INTEGER)")
        self.assertEqual(self.msg("CREATE TABLE z (a INTEGER, A TEXT)"), "duplicate column name: A")
        self.assertIn("multiple primary keys for table z",
                      self.msg("CREATE TABLE z (a INTEGER PRIMARY KEY, b TEXT PRIMARY KEY)"))
        self.assertEqual(self.msg("DROP TABLE nope"), "no such table: nope")
        self.db.execute("DROP TABLE IF EXISTS nope")
        self.assertIn("type mismatch", self.msg("CREATE TABLE z (a INTEGER DEFAULT 'x')"))

    def test_constraints(self):
        self.assertEqual(self.msg("INSERT INTO users (id,name) VALUES (1,'x')"),
                         "UNIQUE constraint failed: Users.id")
        self.assertEqual(self.msg("INSERT INTO users (id) VALUES (9)"),
                         "NOT NULL constraint failed: Users.Name")
        self.assertEqual(self.msg("INSERT INTO users (id,name,age) VALUES (9,'x',3.0)"),
                         "type mismatch for column age: expected INTEGER, got REAL")
        self.assertEqual(self.msg("INSERT INTO users (id,name) VALUES (9,5)"),
                         "type mismatch for column Name: expected TEXT, got INTEGER")
        self.assertEqual(self.msg("INSERT INTO users VALUES (9)"), "expected 5 values, got 1")
        self.assertEqual(self.msg("INSERT INTO users (zz) VALUES (9)"), "no such column: zz")
        self.assertEqual(self.msg("INSERT INTO users (id,ID) VALUES (9,9)"), "duplicate column name: ID")
        self.db.execute("INSERT INTO users (id,name,email) VALUES (10,'x',NULL),(11,'y',NULL)")
        self.assertEqual(self.db.execute("SELECT age FROM users WHERE id=10"), [(7,)])
        # atomic multi-row insert
        n = len(self.db.execute("SELECT * FROM users"))
        self.msg("INSERT INTO users (id,name) VALUES (20,'a'),(20,'b')")
        self.assertEqual(len(self.db.execute("SELECT * FROM users")), n)

    def test_real_storage(self):
        self.db.execute("INSERT INTO users (id,name,score) VALUES (4,'d',3)")
        r = self.db.execute("SELECT score FROM users WHERE id=4")[0][0]
        self.assertIsInstance(r, float)

    def test_update(self):
        self.db.execute("UPDATE users SET id = id + 1")
        self.assertEqual(self.db.execute("SELECT id FROM users"), [(2,), (3,), (4,)])
        self.db.execute("CREATE TABLE sw (a INTEGER, b INTEGER)")
        self.db.execute("INSERT INTO sw VALUES (1, 2)")
        self.db.execute("UPDATE sw SET a = b, b = a")
        self.assertEqual(self.db.execute("SELECT * FROM sw"), [(2, 1)])
        self.assertEqual(self.msg("UPDATE users SET id = 1"), "UNIQUE constraint failed: Users.id")
        self.assertEqual(self.db.execute("SELECT id FROM users"), [(2,), (3,), (4,)])

    def test_delete(self):
        self.db.execute("DELETE FROM users WHERE age IS NULL")
        self.assertEqual(self.db.execute("SELECT id FROM users"), [(1,), (3,)])
        self.msg("DELETE FROM users WHERE name")
        self.db.execute("DELETE FROM users")
        self.assertEqual(self.db.execute("SELECT * FROM users"), [])

    def test_columns_attr(self):
        self.assertEqual(self.db.columns, [])
        self.db.execute("SELECT ID, age +  1, count(*) /* c */ AS n FROM users GROUP BY id, age")
        self.assertEqual(self.db.columns, ["id", "age +  1", "n"])
        self.db.execute("SELECT * FROM users")
        self.assertEqual(self.db.columns, ["id", "Name", "age", "score", "email"])
        self.msg("SELECT nope FROM users")
        self.assertEqual(self.db.columns[0], "id")
        self.db.execute("DELETE FROM users WHERE 0")
        self.assertEqual(self.db.columns[0], "id")


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.db.executescript("""
            CREATE TABLE d (id INTEGER, name TEXT);
            CREATE TABLE e (id INTEGER, dept INTEGER, sal REAL, n TEXT);
            INSERT INTO d VALUES (1,'eng'),(2,'ops'),(3,'hr');
            INSERT INTO e VALUES (1,1,10.0,'a'),(2,1,20,'b'),(3,2,5,'c'),(4,NULL,7,'d');
        """)

    def sel(self, sql):
        return self.db.execute(sql)

    def test_joins(self):
        self.assertEqual(self.sel("SELECT d.name, e.n FROM d JOIN e ON e.dept = d.id"),
                         [("eng", "a"), ("eng", "b"), ("ops", "c")])
        self.assertEqual(self.sel("SELECT x.name, e.n FROM d x LEFT OUTER JOIN e ON e.dept = x.id"
                                  " WHERE x.id > 1"),
                         [("ops", "c"), ("hr", None)])
        with self.assertRaises(ExecutionError):
            self.sel("SELECT d.id FROM d x")
        with self.assertRaisesRegex(ExecutionError, "^ambiguous column name: id$"):
            self.sel("SELECT id FROM d JOIN e ON 1")
        with self.assertRaises(ExecutionError):
            self.sel("SELECT 1 FROM d JOIN d ON 1")

    def test_aggregates(self):
        self.assertEqual(self.sel("SELECT COUNT(*), COUNT(dept), SUM(sal), AVG(sal), MIN(n), MAX(id) FROM e"),
                         [(4, 3, 42.0, 10.5, "a", 4)])
        self.assertEqual(self.sel("SELECT COUNT(*), SUM(id), MAX(id) FROM e WHERE 0"), [(0, None, None)])
        self.assertEqual(self.sel("SELECT dept, COUNT(*) FROM e GROUP BY dept"),
                         [(1, 2), (2, 1), (None, 1)])
        self.assertEqual(self.sel("SELECT dept FROM e WHERE 0 GROUP BY dept"), [])
        self.assertEqual(self.sel("SELECT dept FROM e GROUP BY dept HAVING COUNT(*) > 1"), [(1,)])
        self.assertEqual(self.sel("SELECT SUM(id) FROM e"), [(10,)])
        for bad in ["SELECT id, COUNT(*) FROM e", "SELECT * FROM e WHERE COUNT(*) > 1",
                    "SELECT SUM(COUNT(*)) FROM e", "SELECT SUM(n) FROM e", "SELECT MIN(n + 0) FROM e"]:
            with self.assertRaises((ExecutionError, SQLError), msg=bad):
                self.sel(bad)

    def test_order_limit_distinct(self):
        self.assertEqual(self.sel("SELECT dept FROM e ORDER BY dept"), [(None,), (1,), (1,), (2,)])
        self.assertEqual(self.sel("SELECT dept FROM e ORDER BY dept DESC"), [(2,), (1,), (1,), (None,)])
        self.assertEqual(self.sel("SELECT DISTINCT dept FROM e"), [(1,), (2,), (None,)])
        self.assertEqual(self.sel("SELECT n AS k FROM e ORDER BY k DESC LIMIT 2 OFFSET 1"), [("c",), ("b",)])
        self.assertEqual(self.sel("SELECT n FROM e ORDER BY dept DESC, 1"), [("c",), ("a",), ("b",), ("d",)])
        self.assertEqual(self.sel("SELECT COUNT(*) FROM e GROUP BY dept ORDER BY COUNT(*) DESC, dept"),
                         [(2,), (1,), (1,)])
        with self.assertRaisesRegex(ExecutionError, "ORDER BY position 3 out of range"):
            self.sel("SELECT id, n FROM e ORDER BY 3")
        with self.assertRaises(ExecutionError):
            self.sel("SELECT id FROM e ORDER BY id + n")
        with self.assertRaises(SQLError):
            self.sel("SELECT id FROM e OFFSET 1")

    def test_no_from(self):
        self.assertEqual(self.sel("SELECT 1 AS a, 'x'"), [(1, "x")])
        self.assertEqual(self.db.columns, ["a", "'x'"])


class TxAndPersistTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.mini")

    def tearDown(self):
        self.dir.cleanup()

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()

    def test_transactions(self):
        db = connect()
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("BEGIN")
        self.assertTrue(db.in_transaction)
        db.execute("INSERT INTO t VALUES (1)")
        db.execute("DROP TABLE t")
        with self.assertRaisesRegex(ExecutionError, "^cannot start a transaction within a transaction$"):
            db.execute("BEGIN TRANSACTION")
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM t")
        self.assertTrue(db.in_transaction)
        db.execute("ROLLBACK")
        self.assertEqual(db.execute("SELECT * FROM t"), [])
        with self.assertRaisesRegex(ExecutionError, "^no transaction is active$"):
            db.execute("COMMIT")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT * FROM t"), [])

    def test_script(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.executescript("CREATE TABLE t (a INTEGER); SELECT FROM")
        with self.assertRaises(ExecutionError):
            db.executescript("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES ('x'); CREATE TABLE u (a INTEGER)")
        self.assertEqual(db.executescript(";; SELECT COUNT(*) FROM t;"), [(0,)])
        self.assertEqual(db.executescript(""), [])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM u")

    def test_roundtrip(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""
            CREATE TABLE Mixed (Id INTEGER PRIMARY KEY, r REAL DEFAULT 1, t TEXT NOT NULL DEFAULT 'é"x', u INTEGER UNIQUE);
            INSERT INTO Mixed (id, r, u) VALUES (1, 2, NULL), (2, 1.0, 5);
            CREATE TABLE Empty (a TEXT);
        """)
        lines = self.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(json.loads(lines[1])["rows"], 2)
        self.assertEqual(lines[-1], "")
        self.assertTrue(lines[2].isascii())
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM mixed"), [(1, 2.0, 'é"x', None), (2, 1.0, 'é"x', 5)])
        self.assertIsInstance(db2.execute("SELECT r FROM mixed")[0][0], float)
        self.assertEqual(db2.execute("SELECT * FROM mixed")[0][1], 2.0)
        with self.assertRaisesRegex(ExecutionError, "^UNIQUE constraint failed: Mixed.Id$"):
            db2.execute("INSERT INTO mixed (id) VALUES (1)")
        self.assertEqual(db2.execute("SELECT id FROM mixed WHERE t = 'é\"x'"), [(1,), (2,)])

    def test_transaction_persistence(self):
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
        before = self.read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO t VALUES (1)")
            db.execute("BEGIN")
            db.execute("INSERT INTO t VALUES (2)")
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
            self.assertTrue(db.in_transaction)
        self.assertEqual(self.read(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(2,)])

    def test_corrupt(self):
        cases = ["bad\n", "MINISQL 1\nnot json\n",
                 'MINISQL 1\n{"table": "t", "columns": [], "rows": 2}\n[]\n']
        for text in cases:
            with open(self.path, "w") as f:
                f.write(text)
            with self.assertRaisesRegex(ExecutionError, "^corrupt database file"):
                connect(self.path)
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])


if __name__ == "__main__":
    unittest.main()


class RobustnessTests(unittest.TestCase):
    def test_like_no_blowup(self):
        self.assertEqual(q("SELECT '" + "a" * 40 + "' LIKE '" + "%a" * 12 + "%b'"), [(0,)])
        self.assertEqual(q("SELECT 'abcbd' LIKE '%b_'"), [(1,)])
        self.assertEqual(q("SELECT '' LIKE '%%'"), [(1,)])

    def test_huge_int_is_sqlerror(self):
        with self.assertRaises(SQLError):
            q("SELECT " + "9" * 5000)

    def test_unserializable_write_is_undone(self):
        with tempfile.TemporaryDirectory() as d:
            db = connect(os.path.join(d, "x.db"))
            db.execute("CREATE TABLE t (r REAL)")
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO t VALUES (1e999)")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(0,)])

    def test_deep_json_is_corrupt(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.db")
            with open(p, "w") as f:
                f.write("MINISQL 1\n" + "[" * 100000 + "\n")
            with self.assertRaises(ExecutionError):
                connect(p)

    def test_unique_index_stays_consistent(self):
        db = connect()
        db.executescript("CREATE TABLE t (id INTEGER PRIMARY KEY); INSERT INTO t VALUES (1),(2)")
        db.execute("INSERT INTO t VALUES (3)")
        for sql in ("INSERT INTO t VALUES (3)", "INSERT INTO t VALUES (4),(4)"):
            with self.assertRaises(ExecutionError):
                db.execute(sql)
        db.execute("DELETE FROM t WHERE id = 3")
        db.execute("INSERT INTO t VALUES (3)")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (9)")
        db.execute("ROLLBACK")
        db.execute("INSERT INTO t VALUES (9)")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(4,)])

    def test_parenthesised_column_name(self):
        db = connect()
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("SELECT (a), t.a FROM t")
        self.assertEqual(db.columns, ["(a)", "a"])


class LoaderValidationTests(unittest.TestCase):
    def test_constraint_violations_are_corrupt(self):
        head = {"table": "t", "columns": [{"name": "a", "type": "INTEGER", "primary_key": True,
                                           "not_null": True, "unique": True, "default": None}], "rows": 2}
        for rows in ([[1], [1]], [[None], [2]], [[True], [2]]):
            text = "\n".join(["MINISQL 1", json.dumps(head)] + [json.dumps(r) for r in rows]) + "\n"
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "x.db")
                with open(p, "w") as f:
                    f.write(text)
                with self.assertRaises(ExecutionError):
                    connect(p)

    def test_deep_nesting_is_sqlerror(self):
        with self.assertRaises(SQLError):
            q("SELECT " + "(" * 5000)
