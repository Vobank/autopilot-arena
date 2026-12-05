import json
import os
import tempfile
import unittest
from unittest import mock

import minisql
from minisql import ExecutionError, SQLError, connect


def slurp(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def rows(self, sql):
        return self.db.execute(sql)

    def err(self, sql, exc=ExecutionError, msg=None):
        with self.assertRaises(exc) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)
        return cm.exception


class LexParse(Base):
    def test_positions(self):
        e = self.err("SELECT\n  @", SQLError)
        self.assertEqual((e.line, e.column), (2, 3))
        self.assertEqual(str(e), f"2:3: {e.message}")
        e = self.err("SELECT 1 -- c", SQLError, None) if False else None
        e = self.err("SELECT 12ab", SQLError)
        self.assertEqual((e.line, e.column), (1, 8))
        e = self.err("SELECT 'abc", SQLError)
        self.assertEqual(e.column, 8)
        e = self.err("SELECT /* x", SQLError)
        self.assertEqual(e.column, 8)

    def test_end_of_input(self):
        e = self.err("SELECT 1 +\n", SQLError)
        self.assertEqual((e.line, e.column), (2, 1))
        e = self.err("  -- hi", SQLError)
        self.assertEqual((e.line, e.column), (1, 8))

    def test_lexical_before_syntax(self):
        e = self.err("SELECT FROM FROM #", SQLError)
        self.assertEqual(e.column, 18)

    def test_extra_tokens(self):
        e = self.err("SELECT 1; SELECT 2", SQLError)
        self.assertEqual(e.column, 11)
        self.assertEqual(self.rows("SELECT 1;;"), [(1,)])
        self.assertEqual(self.rows(";SELECT 1"), [(1,)])

    def test_numbers_and_strings(self):
        self.assertEqual(self.rows("SELECT 1., .5, 1e3, 2.5E-1, 1--2"), [(1.0, 0.5, 1000.0, 0.25, 1)])
        self.assertEqual(self.rows("SELECT 'it''s', 'a\nb'"), [("it's", "a\nb")])
        self.assertEqual(self.rows("SELECT 99999999999999999999 + 1"), [(100000000000000000000,)])

    def test_script_parses_all_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("CREATE TABLE t (a INTEGER); SELECT FROM")
        self.err("SELECT * FROM t", msg="no such table: t")
        self.assertEqual(self.db.executescript(""), [])
        self.assertEqual(self.db.executescript("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (1); SELECT a FROM t"), [(1,)])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.db.execute(5)
        with self.assertRaises(TypeError):
            self.db.executescript(None)
        self.assertFalse(issubclass(ExecutionError, ValueError))


class Expr(Base):
    def test_arith(self):
        self.assertEqual(self.rows("SELECT 7/2, -7/2, -7 % 3, 7 % -3, 7.5 % 2, 1/0, 1 % 0.0, 2 * 3 + 1, 7/2.0"),
                         [(3, -3, -1, 1, 1.5, None, None, 7, 3.5)])
        self.err("SELECT 'a' + 1")
        self.assertEqual(self.rows("SELECT -(-3), +2, - -1"), [(3, 2, 1)])

    def test_logic(self):
        self.assertEqual(self.rows("SELECT NULL AND 0, NULL AND 1, NULL OR 1, NULL OR 0, NOT NULL, 1 = 1, NULL = NULL"),
                         [(0, None, 1, None, None, 1, None)])
        self.err("SELECT 0 AND 'a' < 1")
        self.err("SELECT 'a' AND 1")
        self.err("SELECT 1 = 'a'")
        self.assertEqual(self.rows("SELECT 1 = 1.0, 'a' < 'b', 1 < 2 = 1"), [(1, 1, 1)])

    def test_in_between_like(self):
        self.assertEqual(self.rows("SELECT 1 IN (1, NULL), 2 IN (1, NULL), 2 IN (1, 3), NULL IN (1), 2 NOT IN (1, NULL)"),
                         [(1, None, 0, None, None)])
        self.assertEqual(self.rows("SELECT 2 BETWEEN 1 AND 3, 5 NOT BETWEEN 1 AND 3, NULL BETWEEN 1 AND 2, 0 BETWEEN 1 AND NULL"),
                         [(1, 1, None, 0)])
        self.assertEqual(self.rows("SELECT 'abc' LIKE 'a%', 'abc' LIKE 'A%', 'a\nb' LIKE 'a_b', 'abc' NOT LIKE 'a_', 'a.c' LIKE 'a.c', 'abc' LIKE 'a'||'%'"),
                         [(1, 0, 1, 1, 1, 1)])
        self.err("SELECT 1 LIKE 1")

    def test_concat_and_functions(self):
        self.assertEqual(self.rows("SELECT 'a' || 'b', 'a' || NULL, UPPER('aé'), LOWER('ABé'), LENGTH('é'), ABS(-2), ABS(-2.5), "
                                   "TYPEOF(1), TYPEOF(1.0), TYPEOF('x'), TYPEOF(NULL), COALESCE(NULL, 2, 3), UPPER(NULL)"),
                         [("ab", None, "Aé", "abé", 1, 2, 2.5, "integer", "real", "text", "null", 2, None)])
        self.err("SELECT 'a' || 1")
        self.err("SELECT UPPER(1)")
        self.err("SELECT UPPER()", msg="wrong number of arguments to UPPER")
        self.err("SELECT upper(1, 2)", msg="wrong number of arguments to UPPER")
        self.err("SELECT nope(1)", msg="no such function: nope")
        self.err("SELECT 1 WHERE COUNT(*) > 0", msg="misuse of aggregate function COUNT")
        self.err("SELECT SUM(COUNT(*))", msg="misuse of aggregate function COUNT")


