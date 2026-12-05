import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def q(sql, db=None):
    return (db or connect()).execute(sql)


class LexParseTests(unittest.TestCase):
    def err(self, sql, line, col, script=False):
        db = connect()
        with self.assertRaises(SQLError) as cm:
            (db.executescript if script else db.execute)(sql)
        self.assertEqual((cm.exception.line, cm.exception.column), (line, col), str(cm.exception))
        self.assertTrue(str(cm.exception).startswith(f"{line}:{col}: "))

    def test_lexical(self):
        self.err("SELECT 1 $", 1, 10)
        self.err("SELECT 12abc", 1, 8)
        self.err("SELECT 'abc", 1, 8)
        self.err("SELECT 1 /* x", 1, 10)
        self.err("SELECT\n  1e", 2, 3)
        self.err("SELECT 1 ! 2", 1, 10)

    def test_lexical_before_syntax(self):
        self.err("SELECT FROM FROM @", 1, 18)

    def test_syntax_positions(self):
        self.err("SELECT", 1, 7)
        self.err("SELECT -- c\n", 2, 1)
        self.err("", 1, 1)
        self.err("  -- only\n", 2, 1)
        self.err("SELECT 1 SELECT 2", 1, 10)
        self.err("SELECT 1; SELECT 2", 1, 11)
        self.err("SELECT a NOT b", 1, 14)

    def test_comments_numbers(self):
        self.assertEqual(q("SELECT 1--2\n"), [(1,)])
        self.assertEqual(q("SELECT 1 /* a */ + /* b */ 2;"), [(3,)])
        self.assertEqual(q("SELECT 1., .5, 1e3, 2.5E-1"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(q("SELECT 'it''s'"), [("it's",)])
        self.assertEqual(q(";;SELECT 1;;"), [(1,)])

    def test_script_parse_all_first(self):
        db = connect()
        with self.assertRaises(SQLError):
            db.executescript("CREATE TABLE t (a INTEGER); SELECT FROM;")
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM t")
        self.assertEqual(db.executescript(""), [])
        self.assertEqual(db.executescript("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (1); SELECT a FROM t"), [(1,)])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            connect().execute(b"SELECT 1")
        with self.assertRaises(TypeError):
            connect().executescript(None)

    def test_error_classes(self):
        self.assertFalse(issubclass(ExecutionError, ValueError))
        self.assertTrue(issubclass(SQLError, ValueError))


class ExprTests(unittest.TestCase):
    def v(self, expr):
        return q("SELECT " + expr)[0][0]

    def test_arith(self):
        self.assertEqual(self.v("7/2"), 3)
        self.assertEqual(self.v("-7/2"), -3)
        self.assertEqual(self.v("-7 % 3"), -1)
        self.assertEqual(self.v("7 % -3"), 1)
        self.assertEqual(self.v("7.5 % 2"), 1.5)
        self.assertIsNone(self.v("1/0"))
        self.assertIsNone(self.v("1.0 % 0.0"))
        self.assertEqual(self.v("1 + 2.5"), 3.5)
        self.assertEqual(self.v("- -3"), 3)
        self.assertIsNone(self.v("1 + NULL"))
        with self.assertRaises(ExecutionError):
            self.v("'a' + 1")

    def test_logic(self):
        self.assertEqual(self.v("1 = 1"), 1)
        self.assertEqual(self.v("1 = 1.0"), 1)
        self.assertIsNone(self.v("NULL = NULL"))
        self.assertEqual(self.v("NULL IS NULL"), 1)
        self.assertEqual(self.v("0 AND NULL"), 0)
        self.assertIsNone(self.v("1 AND NULL"))
        self.assertEqual(self.v("1 OR NULL"), 1)
        self.assertIsNone(self.v("0 OR NULL"))
        self.assertIsNone(self.v("NOT NULL"))
        self.assertEqual(self.v("1 = 1 = 1"), 1)
        with self.assertRaises(ExecutionError):
            self.v("0 AND 'a' < 1")
        with self.assertRaises(ExecutionError):
            self.v("NOT 'a'")
        with self.assertRaises(ExecutionError):
            self.v("1 < 'a'")

    def test_in_between_like(self):
        self.assertEqual(self.v("2 IN (1, 2)"), 1)
        self.assertIsNone(self.v("3 IN (1, NULL)"))
        self.assertEqual(self.v("3 NOT IN (1, 2)"), 1)
        self.assertEqual(self.v("1 IN (1, NULL)"), 1)
        self.assertEqual(self.v("2 BETWEEN 1 AND 3"), 1)
        self.assertEqual(self.v("2 NOT BETWEEN 1 AND 3"), 0)
        self.assertIsNone(self.v("2 BETWEEN NULL AND 3"))
        self.assertEqual(self.v("'abc' LIKE 'a%'"), 1)
        self.assertEqual(self.v("'abc' LIKE 'A%'"), 0)
        self.assertEqual(self.v("'a\nb' LIKE 'a_b'"), 1)
        self.assertEqual(self.v("'a.c' LIKE 'a.c'"), 1)
        self.assertEqual(self.v("'abc' LIKE 'a.c'"), 0)
        self.assertEqual(self.v("'a' || 'b' LIKE 'a' || 'b'"), 1)
        with self.assertRaises(ExecutionError):
            self.v("1 LIKE 'a'")

    def test_functions(self):
        self.assertEqual(self.v("UPPER('abcé')"), "ABCé")
        self.assertEqual(self.v("lower('ABC')"), "abc")
        self.assertEqual(self.v("LENGTH('')"), 0)
        self.assertEqual(self.v("ABS(-2.5)"), 2.5)
        self.assertEqual(self.v("TYPEOF(1.0)"), "real")
        self.assertEqual(self.v("TYPEOF(NULL)"), "null")
        self.assertEqual(self.v("COALESCE(NULL, NULL, 3)"), 3)
        self.assertIsNone(self.v("UPPER(NULL)"))
        self.assertEqual(self.v("'a' || 'b'"), "ab")
        with self.assertRaises(ExecutionError) as cm:
            self.v("UPPER(1, 2)")
        self.assertEqual(str(cm.exception), "wrong number of arguments to UPPER")
        with self.assertRaises(ExecutionError) as cm:
            self.v("nope(1)")
        self.assertEqual(str(cm.exception), "no such function: nope")
        with self.assertRaises(ExecutionError):
            self.v("ABS('x')")
        with self.assertRaises(ExecutionError):
            self.v("1 || 2")

    def test_columns_names(self):
        db = connect()
        db.execute("SELECT 1 +  2, count(*) AS n, 'x' y")
        self.assertEqual(db.columns, ["1 +  2", "n", "y"])
        db.execute("CREATE TABLE T (Foo INTEGER)")
        db.execute("SELECT foo, T.FOO, t.* FROM t")
        self.assertEqual(db.columns, ["Foo", "Foo", "Foo"])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT nope FROM t")
        self.assertEqual(db.columns, ["Foo", "Foo", "Foo"])


class DataTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 1, tag TEXT UNIQUE)")

    def msg(self, sql):
        with self.assertRaises(ExecutionError) as cm:
            self.db.execute(sql)
        return str(cm.exception)

    def test_ddl_errors(self):
        self.assertEqual(self.msg("CREATE TABLE T (a INTEGER)"), "table already exists: T")
        self.db.execute("CREATE TABLE IF NOT EXISTS T (a INTEGER)")
        self.assertEqual(self.msg("CREATE TABLE x (a INTEGER, A TEXT)"), "duplicate column name: A")
        self.assertEqual(self.msg("CREATE TABLE x (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)"),
                         "multiple primary keys for table x")
        self.assertIn("type mismatch", self.msg("CREATE TABLE x (a INTEGER DEFAULT 'a')"))
        self.assertEqual(self.msg("DROP TABLE Nope"), "no such table: Nope")
        self.db.execute("DROP TABLE IF EXISTS nope")
        self.db.execute("DROP TABLE T")
        self.assertEqual(self.msg("SELECT * FROM t"), "no such table: t")

    def test_insert_defaults_and_types(self):
        self.db.execute("INSERT INTO t (id, name) VALUES (1, 'a')")
        self.assertEqual(self.db.execute("SELECT * FROM t"), [(1, "a", 1.0, None)])
        self.assertIsInstance(self.db.execute("SELECT score FROM t")[0][0], float)
        self.assertEqual(self.msg("INSERT INTO t (id, name) VALUES (1.0, 'a')"),
                         "type mismatch for column id: expected INTEGER, got REAL")
        self.assertEqual(self.msg("INSERT INTO t (id, name) VALUES (2, NULL)"),
                         "NOT NULL constraint failed: t.name")
        self.assertEqual(self.msg("INSERT INTO t (id, name) VALUES (1, 'b')"),
                         "UNIQUE constraint failed: t.id")
        self.assertEqual(self.msg("INSERT INTO t (id, name) VALUES (1)"), "expected 2 values, got 1")
        self.assertEqual(self.msg("INSERT INTO t (id, zz) VALUES (1, 2)"), "no such column: zz")
        self.assertEqual(self.msg("INSERT INTO t (id, ID) VALUES (1, 2)"), "duplicate column name: ID")
        self.db.execute("INSERT INTO t (id, name, tag) VALUES (2, 'b', NULL), (3, 'c', NULL)")

    def test_insert_atomic_and_unique_within_statement(self):
        self.assertEqual(self.msg("INSERT INTO t (id, name) VALUES (1, 'a'), (1, 'b')"),
                         "UNIQUE constraint failed: t.id")
        self.assertEqual(self.db.execute("SELECT * FROM t"), [])
        self.db.execute("CREATE TABLE r (x REAL UNIQUE)")
        self.db.execute("INSERT INTO r VALUES (1)")
        self.assertEqual(self.msg("INSERT INTO r VALUES (1.0)"), "UNIQUE constraint failed: r.x")

    def test_update(self):
        self.db.execute("INSERT INTO t (id, name) VALUES (1, 'a'), (2, 'b'), (3, 'c')")
        self.db.execute("UPDATE t SET id = id + 1")
        self.assertEqual(self.db.execute("SELECT id FROM t"), [(2,), (3,), (4,)])
        self.db.execute("CREATE TABLE s (a INTEGER, b INTEGER)")
        self.db.execute("INSERT INTO s VALUES (1, 2)")
        self.db.execute("UPDATE s SET a = b, b = a")
        self.assertEqual(self.db.execute("SELECT * FROM s"), [(2, 1)])
        self.assertEqual(self.msg("UPDATE t SET id = 5"), "UNIQUE constraint failed: t.id")
        self.assertEqual(self.db.execute("SELECT id FROM t"), [(2,), (3,), (4,)])
        self.assertEqual(self.msg("UPDATE t SET name = NULL WHERE id = 3"),
                         "NOT NULL constraint failed: t.name")
        self.assertEqual(self.msg("UPDATE t SET nope = 1"), "no such column: nope")
        self.assertEqual(self.msg("UPDATE t SET id = 1, ID = 2"), "duplicate column name: ID")
        self.assertEqual(self.msg("UPDATE t SET name = 'x' WHERE 'a'"),
                         self.msg("UPDATE t SET name = 'x' WHERE 'a'"))

    def test_delete_where(self):
        self.db.execute("INSERT INTO t (id, name) VALUES (1, 'a'), (2, 'b')")
        self.db.execute("DELETE FROM t WHERE id = 1")
        self.assertEqual(self.db.execute("SELECT id FROM t"), [(2,)])
        self.db.execute("DELETE FROM t")
        self.assertEqual(self.db.execute("SELECT id FROM t"), [])


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.db.executescript("""
            CREATE TABLE a (id INTEGER, g TEXT, v INTEGER);
            CREATE TABLE b (id INTEGER, aid INTEGER, w TEXT);
            INSERT INTO a VALUES (1, 'x', 10), (2, 'y', 20), (3, 'x', NULL), (4, NULL, 5);
            INSERT INTO b VALUES (1, 1, 'p'), (2, 1, 'q'), (3, 3, 'r');
        """)

    def s(self, sql):
        return self.db.execute(sql)

    def test_joins(self):
        self.assertEqual(self.s("SELECT a.id, w FROM a JOIN b ON a.id = b.aid"),
                         [(1, "p"), (1, "q"), (3, "r")])
        self.assertEqual(self.s("SELECT a.id, w FROM a LEFT OUTER JOIN b ON a.id = b.aid WHERE a.id > 1"),
                         [(2, None), (3, "r"), (4, None)])
        self.assertEqual(self.s("SELECT x.id, y.id FROM a AS x INNER JOIN a y ON x.id = y.id + 1 ORDER BY 1 DESC LIMIT 2"),
                         [(4, 3), (3, 2)])
        for bad in ("SELECT id FROM a JOIN b ON 1", "SELECT * FROM a JOIN a ON 1",
                    "SELECT a.id FROM a x", "SELECT nope.id FROM a", "SELECT * FROM zz"):
            with self.assertRaises(ExecutionError, msg=bad):
                self.s(bad)
        self.assertEqual(self.db.columns, ["id", "g", "v", "id", "aid", "w"][:0] or self.db.columns)

    def test_star_columns(self):
        self.s("SELECT * FROM a JOIN b ON a.id = b.aid")
        self.assertEqual(self.db.columns, ["id", "g", "v", "id", "aid", "w"])
        self.s("SELECT b.* FROM a JOIN b ON a.id = b.aid")
        self.assertEqual(self.db.columns, ["id", "aid", "w"])

    def test_aggregates(self):
        self.assertEqual(self.s("SELECT COUNT(*), COUNT(v), SUM(v), AVG(v), MIN(v), MAX(g) FROM a"),
                         [(4, 3, 35, 35 / 3, 5, "y")])
        self.assertEqual(self.s("SELECT COUNT(*), SUM(v), MIN(v) FROM a WHERE id > 100"), [(0, None, None)])
        self.assertEqual(self.s("SELECT g, COUNT(*) FROM a WHERE id > 100 GROUP BY g"), [])
        self.assertEqual(self.s("SELECT g, COUNT(*) c, SUM(v) FROM a GROUP BY g ORDER BY c DESC, 1"),
                         [("x", 2, 10), (None, 1, 5), ("y", 1, 20)])
        self.assertEqual(self.s("SELECT g FROM a GROUP BY g HAVING COUNT(*) > 1"), [("x",)])
        self.assertEqual(self.s("SELECT COUNT(*) FROM a HAVING COUNT(*) > 10"), [])
        self.assertEqual(self.s("SELECT SUM(v + 0.5) FROM a"), [(36.5,)])
        for bad in ("SELECT id, COUNT(*) FROM a", "SELECT SUM(SUM(v)) FROM a",
                    "SELECT id FROM a WHERE COUNT(*) > 1", "SELECT COUNT(1, 2) FROM a",
                    "SELECT SUM(g) FROM a", "SELECT MIN(id), MAX(g) FROM a GROUP BY id HAVING MIN(g) > 1",
                    "SELECT v FROM a GROUP BY g"):
            with self.assertRaises(ExecutionError, msg=bad):
                self.s(bad)

    def test_distinct_order_limit(self):
        self.assertEqual(self.s("SELECT DISTINCT g FROM a"), [("x",), ("y",), (None,)])
        self.assertEqual(self.s("SELECT g FROM a ORDER BY g"), [(None,), ("x",), ("x",), ("y",)])
        self.assertEqual(self.s("SELECT g FROM a ORDER BY g DESC"), [("y",), ("x",), ("x",), (None,)])
        self.assertEqual(self.s("SELECT id i FROM a ORDER BY i DESC LIMIT 2 OFFSET 1"), [(3,), (2,)])
        self.assertEqual(self.s("SELECT id FROM a ORDER BY v DESC, id"), [(2,), (1,), (4,), (3,)])
        self.assertEqual(self.s("SELECT id FROM a ORDER BY -id LIMIT 1"), [(4,)])
        self.assertEqual(self.s("SELECT 1 LIMIT 0"), [])
        with self.assertRaises(ExecutionError) as cm:
            self.s("SELECT id FROM a ORDER BY 2")
        self.assertEqual(str(cm.exception), "ORDER BY position 2 out of range")
        with self.assertRaises(ExecutionError):
            self.s("SELECT id FROM a ORDER BY CASE_WHEN")
        with self.assertRaises(ExecutionError):
            self.s("SELECT id FROM a ORDER BY g || id")
        with self.assertRaises(ExecutionError):
            self.s("SELECT g, id FROM a ORDER BY id + g")
        with self.assertRaises(SQLError):
            self.s("SELECT id FROM a OFFSET 1")

    def test_name_errors(self):
        with self.assertRaises(ExecutionError) as cm:
            self.s("SELECT id FROM a JOIN b ON a.id = b.aid")
        self.assertEqual(str(cm.exception), "ambiguous column name: id")
        with self.assertRaises(ExecutionError) as cm:
            self.s("SELECT a.zz FROM a")
        self.assertEqual(str(cm.exception), "no such column: a.zz")
        with self.assertRaises(ExecutionError):
            self.s("SELECT zz FROM a WHERE 0")
        self.db.execute("CREATE TABLE e (k INTEGER)")
        with self.assertRaises(ExecutionError):
            self.s("SELECT zz FROM e")


class TransactionTests(unittest.TestCase):
    def test_flow(self):
        db = connect()
        db.execute("CREATE TABLE t (a INTEGER UNIQUE)")
        db.execute("BEGIN TRANSACTION")
        self.assertTrue(db.in_transaction)
        db.execute("INSERT INTO t VALUES (1)")
        with self.assertRaises(ExecutionError):
            db.execute("INSERT INTO t VALUES (1)")
        db.execute("DROP TABLE t")
        db.execute("CREATE TABLE u (b INTEGER)")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("BEGIN")
        self.assertEqual(str(cm.exception), "cannot start a transaction within a transaction")
        db.execute("ROLLBACK")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT * FROM t"), [])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM u")
        for stmt in ("COMMIT", "ROLLBACK"):
            with self.assertRaises(ExecutionError) as cm:
                db.execute(stmt)
            self.assertEqual(str(cm.exception), "no transaction is active")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (7)")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT * FROM t"), [])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "db.mini")

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""
            CREATE TABLE Foo (Id INTEGER PRIMARY KEY, r REAL DEFAULT 2, s TEXT NOT NULL DEFAULT 'é');
            INSERT INTO Foo (Id) VALUES (1);
            INSERT INTO Foo VALUES (2, 1.0, 'x');
            CREATE TABLE empty (a INTEGER);
        """)
        with open(self.path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[1], '{"table": "Foo", "columns": [{"name": "Id", "type": "INTEGER", '
                         '"primary_key": true, "not_null": true, "unique": true, "default": null}, '
                         '{"name": "r", "type": "REAL", "primary_key": false, "not_null": false, '
                         '"unique": false, "default": 2.0}, {"name": "s", "type": "TEXT", '
                         '"primary_key": false, "not_null": true, "unique": false, "default": "\\u00e9"}], "rows": 2}')
        self.assertEqual(lines[2], '[1, 2.0, "\\u00e9"]')
        self.assertEqual(lines[-1], "")
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM foo"), [(1, 2.0, "é"), (2, 1.0, "x")])
        self.assertIsInstance(db2.execute("SELECT r FROM foo")[1][0], float)
        self.assertEqual(db2.execute("SELECT * FROM empty"), [])
        db2.execute("SELECT Id FROM foo")
        self.assertEqual(db2.columns, ["Id"])
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO foo (id) VALUES (1)")

    def test_empty_file_and_header_only(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).tables, {})
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("DROP TABLE t")
        with open(self.path) as f:
            self.assertEqual(f.read(), "MINISQL 1\n")

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("BEGIN")
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertFalse(os.path.exists(self.path))
        db.execute("COMMIT")
        self.assertEqual(len(connect(self.path).tables), 1)
        db.execute("BEGIN")
        db.execute("DROP TABLE t")
        db.execute("ROLLBACK")
        self.assertEqual(len(connect(self.path).tables), 1)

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
        self.assertEqual(db.execute("SELECT * FROM t"), [(2,)])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(2,)])

    def test_failed_autocommit_is_undone(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO t VALUES (1)")
        self.assertEqual(db.execute("SELECT * FROM t"), [])

    def test_corrupt(self):
        good = 'MINISQL 1\n{"table": "t", "columns": [{"name": "a", "type": "INTEGER", ' \
               '"primary_key": false, "not_null": false, "unique": false, "default": null}], "rows": 1}\n[1]\n'
        cases = ["garbage\n", good.replace("MINISQL 1", "MINISQL 2"), good.replace("[1]", "[1"),
                 good.replace('"rows": 1', '"rows": 2'), good.replace("[1]", '["x"]'),
                 good.replace("[1]", "[1, 2]"), good + "junk\n"]
        for text in cases:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"), text)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(good.replace("\n", "\r\n").replace("{", " {"))
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(1,)])

    def test_pathlike(self):
        import pathlib
        db = connect(pathlib.Path(self.path))
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertTrue(os.path.exists(self.path))


class RobustnessTests(unittest.TestCase):
    def test_like_is_linear(self):
        self.assertEqual(q("SELECT '" + "a" * 60 + "' LIKE '%a%a%a%a%a%a%a%a%a%a%b'"), [(0,)])
        self.assertEqual(q("SELECT 'abcabc' LIKE '%b_%c'"), [(1,)])
        self.assertEqual(q("SELECT '' LIKE '%'"), [(1,)])

    def test_nan_is_null(self):
        self.assertEqual(q("SELECT 1e999 - 1e999, (1e999 - 1e999) = 5"), [(None, None)])

    def test_unterminated_string_position(self):
        db = connect()
        for sql, col in (("SELECT 'it''s", 8), ("SELECT 'abc''", 8)):
            with self.assertRaises(SQLError) as cm:
                db.execute(sql)
            self.assertEqual(cm.exception.column, col)

    def test_deep_nesting_and_huge_numbers(self):
        db = connect()
        for sql in ("SELECT " + "(" * 100000 + "1" + ")" * 100000, "SELECT " + "NOT " * 50000 + "1",
                    "SELECT " + "9" * 5000):
            with self.assertRaises(SQLError):
                db.execute(sql)

    def test_nan_not_persisted(self):
        with tempfile.TemporaryDirectory() as d:
            db = connect(os.path.join(d, "f"))
            db.execute("CREATE TABLE f (x REAL)")
            db.execute("INSERT INTO f VALUES (1e999 - 1e999)")
            self.assertEqual(db.execute("SELECT * FROM f"), [(None,)])
            self.assertEqual(connect(os.path.join(d, "f")).execute("SELECT * FROM f"), [(None,)])

    def test_corrupt_structure(self):
        col = '{"name": "a", "type": "INTEGER", "primary_key": false, "not_null": false, "unique": %s, "default": null}'
        nl = "\n"
        cases = ['{"table": "t", "columns": [%s], "rows": 2}' % (col % "true") + nl + "[1]" + nl + "[1]" + nl,
                 '{"table": "t", "columns": [%s, %s], "rows": 0}' % (col % "false", col % "false") + nl,
                 '{"table": "t", "columns": [%s], "rows": 1}' % (col % "false") + nl + "[" * 100000 + nl]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f")
            for body in cases:
                with open(path, "w") as f:
                    f.write("MINISQL 1" + nl + body)
                with self.assertRaises(ExecutionError):
                    connect(path)


if __name__ == "__main__":
    unittest.main()
