import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def fresh():
    db = connect()
    db.executescript("""
        CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT 'x',
                        v REAL, u INTEGER UNIQUE);
        INSERT INTO t VALUES (1,'a',1.5,10),(2,'b',NULL,NULL),(3,'a',2,NULL);
    """)
    return db


class LexParse(unittest.TestCase):
    def err(self, sql, line, col, script=False):
        with self.assertRaises(SQLError) as cm:
            (connect().executescript if script else connect().execute)(sql)
        self.assertEqual((cm.exception.line, cm.exception.column), (line, col), sql)
        self.assertTrue(str(cm.exception).startswith(f"{line}:{col}: "))

    def test_positions(self):
        self.err("SELECT 1 +", 1, 11)
        self.err("SELECT 1x", 1, 8)
        self.err("SELECT\n  'abc", 2, 3)
        self.err("SELECT 1 /* x", 1, 10)
        self.err("SELECT 1 @", 1, 10)
        self.err("SELECT 1 SELECT 2", 1, 10)
        self.err("", 1, 1)
        self.err("-- hi\n", 2, 1)
        self.err("SELECT 1 FROM", 1, 14)
        self.err("SELECT FROM @", 1, 13)  # lexical error wins over syntax error
        self.err("SELECT 1;\nSELECT FROM", 2, 8, script=True)

    def test_numbers_and_strings(self):
        db = connect()
        self.assertEqual(db.execute("SELECT 1., .5, 1e3, 2.5E-1, 'it''s', 1--2"),
                         [(1.0, 0.5, 1000.0, 0.25, "it's", 1)])
        self.assertEqual(db.execute("SELECT 'a\nb' /* c */ ;"), [("a\nb",)])
        self.assertEqual(db.execute("SELECT 12345678901234567890 * 10"),
                         [(123456789012345678900,)])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            connect().execute(b"SELECT 1")
        with self.assertRaises(TypeError):
            connect().executescript(None)

    def test_script_parses_all_first(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.executescript("CREATE TABLE a (x INTEGER); SELECT FROM")
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM a")
        self.assertEqual(db.executescript(""), [])
        self.assertEqual(db.executescript(";;CREATE TABLE a (x INTEGER);; SELECT 1;"), [(1,)])

    def test_error_classes(self):
        self.assertTrue(issubclass(SQLError, ValueError))
        self.assertFalse(issubclass(ExecutionError, ValueError))
        self.assertFalse(issubclass(ExecutionError, SQLError))


class Expressions(unittest.TestCase):
    def q(self, sql):
        return connect().execute(sql)

    def test_arithmetic(self):
        self.assertEqual(self.q("SELECT 7/2, -7/2, -7%3, 7%-3, 1/0, 1%0.0, 7.5%2, 2*3.0"),
                         [(3, -3, -1, 1, None, None, 1.5, 6.0)])
        self.assertEqual(self.q("SELECT -(-2), +3, 'a'||'b', NULL||'a'"),
                         [(2, 3, "ab", None)])

    def test_logic(self):
        self.assertEqual(self.q("SELECT NULL=NULL, NULL AND 0, NULL OR 1, NOT NULL, 1 AND NULL,"
                                " NULL IS NULL, 1 IS NOT NULL"),
                         [(None, 0, 1, None, None, 1, 1)])
        self.assertEqual(self.q("SELECT 1 = 1 = 1, 1 < 2 = 1"), [(1, 1)])
        self.assertEqual(self.q("SELECT NOT 1 = 2 AND 1 OR 0"), [(1,)])

    def test_in_between_like(self):
        self.assertEqual(self.q("SELECT 1 IN (2,NULL), 1 IN (1,NULL), 3 NOT IN (1,2), NULL IN (1)"),
                         [(None, 1, 1, None)])
        self.assertEqual(self.q("SELECT 2 BETWEEN 1 AND 3, 2 NOT BETWEEN 1 AND 1+0, "
                                "'b' BETWEEN 'a' || '' AND 'c'"), [(1, 1, 1)])
        self.assertEqual(self.q("SELECT 'abc' LIKE 'a%', 'abc' LIKE 'a_', 'A' LIKE 'a', "
                                "'a\nb' LIKE 'a%b', 'a.c' LIKE 'a.c', 'abc' NOT LIKE 'x%', "
                                "NULL LIKE 'a'"), [(1, 0, 0, 1, 1, 1, None)])

    def test_functions(self):
        self.assertEqual(self.q("SELECT upper('aé'), LOWER('AÉ'), length('aé'), "
                                "abs(-2.5), typeof(1), typeof(1.0), typeof('a'), typeof(NULL), "
                                "coalesce(NULL, NULL, 3), abs(NULL)"),
                         [("Aé", "aÉ", 2, 2.5, "integer", "real", "text", "null",
                           3, None)])

    def test_execution_errors(self):
        for sql in ["SELECT 'a' + 1", "SELECT 1 = 'a'", "SELECT 0 AND 'a' < 1", "SELECT 1 || 2",
                    "SELECT 1 LIKE 1", "SELECT upper(1)", "SELECT nosuch(1)", "SELECT upper()",
                    "SELECT sum(*)", "SELECT x", "SELECT SUM(SUM(1))",
                    "SELECT 1 WHERE COUNT(*) > 0", "SELECT 1 FROM nosuch", "SELECT *",
                    "SELECT 1 WHERE 'a'", "SELECT NOT 'a'"]:
            with self.assertRaises(ExecutionError, msg=sql):
                self.q(sql)

    def test_column_names(self):
        db = fresh()
        db.execute("SELECT ID, T.Name, v+ 1, id * 2 AS Two FROM t")
        self.assertEqual(db.columns, ["id", "name", "v+ 1", "Two"])
        db.execute("SELECT * FROM t")
        self.assertEqual(db.columns, ["id", "name", "v", "u"])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT nosuch FROM t")
        self.assertEqual(db.columns, ["id", "name", "v", "u"])
        db.execute("CREATE TABLE z (a INTEGER)")
        self.assertEqual(db.columns, ["id", "name", "v", "u"])


class Robustness(unittest.TestCase):
    def test_like_is_not_exponential(self):
        db = connect()
        self.assertEqual(db.execute("SELECT '%s' LIKE '%s'" % ("a" * 60, "%a" * 14 + "%b")),
                         [(0,)])
        self.assertEqual(db.execute("SELECT 'abcabc' LIKE '%b_a%', 'ab' LIKE '%%%b'"),
                         [(1, 1)])

    def test_huge_inputs(self):
        db = connect()
        self.assertEqual(db.execute("SELECT 1" + "0" * 5000 + " > 1"), [(1,)])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT " + "(" * 20000 + "1" + ")" * 20000)


class Select(unittest.TestCase):
    def test_basic(self):
        db = fresh()
        self.assertEqual(db.execute("SELECT id FROM t WHERE v IS NOT NULL ORDER BY id DESC"),
                         [(3,), (1,)])
        self.assertEqual(db.execute("SELECT DISTINCT name FROM t"), [("a",), ("b",)])
        self.assertEqual(db.execute("SELECT id FROM t ORDER BY u, id LIMIT 2 OFFSET 1"),
                         [(3,), (1,)])
        self.assertEqual(db.execute("SELECT name AS n, id FROM t ORDER BY n DESC, 2"),
                         [("b", 2), ("a", 1), ("a", 3)])
        self.assertEqual(db.execute("SELECT 1 FROM t WHERE id = 99"), [])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT id FROM t ORDER BY 5")
        with self.assertRaises(ExecutionError):
            db.execute("SELECT id FROM t ORDER BY name, v + name")

    def test_aggregates(self):
        db = fresh()
        self.assertEqual(db.execute("SELECT COUNT(*), COUNT(v), SUM(id), SUM(v), AVG(id), "
                                    "MIN(name), MAX(v) FROM t"),
                         [(3, 2, 6, 3.5, 2.0, "a", 2.0)])
        self.assertEqual(db.execute("SELECT name, COUNT(*) c FROM t GROUP BY name "
                                    "HAVING COUNT(*) > 1 ORDER BY c"), [("a", 2)])
        db.execute("CREATE TABLE e (x INTEGER)")
        self.assertEqual(db.execute("SELECT COUNT(*), SUM(x), MAX(x) FROM e"),
                         [(0, None, None)])
        self.assertEqual(db.execute("SELECT x FROM e GROUP BY x"), [])
        self.assertEqual(db.execute("SELECT name FROM t GROUP BY name ORDER BY MAX(id) DESC"),
                         [("a",), ("b",)])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT id, COUNT(*) FROM t")
        with self.assertRaises(ExecutionError):
            db.execute("SELECT MIN(name + 1) FROM t")

    def test_joins(self):
        db = connect()
        db.executescript("""
            CREATE TABLE a (id INTEGER, x TEXT); CREATE TABLE b (id INTEGER, y TEXT);
            INSERT INTO a VALUES (1,'a1'),(2,'a2'),(3,'a3');
            INSERT INTO b VALUES (1,'b1'),(1,'b1x'),(3,'b3');
        """)
        self.assertEqual(db.execute("SELECT a.id, y FROM a JOIN b ON a.id = b.id"),
                         [(1, "b1"), (1, "b1x"), (3, "b3")])
        self.assertEqual(db.execute("SELECT x, y FROM a LEFT OUTER JOIN b "
                                    "ON a.id=b.id AND y<>'b1x'"),
                         [("a1", "b1"), ("a2", None), ("a3", "b3")])
        self.assertEqual(db.execute("SELECT p.*, q.y FROM a AS p INNER JOIN b q ON p.id = q.id "
                                    "WHERE q.y LIKE '%x'"), [(1, "a1", "b1x")])
        self.assertEqual(db.columns, ["id", "x", "y"])
        for sql in ["SELECT id FROM a JOIN b ON a.id = b.id", "SELECT a.id FROM a p",
                    "SELECT * FROM a JOIN a ON 1", "SELECT * FROM a JOIN b ON c.id = 1"]:
            with self.assertRaises(ExecutionError, msg=sql):
                db.execute(sql)


class Dml(unittest.TestCase):
    def msg(self, db, sql):
        with self.assertRaises(ExecutionError) as cm:
            db.execute(sql)
        return str(cm.exception)

    def test_constraints(self):
        db = fresh()
        self.assertEqual(self.msg(db, "INSERT INTO t VALUES (1,'z',0,NULL)"),
                         "UNIQUE constraint failed: t.id")
        self.assertEqual(self.msg(db, "INSERT INTO T (ID) VALUES (7), (7)"),
                         "UNIQUE constraint failed: t.id")
        self.assertEqual(self.msg(db, "INSERT INTO t VALUES (5,'z',0,10.0)"),
                         "type mismatch for column u: expected INTEGER, got REAL")
        self.assertEqual(self.msg(db, "INSERT INTO t VALUES (5,NULL,0,1)"),
                         "NOT NULL constraint failed: t.name")
        self.assertEqual(self.msg(db, "INSERT INTO t VALUES (5)"), "expected 4 values, got 1")
        self.assertEqual(self.msg(db, "INSERT INTO t (id, ID) VALUES (5, 5)"),
                         "duplicate column name: ID")
        self.assertEqual(self.msg(db, "INSERT INTO t (zz) VALUES (5)"), "no such column: zz")
        self.assertEqual(self.msg(db, "CREATE TABLE T (a INTEGER)"), "table already exists: T")
        self.assertEqual(self.msg(db, "CREATE TABLE q (a INTEGER, A TEXT)"),
                         "duplicate column name: A")
        self.assertEqual(self.msg(db, "CREATE TABLE q (a INTEGER PRIMARY KEY, "
                                      "b TEXT PRIMARY KEY)"),
                         "multiple primary keys for table q")
        self.assertEqual(self.msg(db, "CREATE TABLE q (a INTEGER DEFAULT 'x')"),
                         "type mismatch for column a: expected INTEGER, got TEXT")
        self.assertEqual(self.msg(db, "DROP TABLE Nope"), "no such table: Nope")
        db.execute("DROP TABLE IF EXISTS nope")
        db.execute("CREATE TABLE IF NOT EXISTS t (a INTEGER)")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(3,)])  # atomic inserts
        db.execute("INSERT INTO t (id, v) VALUES (9, 1)")
        self.assertEqual(db.execute("SELECT name, typeof(v), u FROM t WHERE id = 9"),
                         [("x", "real", None)])

    def test_update_delete(self):
        db = fresh()
        db.execute("UPDATE t SET id = id + 1")
        self.assertEqual(db.execute("SELECT id FROM t"), [(2,), (3,), (4,)])
        self.assertIn("NOT NULL", self.msg(db, "UPDATE t SET name = NULL"))
        self.assertIn("UNIQUE", self.msg(db, "UPDATE t SET u = 5"))
        self.assertEqual(db.execute("SELECT u FROM t ORDER BY id"), [(10,), (None,), (None,)])
        db.execute("DELETE FROM t WHERE id > 2")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(1,)])
        db.execute("DELETE FROM t")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(0,)])

    def test_swap(self):
        db = connect()
        db.executescript("CREATE TABLE s (a INTEGER, b INTEGER); INSERT INTO s VALUES (1,2);")
        db.execute("UPDATE s SET a = b, b = a")
        self.assertEqual(db.execute("SELECT a, b FROM s"), [(2, 1)])

    def test_unique_semantics(self):
        db = connect()
        db.executescript("CREATE TABLE r (x REAL UNIQUE, s TEXT UNIQUE); "
                         "INSERT INTO r VALUES (1, 'a'), (NULL, 'A'), (NULL, NULL), "
                         "(NULL, NULL);")
        with self.assertRaises(ExecutionError):
            db.execute("INSERT INTO r VALUES (1.0, 'b')")