class Tables(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript(
            "CREATE TABLE People (Id INTEGER PRIMARY KEY, Name TEXT NOT NULL, Age INTEGER DEFAULT -1, Score REAL, Tag TEXT UNIQUE)")

    def test_ddl_errors(self):
        self.err("CREATE TABLE PEOPLE (a INTEGER)", msg="table already exists: PEOPLE")
        self.db.execute("CREATE TABLE IF NOT EXISTS people (a INTEGER)")
        self.err("CREATE TABLE x (a INTEGER, A TEXT)", msg="duplicate column name: A")
        self.err("CREATE TABLE x (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)", msg="multiple primary keys for table x")
        self.err("CREATE TABLE x (a INTEGER DEFAULT 'a')")
        self.err("DROP TABLE nothing", msg="no such table: nothing")
        self.db.execute("DROP TABLE IF EXISTS nothing")
        self.db.execute("DROP TABLE people")
        self.err("SELECT * FROM People", msg="no such table: People")

    def test_insert_defaults_and_checks(self):
        self.db.execute("INSERT INTO people (name, id, score) VALUES ('a', 1, 2)")
        self.assertEqual(self.rows("SELECT * FROM people"), [(1, "a", -1, 2.0, None)])
        self.assertEqual(self.db.columns, ["Id", "Name", "Age", "Score", "Tag"])
        self.assertIsInstance(self.rows("SELECT score FROM people")[0][0], float)
        self.err("INSERT INTO people VALUES (2, 'b', 1.0, 1, 'x')", msg="type mismatch for column Age: expected INTEGER, got REAL")
        self.err("INSERT INTO people (id) VALUES (2)", msg="NOT NULL constraint failed: People.Name")
        self.err("INSERT INTO people (id, name) VALUES (1.0, 'z')", msg="type mismatch for column Id: expected INTEGER, got REAL")
        self.err("INSERT INTO people (id, name) VALUES (1, 'z')", msg="UNIQUE constraint failed: People.Id")
        self.err("INSERT INTO people (id, name) VALUES (2, 'z'), (2, 'y')", msg="UNIQUE constraint failed: People.Id")
        self.assertEqual(len(self.rows("SELECT * FROM people")), 1)  # atomic
        self.err("INSERT INTO people (id, name) VALUES (2)", msg="expected 2 values, got 1")
        self.err("INSERT INTO people (zzz) VALUES (2)", msg="no such column: zzz")
        self.err("INSERT INTO people (id, ID) VALUES (2, 3)", msg="duplicate column name: ID")
        self.err("INSERT INTO people (id, name) VALUES (2, x)", msg="no such column: x")
        self.db.execute("INSERT INTO people (id, name, tag) VALUES (2, 'b', NULL), (3, 'c', NULL)")
        self.err("INSERT INTO people (id, name, tag) VALUES (4, 'c', 'T'), (5, 'c', 'T')", msg="UNIQUE constraint failed: People.Tag")

    def test_update_delete(self):
        self.db.execute("CREATE TABLE n (a INTEGER UNIQUE, b INTEGER)")
        self.db.execute("INSERT INTO n VALUES (1, 10), (2, 20), (3, 30)")
        self.db.execute("UPDATE n SET a = a + 1")
        self.assertEqual(self.rows("SELECT a FROM n"), [(2,), (3,), (4,)])
        self.db.execute("UPDATE n SET a = b, b = a WHERE a > 2")
        self.assertEqual(self.rows("SELECT * FROM n"), [(2, 10), (20, 3), (30, 4)])
        self.err("UPDATE n SET a = 5", msg="UNIQUE constraint failed: n.a")
        self.err("UPDATE n SET a = 'x'")
        self.err("UPDATE n SET c = 1", msg="no such column: c")
        self.err("UPDATE n SET a = 1, A = 2", msg="duplicate column name: A")
        self.assertEqual(self.rows("SELECT a FROM n"), [(2,), (20,), (30,)])
        self.db.execute("DELETE FROM n WHERE b > 3")
        self.assertEqual(self.rows("SELECT * FROM n"), [(20, 3)])
        self.err("DELETE FROM n WHERE 'a'")
        self.db.execute("DELETE FROM n")
        self.assertEqual(self.rows("SELECT * FROM n"), [])


class Select(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE a (id INTEGER, g TEXT, v INTEGER);
            CREATE TABLE b (aid INTEGER, w TEXT);
            INSERT INTO a VALUES (1,'x',10),(2,'y',NULL),(3,'x',30),(4,NULL,5);
            INSERT INTO b VALUES (1,'p'),(1,'q'),(3,'r'),(9,'s');
        """)

    def test_joins(self):
        self.assertEqual(self.rows("SELECT a.id, w FROM a JOIN b ON a.id = b.aid"), [(1, "p"), (1, "q"), (3, "r")])
        self.assertEqual(self.rows("SELECT id, w FROM a LEFT OUTER JOIN b ON id = aid ORDER BY id DESC, w"),
                         [(4, None), (3, "r"), (2, None), (1, "p"), (1, "q")])
        self.assertEqual(self.rows("SELECT x.id FROM a AS x INNER JOIN b y ON x.id = y.aid WHERE y.w = 'r'"), [(3,)])
        self.err("SELECT a.id FROM a x", msg="no such column: a.id")
        self.err("SELECT id FROM a JOIN a ON 1")
        self.err("SELECT zz FROM a", msg="no such column: zz")
        self.db.execute("CREATE TABLE c (id INTEGER)")
        self.err("SELECT id FROM a JOIN c ON 1", msg="ambiguous column name: id")
        self.err("SELECT zz FROM c", msg="no such column: zz")
        self.assertEqual(self.rows("SELECT * FROM a JOIN c ON 1"), [])
        self.assertEqual(self.db.columns, ["id", "g", "v", "id"])

    def test_columns_naming(self):
        self.rows("SELECT ID, a.G AS gg, v +  1 FROM a")
        self.assertEqual(self.db.columns, ["id", "gg", "v +  1"])
        self.rows("SELECT count(/* c */ *) FROM a")
        self.assertEqual(self.db.columns, ["count(/* c */ *)"])
        self.rows("SELECT a.* , 1 one FROM a LIMIT 1")
        self.assertEqual(self.db.columns, ["id", "g", "v", "one"])
        self.err("SELECT nope FROM a")
        self.assertEqual(self.db.columns, ["id", "g", "v", "one"])

    def test_aggregates(self):
        self.assertEqual(self.rows("SELECT COUNT(*), COUNT(v), SUM(v), AVG(v), MIN(v), MAX(g) FROM a"),
                         [(4, 3, 45, 15.0, 5, "y")])
        self.assertEqual(self.rows("SELECT COUNT(*), SUM(v), AVG(v), MIN(v) FROM a WHERE id > 100"), [(0, None, None, None)])
        self.assertEqual(self.rows("SELECT g, COUNT(*) FROM a GROUP BY g"), [("x", 2), ("y", 1), (None, 1)])
        self.assertEqual(self.rows("SELECT g FROM a WHERE id > 100 GROUP BY g"), [])
        self.assertEqual(self.rows("SELECT g, SUM(v) s FROM a GROUP BY g HAVING SUM(v) > 6 ORDER BY s DESC"), [("x", 40), (None, 5)] if False else [("x", 40)])
        self.assertEqual(self.rows("SELECT g FROM a GROUP BY g ORDER BY COUNT(*) DESC, g"), [("x",), (None,), ("y",)])
        self.assertEqual(self.rows("SELECT 1 FROM a HAVING COUNT(*) > 1"), [(1,)])
        self.err("SELECT id, COUNT(*) FROM a")
        self.err("SELECT g FROM a GROUP BY g HAVING id > 1")
        self.err("SELECT SUM(g) FROM a")
        self.err("SELECT COUNT(1, 2) FROM a", msg="wrong number of arguments to COUNT")
        self.err("SELECT SUM(*) FROM a", msg="wrong number of arguments to SUM")
        self.assertEqual(self.rows("SELECT SUM(v + 0.5) FROM a"), [(46.5,)])

    def test_order_limit_distinct(self):
        self.assertEqual(self.rows("SELECT v FROM a ORDER BY v"), [(None,), (5,), (10,), (30,)])
        self.assertEqual(self.rows("SELECT v FROM a ORDER BY v DESC"), [(30,), (10,), (5,), (None,)])
        self.assertEqual(self.rows("SELECT g, id FROM a ORDER BY 1 DESC, 2 DESC"), [("y", 2), ("x", 3), ("x", 1), (None, 4)])
        self.assertEqual(self.rows("SELECT id AS g FROM a ORDER BY g DESC LIMIT 2 OFFSET 1"), [(3,), (2,)])
        self.assertEqual(self.rows("SELECT DISTINCT g FROM a ORDER BY g"), [(None,), ("x",), ("y",)])
        self.err("SELECT id FROM a ORDER BY 2", msg="ORDER BY position 2 out of range")
        self.err("SELECT id FROM a ORDER BY 0", msg="ORDER BY position 0 out of range")
        self.err("SELECT id FROM a ORDER BY", SQLError)
        self.err("SELECT id FROM a ORDER BY g || 1")
        self.err("SELECT id FROM a OFFSET 1", SQLError)
        self.assertEqual(self.rows("SELECT 1 UNION") if False else self.rows("SELECT 1, 'a'"), [(1, "a")])
        self.err("SELECT * ")
        self.err("SELECT v FROM a ORDER BY id + v < 0 OR id, g || 'x' > 1")

    def test_stable_sort_desc(self):
        self.db.executescript("CREATE TABLE s (k INTEGER, i INTEGER); INSERT INTO s VALUES (1,1),(1,2),(0,3),(1,4)")
        self.assertEqual(self.rows("SELECT i FROM s ORDER BY k DESC"), [(1,), (2,), (4,), (3,)])


class Transactions(Base):
    def test_basic(self):
        self.db.executescript("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (1)")
        self.db.execute("BEGIN TRANSACTION")
        self.assertTrue(self.db.in_transaction)
        self.err("BEGIN", msg="cannot start a transaction within a transaction")
        self.db.executescript("INSERT INTO t VALUES (2); CREATE TABLE u (b INTEGER); DROP TABLE t")
        self.err("INSERT INTO u VALUES ('x')")
        self.assertTrue(self.db.in_transaction)
        self.db.execute("ROLLBACK")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.rows("SELECT * FROM t"), [(1,)])
        self.err("SELECT * FROM u")
        self.err("COMMIT", msg="no transaction is active")
        self.err("ROLLBACK TRANSACTION", msg="no transaction is active")
        self.db.execute("BEGIN")
        self.db.execute("INSERT INTO t VALUES (5)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.rows("SELECT * FROM t"), [(1,)])


class Persistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "db.txt")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("CREATE TABLE T (Id INTEGER PRIMARY KEY, R REAL DEFAULT 1, S TEXT UNIQUE); "
                         "INSERT INTO T (id, s) VALUES (1, 'é'), (2, NULL); INSERT INTO T (id, r) VALUES (3, 2.0)")
        text = slurp(self.path)
        lines = text.split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        head = json.loads(lines[1])
        self.assertEqual(head["table"], "T")
        self.assertEqual(head["rows"], 3)
        self.assertEqual(head["columns"][0], {"name": "Id", "type": "INTEGER", "primary_key": True,
                                              "not_null": True, "unique": True, "default": None})
        self.assertTrue(text.isascii() and text.endswith("\n") and "\\u00e9" in text)
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t"), [(1, 1.0, "é"), (2, 1.0, None), (3, 2.0, None)])
        self.assertIsInstance(db2.execute("SELECT r FROM t")[0][0], float)
        self.assertEqual(db2.execute("SELECT Id FROM t"), [(1,), (2,), (3,)])
        self.assertEqual(db2.columns, ["Id"])
        db2.execute("DROP TABLE t")
        self.assertEqual(slurp(self.path), "MINISQL 1\n")

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("BEGIN")
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertFalse(os.path.exists(self.path))
        db.execute("COMMIT")
        self.assertTrue(os.path.exists(self.path))

    def test_failed_write(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        before = slurp(self.path)
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO t VALUES (1)")
            db.execute("BEGIN")
            db.execute("INSERT INTO t VALUES (2)")
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
            self.assertTrue(db.in_transaction)
        self.assertEqual(slurp(self.path), before)
        self.assertEqual(os.listdir(self.tmp.name), ["db.txt"])
        db.execute("ROLLBACK")
        self.assertEqual(db.execute("SELECT * FROM t"), [])

    def test_corrupt(self):
        cases = ["", None]
        for content in ["BAD\n", "MINISQL 1\nnot json\n",
                        'MINISQL 1\n{"table": "t", "columns": [{"name": "a", "type": "INTEGER", "primary_key": false, '
                        '"not_null": false, "unique": false, "default": null}], "rows": 2}\n[1]\n']:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])
        os.remove(self.path)
        connect(os.fspath(self.path))


if __name__ == "__main__":
    unittest.main()
