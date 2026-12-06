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

    def err(self, sql, msg=None, cls=ExecutionError):
        with self.assertRaises(cls) as c:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(c.exception), msg)
        return c.exception


class TestLexSyntax(Base):
    def test_positions(self):
        e = self.err("SELECT 1 +", cls=SQLError)
        self.assertEqual((e.line, e.column, str(e)[:5]), (1, 11, "1:11:"))
        e = self.err("SELECT 1\n  @", cls=SQLError)
        self.assertEqual((e.line, e.column), (2, 3))
        e = self.err("SELECT 12abc", cls=SQLError)
        self.assertEqual((e.line, e.column), (1, 8))
        e = self.err("SELECT 'a\nb", cls=SQLError)
        self.assertEqual((e.line, e.column), (1, 8))
        e = self.err("SELECT 1 /* x", cls=SQLError)
        self.assertEqual(e.column, 10)

    def test_lexical_before_syntax(self):
        e = self.err("SELECT FROM @", cls=SQLError)
        self.assertEqual(e.column, 13)

    def test_numbers_and_comments(self):
        self.assertEqual(self.q("SELECT 1--2\n"), [(1,)])
        self.assertEqual(self.q("SELECT 1., .5, 1e3, 2.5E-1"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(self.q("SELECT 'it''s' /* c */;"), [("it's",)])
        self.assertEqual(self.q("select 1 != 2"), [(1,)])

    def test_execute_extra_tokens(self):
        e = self.err("SELECT 1; SELECT 2", cls=SQLError)
        self.assertEqual(e.column, 11)
        self.err("  ;  ", cls=SQLError)
        self.assertEqual(self.q(";;SELECT 1;;"), [(1,)])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.db.execute(b"SELECT 1")
        with self.assertRaises(TypeError):
            self.db.executescript(None)

    def test_script_parses_all_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("CREATE TABLE t (a INTEGER); SELEC 1")
        self.err("SELECT * FROM t", "no such table: t")
        self.assertEqual(self.db.executescript(""), [])
        self.assertEqual(self.db.executescript("CREATE TABLE t (a INTEGER); SELECT 1"), [(1,)])

    def test_reserved_word_not_identifier(self):
        self.err("CREATE TABLE select (a INTEGER)", cls=SQLError)
        self.err("SELECT text FROM x", cls=SQLError)


class TestDDLStorage(Base):
    def test_ddl_errors(self):
        self.q("CREATE TABLE Foo (Id INTEGER PRIMARY KEY, N TEXT)")
        self.err("CREATE TABLE FOO (a INTEGER)", "table already exists: FOO")
        self.q("CREATE TABLE IF NOT EXISTS foo (a INTEGER)")
        self.err("CREATE TABLE x (a INTEGER, A TEXT)", "duplicate column name: A")
        self.err("CREATE TABLE x (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)",
                 "multiple primary keys for table x")
        self.err("CREATE TABLE x (a INTEGER DEFAULT 'z')")
        self.err("DROP TABLE nope", "no such table: nope")
        self.q("DROP TABLE IF EXISTS nope")
        self.q("DROP TABLE FOO")
        self.err("SELECT * FROM foo")

    def test_types_and_constraints(self):
        self.q("CREATE TABLE t (i INTEGER NOT NULL, r REAL, s TEXT UNIQUE, d INTEGER DEFAULT -5)")
        self.err("INSERT INTO t (i) VALUES (3.0)",
                 "type mismatch for column i: expected INTEGER, got REAL")
        self.err("INSERT INTO t (s) VALUES ('a')", "NOT NULL constraint failed: t.i")
        self.q("INSERT INTO t (i, r, s) VALUES (1, 2, 'a'), (2, 2.5, NULL), (3, NULL, NULL)")
        rows = self.q("SELECT r, d, typeof(r) FROM t")
        self.assertEqual(rows[0], (2.0, -5, "real"))
        self.assertIsInstance(rows[0][0], float)
        self.err("INSERT INTO t (i, s) VALUES (4, 'a')", "UNIQUE constraint failed: t.s")
        self.q("INSERT INTO t (i, s) VALUES (4, 'A')")
        self.err("INSERT INTO t (i, r) VALUES (5, 'x')",
                 "type mismatch for column r: expected REAL, got TEXT")
        self.err("INSERT INTO t VALUES (1)", "expected 4 values, got 1")
        self.err("INSERT INTO t (zz) VALUES (1)", "no such column: zz")
        self.err("INSERT INTO t (i, I) VALUES (1, 2)", "duplicate column name: I")
        self.assertEqual(len(self.q("SELECT * FROM t")), 4)  # atomic

    def test_unique_int_float(self):
        self.q("CREATE TABLE t (x REAL UNIQUE)")
        self.q("INSERT INTO t VALUES (1)")
        self.err("INSERT INTO t VALUES (1.0)", "UNIQUE constraint failed: t.x")
        self.err("INSERT INTO t VALUES (2), (2)")
        self.assertEqual(self.q("SELECT x FROM t"), [(1.0,)])

    def test_update_delete(self):
        self.q("CREATE TABLE t (id INTEGER PRIMARY KEY, a INTEGER, b INTEGER)")
        self.q("INSERT INTO t VALUES (1, 1, 2), (2, 3, 4), (3, 5, 6)")
        self.q("UPDATE t SET id = id + 1")
        self.assertEqual(self.q("SELECT id FROM t"), [(2,), (3,), (4,)])
        self.q("UPDATE t SET a = b, b = a WHERE id > 2")
        self.assertEqual(self.q("SELECT a, b FROM t"), [(1, 2), (4, 3), (6, 5)])
        self.err("UPDATE t SET id = 2 WHERE id = 3", "UNIQUE constraint failed: t.id")
        self.err("UPDATE t SET a = 'x'")
        self.err("UPDATE t SET id = NULL", "NOT NULL constraint failed: t.id")
        self.err("UPDATE t SET nope = 1", "no such column: nope")
        self.err("UPDATE t SET a = 1, A = 2", "duplicate column name: A")
        self.q("DELETE FROM t WHERE a = 4")
        self.assertEqual(self.q("SELECT id FROM t"), [(2,), (4,)])
        self.q("DELETE FROM t")
        self.assertEqual(self.q("SELECT id FROM t"), [])
        self.q("INSERT INTO t VALUES (9, 1, 1)")
        self.err("DELETE FROM t WHERE 'a'")


class TestRegressions(Base):
    def test_deep_nesting(self):
        self.err("SELECT " + "(" * 5000 + "1" + ")" * 5000)

    def test_paren_column_name(self):
        self.q("CREATE TABLE t (a INTEGER)")
        self.q("SELECT (a), a FROM t")
        self.assertEqual(self.db.columns, ["(a)", "a"])

    def test_like_linear(self):
        self.assertEqual(self.q("SELECT '%s' LIKE '%%a%%a%%a%%a%%a%%a%%a%%a%%b'" % ("a" * 60))[0], (0,))
        self.assertEqual(self.q("SELECT 'abcbc' LIKE 'a%bc', 'ab' LIKE 'a_%', 'a' LIKE '_a'"),
                         [(1, 1, 0)])

    def test_corrupt_semantics(self):
        hdr = 'MINISQL 1\n{"table":"t","columns":[%s],"rows":%d}\n'
        col = ('{"name":"%s","type":"%s","primary_key":false,"not_null":%s,"unique":%s,'
               '"default":%s}')
        cases = [
            (col % ("a", "INTEGER", "false", "false", "null") + "," +
             col % ("A", "INTEGER", "false", "false", "null"), 0, ""),
            (col % ("a", "INTEGER", "false", "true", "null"), 2, "[1]\n[1]\n"),
            (col % ("a", "INTEGER", "true", "false", "null"), 1, "[null]\n"),
            (col % ("a", "INTEGER", "false", "false", '"x"'), 0, ""),
            (col % ("a", "REAL", "false", "false", "null"), 1, "[1" + "0" * 400 + "]\n"),
        ]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x")
            for cols, n, body in cases:
                with open(path, "w") as f:
                    f.write(hdr % (cols, n) + body)
                with self.assertRaises(ExecutionError):
                    connect(path)


class TestExpr(Base):
    def one(self, expr):
        return self.q("SELECT " + expr)[0][0]

    def test_arith(self):
        self.assertEqual(self.one("7/2"), 3)
        self.assertEqual(self.one("-7/2"), -3)
        self.assertEqual(self.one("-7 % 3"), -1)
        self.assertEqual(self.one("7.5 % 2"), 1.5)
        self.assertIsNone(self.one("1/0"))
        self.assertIsNone(self.one("1 % 0.0"))
        self.assertEqual(self.one("1 + 2 * 3 - -1"), 8)
        self.assertEqual(self.one("1 / 2.0"), 0.5)
        self.assertEqual(self.one("'a' || 'b'"), "ab")
        self.err("SELECT 'a' + 1")
        self.err("SELECT 1 || 'a'")

    def test_logic(self):
        self.assertEqual(self.one("NULL AND 0"), 0)
        self.assertIsNone(self.one("NULL AND 1"))
        self.assertEqual(self.one("NULL OR 1"), 1)
        self.assertIsNone(self.one("NOT NULL"))
        self.assertIsNone(self.one("NULL = NULL"))
        self.assertEqual(self.one("NULL IS NULL"), 1)
        self.assertEqual(self.one("1 IS NOT NULL"), 1)
        self.assertEqual(self.one("1 = 1.0"), 1)
        self.assertEqual(self.one("1 < 2 = 1"), 1)
        self.err("SELECT 0 AND 'a' < 1")
        self.err("SELECT 'a' AND 1")
        self.err("SELECT 1 < 'a'")

    def test_in_between_like(self):
        self.assertIsNone(self.one("1 IN (2, NULL)"))
        self.assertEqual(self.one("1 IN (2, 3)"), 0)
        self.assertEqual(self.one("1 NOT IN (2, 3)"), 1)
        self.assertIsNone(self.one("NULL IN (1)"))
        self.err("SELECT 1 IN (1, 'a')")
        self.assertEqual(self.one("2 BETWEEN 1 AND 3"), 1)
        self.assertEqual(self.one("2 NOT BETWEEN 1 AND 3"), 0)
        self.assertEqual(self.one("'ab' || 'c' LIKE 'a_c'"), 1)
        self.assertEqual(self.one("'a\nb' LIKE 'a%'"), 1)
        self.assertEqual(self.one("'abc' LIKE 'AB%'"), 0)
        self.assertEqual(self.one("'a.c' LIKE 'a.c'"), 1)
        self.assertEqual(self.one("'abc' LIKE 'a.c'"), 0)
        self.assertIsNone(self.one("NULL LIKE 'a'"))
        self.err("SELECT 1 LIKE 'a'")

    def test_functions(self):
        self.assertEqual(self.one("UPPER('aé')"), "Aé")
        self.assertEqual(self.one("lower('AB')"), "ab")
        self.assertEqual(self.one("LENGTH('héé')"), 3)
        self.assertEqual(self.one("ABS(-2.5)"), 2.5)
        self.assertEqual(self.one("TYPEOF(NULL)"), "null")
        self.assertEqual(self.one("COALESCE(NULL, NULL, 3)"), 3)
        self.assertIsNone(self.one("UPPER(NULL)"))
        self.err("SELECT UPPER(1)")
        self.err("SELECT UPPER()", "wrong number of arguments to UPPER")
        self.err("SELECT nope(1)", "no such function: nope")
        self.err("SELECT SUM(*)")
        self.err("SELECT COUNT(1, 2)", "wrong number of arguments to COUNT")


class TestSelect(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE a (id INTEGER PRIMARY KEY, g TEXT, v INTEGER);
            CREATE TABLE b (id INTEGER, aid INTEGER, w TEXT);
            INSERT INTO a VALUES (1, 'x', 10), (2, 'y', NULL), (3, 'x', 5), (4, NULL, 7);
            INSERT INTO b VALUES (1, 1, 'p'), (2, 1, 'q'), (3, 3, 'r');
        """)

    def test_columns(self):
        self.q("SELECT ID, a.g AS Grp, v+  1, count(*) FROM a GROUP BY id, a.g, v")
        self.assertEqual(self.db.columns, ["id", "Grp", "v+  1", "count(*)"])
        self.q("SELECT * FROM a JOIN b ON a.id = b.aid")
        self.assertEqual(self.db.columns, ["id", "g", "v", "id", "aid", "w"])
        self.q("SELECT 1")
        self.assertEqual(self.db.columns, ["1"])
        self.err("SELECT nope")
        self.assertEqual(self.db.columns, ["1"])

    def test_joins(self):
        self.assertEqual(self.q("SELECT a.id, w FROM a JOIN b ON a.id = b.aid"),
                         [(1, "p"), (1, "q"), (3, "r")])
        self.assertEqual(self.q("SELECT a.id, w FROM a LEFT OUTER JOIN b ON a.id = b.aid"),
                         [(1, "p"), (1, "q"), (2, None), (3, "r"), (4, None)])
        self.assertEqual(self.q("SELECT x.id FROM a x INNER JOIN a AS y ON y.id = x.id + 1"),
                         [(1,), (2,), (3,)])
        self.err("SELECT id FROM a, b".replace(", ", " JOIN ") + " ON 1", "ambiguous column name: id")
        self.err("SELECT a.id FROM a x JOIN b ON 1", "no such column: a.id")
        self.err("SELECT 1 FROM a JOIN a ON 1")
        self.err("SELECT 1 FROM a JOIN b ON b.nope = 1", "no such column: b.nope")
        self.err("SELECT * FROM a JOIN b ON c.id = 1")

    def test_where_order_limit(self):
        self.assertEqual(self.q("SELECT id FROM a WHERE v > 5 ORDER BY v DESC"), [(1,), (4,)])
        self.assertEqual(self.q("SELECT id FROM a ORDER BY v"), [(2,), (3,), (4,), (1,)])
        self.assertEqual(self.q("SELECT id FROM a ORDER BY v DESC"), [(1,), (4,), (3,), (2,)])
        self.assertEqual(self.q("SELECT g, id FROM a ORDER BY g, id DESC"),
                         [(None, 4), ("x", 3), ("x", 1), ("y", 2)])
        self.assertEqual(self.q("SELECT id AS k FROM a ORDER BY K DESC LIMIT 2 OFFSET 1"),
                         [(3,), (2,)])
        self.assertEqual(self.q("SELECT g, v FROM a ORDER BY 2 DESC LIMIT 1"), [("x", 10)])
        self.err("SELECT id FROM a ORDER BY 2", "ORDER BY position 2 out of range")
        self.err("SELECT id FROM a WHERE g")
        self.err("SELECT id FROM a ORDER BY id, g || 'x' + 1")
        self.err("SELECT id FROM a ORDER BY ASC", cls=SQLError)
        with self.assertRaises(SQLError):
            self.q("SELECT id FROM a OFFSET 1")

    def test_distinct_and_aggregates(self):
        self.assertEqual(self.q("SELECT DISTINCT g FROM a"), [("x",), ("y",), (None,)])
        self.assertEqual(self.q("SELECT g, COUNT(*), COUNT(v), SUM(v), AVG(v), MIN(v), MAX(v) "
                                "FROM a GROUP BY g"),
                         [("x", 2, 2, 15, 7.5, 5, 10), ("y", 1, 0, None, None, None, None),
                          (None, 1, 1, 7, 7.0, 7, 7)])
        self.assertEqual(self.q("SELECT g FROM a GROUP BY g HAVING COUNT(*) > 1"), [("x",)])
        self.assertEqual(self.q("SELECT COUNT(*) FROM a WHERE id > 100"), [(0,)])
        self.assertEqual(self.q("SELECT g FROM a WHERE id > 100 GROUP BY g"), [])
        self.assertEqual(self.q("SELECT SUM(v) FROM a WHERE id > 100"), [(None,)])
        self.assertEqual(self.q("SELECT g FROM a GROUP BY g ORDER BY COUNT(*) DESC, g"),
                         [("x",), (None,), ("y",)])
        self.assertEqual(self.q("SELECT SUM(v + 0.5) FROM a"), [(23.5,)])
        self.err("SELECT id, COUNT(*) FROM a", None)
        self.err("SELECT COUNT(*) FROM a WHERE COUNT(*) > 1", "misuse of aggregate function COUNT")
        self.err("SELECT SUM(COUNT(*)) FROM a", "misuse of aggregate function COUNT")
        self.err("SELECT MIN(g + v) FROM a")
        self.err("SELECT * FROM a GROUP BY g")
        self.err("SELECT COUNT(*) FROM a GROUP BY COUNT(*)")

    def test_no_from_star(self):
        self.err("SELECT *")
        self.assertEqual(self.q("SELECT 1 WHERE 0"), [])
        self.assertEqual(self.q("SELECT 1, 2 LIMIT 0"), [])


class TestTransactions(Base):
    def test_basic(self):
        self.q("CREATE TABLE t (a INTEGER)")
        self.q("BEGIN TRANSACTION")
        self.assertTrue(self.db.in_transaction)
        self.err("BEGIN", "cannot start a transaction within a transaction")
        self.q("INSERT INTO t VALUES (1)")
        self.err("INSERT INTO t VALUES (2), ('x')")
        self.q("CREATE TABLE u (a INTEGER)")
        self.q("DROP TABLE t")
        self.assertTrue(self.db.in_transaction)
        self.q("ROLLBACK")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("SELECT * FROM t"), [])
        self.err("SELECT * FROM u")
        self.err("COMMIT", "no transaction is active")
        self.err("ROLLBACK", "no transaction is active")
        self.q("BEGIN")
        self.q("INSERT INTO t VALUES (1)")
        self.q("COMMIT")
        self.assertEqual(self.q("SELECT * FROM t"), [(1,)])

    def test_close_rolls_back(self):
        self.q("CREATE TABLE t (a INTEGER)")
        self.q("BEGIN")
        self.q("INSERT INTO t VALUES (1)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("SELECT * FROM t"), [])


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.mini")

    def tearDown(self):
        self.dir.cleanup()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""CREATE TABLE T (Id INTEGER PRIMARY KEY, r REAL DEFAULT 1,
            s TEXT NOT NULL DEFAULT 'é');
            INSERT INTO T (Id, r) VALUES (1, 1.0), (2, 2.5); CREATE TABLE e (a INTEGER)""")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertTrue(lines[1].startswith('{"table": "T", "columns": [{"name": "Id"'))
        self.assertTrue(lines[1].endswith('"rows": 2}'))
        self.assertEqual(lines[3], '[2, 2.5, "\\u00e9"]')
        self.assertEqual(lines[-1], "")
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t"), [(1, 1.0, "é"), (2, 2.5, "é")])
        self.assertIsInstance(db2.execute("SELECT r FROM t")[0][0], float)
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO t (Id) VALUES (2)")
        self.assertEqual(db2.execute("SELECT 1 FROM e"), [])

    def test_transaction_writes(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(1,)])

    def test_failed_write(self):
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
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(1,)])

    def test_corrupt_and_empty(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])
        good = ('MINISQL 1\n{"table":"t","columns":[{"name":"a","type":"INTEGER",'
                '"primary_key":false,"not_null":false,"unique":false,"default":null}],'
                '"rows":%d}\n  [1] \n')
        for text in ["junk\n", "MINISQL 1\n{bad\n", good % 2, "MINISQL 1\n[1]\n"]:
            with open(self.path, "w") as f:
                f.write(text)
            with self.assertRaises(ExecutionError) as c:
                connect(self.path)
            self.assertIn("corrupt database file", str(c.exception))
        with open(self.path, "w") as f:
            f.write(good % 1)
        self.assertEqual(connect(self.path).execute("SELECT a FROM t"), [(1,)])

    def test_pathlike(self):
        import pathlib
        db = connect(pathlib.Path(self.path))
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertTrue(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