class Transactions(unittest.TestCase):
    def test_rollback_and_errors(self):
        db = fresh()
        db.execute("BEGIN")
        self.assertTrue(db.in_transaction)
        with self.assertRaises(ExecutionError):
            db.execute("BEGIN TRANSACTION")
        db.execute("DROP TABLE t")
        db.execute("CREATE TABLE n (a INTEGER)")
        with self.assertRaises(ExecutionError):
            db.execute("INSERT INTO n VALUES ('x')")
        self.assertTrue(db.in_transaction)
        db.execute("ROLLBACK TRANSACTION")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(3,)])
        for sql in ("COMMIT", "ROLLBACK"):
            with self.assertRaises(ExecutionError):
                db.execute(sql)

    def test_close_rolls_back(self):
        db = fresh()
        db.execute("BEGIN")
        db.execute("DELETE FROM t")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(3,)])


class Persistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "db.mini")

    def test_roundtrip(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""CREATE TABLE T (Id INTEGER PRIMARY KEY, r REAL DEFAULT -1.5,
                            s TEXT UNIQUE DEFAULT 'd');
                            INSERT INTO T (Id, r) VALUES (1, 1);
                            INSERT INTO T VALUES (2, 2.5, 'z');
                            INSERT INTO T VALUES (3, NULL, 'café €');""")
        text = pathlib.Path(self.path).read_text(encoding="utf-8")
        self.assertTrue(text.startswith("MINISQL 1\n") and text.endswith("\n"))
        self.assertTrue(text.isascii())
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t"), db.execute("SELECT * FROM t"))
        self.assertEqual(db2.columns, ["Id", "r", "s"])
        self.assertIsInstance(db2.execute("SELECT r FROM t")[0][0], float)
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO t (id) VALUES (1)")
        db2.execute("DELETE FROM t WHERE id = 1")
        db2.execute("INSERT INTO t (id) VALUES (10)")
        self.assertEqual(connect(self.path).execute("SELECT r, s FROM t WHERE id = 10"),
                         [(-1.5, "d")])

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("BEGIN")
        db.execute("CREATE TABLE a (x INTEGER)")
        self.assertFalse(os.path.exists(self.path))
        db.execute("COMMIT")
        self.assertEqual(pathlib.Path(self.path).read_text(encoding="utf-8").count("\n"), 2)

    def test_empty_and_corrupt(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])
        column = ('{"name": "x", "type": "INTEGER", "primary_key": false, '
                  '"not_null": false, "unique": false, "default": null}')
        for content in ["BAD\n", "MINISQL 1\nnot json\n", '{"x": 1}\n',
                        'MINISQL 1\n{"table": "a", "columns": [%s], "rows": 2}\n[1]\n' % column]:
            with open(self.path, "w") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))

    def test_invalid_contents_are_corrupt(self):
        def col(name, extra=""):
            return ('{"name": "%s", "type": "INTEGER", "primary_key": false, "not_null": false,'
                    ' "unique": %s, "default": null}' % (name, extra or "false"))
        for cols, rows in [([col("x"), col("X")], ["[1, 2]"]),
                           ([col("x", "true")], ["[1]", "[1]"])]:
            head = json.dumps({"table": "a", "columns": [json.loads(c) for c in cols],
                               "rows": len(rows)})
            text = "MINISQL 1\n" + head + "\n" + "".join(r + "\n" for r in rows)
            pathlib.Path(self.path).write_text(text, encoding="utf-8")
            with self.assertRaises(ExecutionError):
                connect(self.path)

    def test_write_failure_undoes(self):
        db = connect(self.path)
        db.execute("CREATE TABLE a (x INTEGER)")
        before = pathlib.Path(self.path).read_text(encoding="utf-8")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO a VALUES (1)")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM a"), [(0,)])
        self.assertEqual(pathlib.Path(self.path).read_text(encoding="utf-8"), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("BEGIN")
        db.execute("INSERT INTO a VALUES (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
        self.assertTrue(db.in_transaction)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT x FROM a"), [(1,)])

    def test_crlf_file_is_readable(self):
        db = connect(self.path)
        db.execute("CREATE TABLE a (x INTEGER)")
        raw = pathlib.Path(self.path).read_bytes().replace(b"\n", b"\r\n")
        pathlib.Path(self.path).write_bytes(raw)
        self.assertEqual(connect(self.path).execute("SELECT COUNT(*) FROM a"), [(0,)])

    def test_pathlike(self):
        db = connect(pathlib.Path(self.path))
        db.execute("CREATE TABLE a (x INTEGER)")
        self.assertTrue(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
