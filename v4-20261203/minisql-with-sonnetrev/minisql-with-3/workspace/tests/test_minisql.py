import os
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


def new_db(script=""):
    db = connect()
    if script:
        db.executescript(script)
    return db


class LexerParserTests(unittest.TestCase):
    def err(self, sql):
        with self.assertRaises(SQLError) as cm:
            new_db().execute(sql)
        return cm.exception

    def test_positions(self):
        e = self.err("SELECT 1 +\n  @")
        self.assertEqual((e.line, e.column), (2, 3))
        self.assertTrue(str(e).startswith("2:3: "))

    def test_lexical_error_beats_syntax_error(self):
        e = self.err("SELECT FROM FROM 'abc")
        self.assertEqual((e.line, e.column), (1, 18))

    def test_end_of_input_position_counts_comments(self):
        e = self.err("SELECT 1 +  -- c\n")
        self.assertEqual((e.line, e.column), (2, 1))

    def test_numbers(self):
        db = new_db()
        self.assertEqual(db.execute("SELECT 1., .5, 1e3, 2.5E-1, 1--2"), [(1.0, 0.5, 1000.0, 0.25, 1)])
        e = self.err("SELECT 12abc")
        self.assertEqual((e.line, e.column), (1, 8))

    def test_strings_and_comments(self):
        db = new_db()
        self.assertEqual(db.execute("SELECT 'it''s' /* x */ , 'a\nb'"), [("it's", "a\nb")])
        e = self.err("SELECT 1 /* open")
        self.assertEqual(e.column, 10)

    def test_reserved_word_not_identifier(self):
        self.err("CREATE TABLE key (a INTEGER)")

    def test_execute_trailing_tokens(self):
        e = self.err("SELECT 1; SELECT 2")
        self.assertEqual((e.line, e.column), (1, 11))
        self.assertEqual(self.err("  ;; ").column, 6)
        self.assertEqual(new_db().execute(";SELECT 1;;"), [(1,)])

    def test_script_parses_everything_first(self):
        db = new_db("CREATE TABLE t (a INTEGER)")
        with self.assertRaises(SQLError):
            db.executescript("INSERT INTO t VALUES (1); SELEC 1")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(0,)])

    def test_script_partial_application(self):
        db = new_db("CREATE TABLE t (a INTEGER UNIQUE)")
        with self.assertRaises(ExecutionError):
            db.executescript("INSERT INTO t VALUES (1); INSERT INTO t VALUES (1); INSERT INTO t VALUES (2)")
        self.assertEqual(db.execute("SELECT a FROM t"), [(1,)])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            new_db().execute(b"SELECT 1")
        with self.assertRaises(TypeError):
            new_db().executescript(None)

    def test_error_classes(self):
        self.assertTrue(issubclass(SQLError, ValueError))
        self.assertFalse(issubclass(ExecutionError, ValueError))


class ExpressionTests(unittest.TestCase):
    def q(self, expr):
        return new_db().execute("SELECT " + expr)[0][0]

    def test_arithmetic(self):
        self.assertEqual(self.q("7/2"), 3)
        self.assertEqual(self.q("-7/2"), -3)
        self.assertEqual(self.q("-7 % 3"), -1)
        self.assertEqual(self.q("7.5 % 2"), 1.5)
        self.assertIsNone(self.q("1/0"))
        self.assertIsNone(self.q("1 % 0.0"))
        self.assertEqual(self.q("1 + 2 * 3"), 7)
        self.assertEqual(self.q("-2 * 3"), -6)
        self.assertIsInstance(self.q("1 + 1.0"), float)
        self.assertEqual(self.q("2 * 99999999999999999999"), 199999999999999999998)

    def test_three_valued_logic(self):
        self.assertIsNone(self.q("NULL = NULL"))
        self.assertEqual(self.q("NULL IS NULL"), 1)
        self.assertEqual(self.q("0 AND NULL"), 0)
        self.assertIsNone(self.q("1 AND NULL"))
        self.assertEqual(self.q("1 OR NULL"), 1)
        self.assertIsNone(self.q("0 OR NULL"))
        self.assertIsNone(self.q("NOT NULL"))
        self.assertEqual(self.q("1 = 1.0"), 1)
        self.assertEqual(self.q("1 = 1 = 1"), 1)

    def test_no_short_circuit_and_type_errors(self):
        for bad in ("0 AND 'a' < 1", "'a' + 1", "1 || 2", "NOT 'a'", "1 = 'a'", "ABS('x')", "'a' LIKE 1"):
            with self.assertRaises(ExecutionError, msg=bad):
                self.q(bad)

    def test_in_between_like(self):
        self.assertEqual(self.q("2 IN (1, 2, NULL)"), 1)
        self.assertIsNone(self.q("3 IN (1, 2, NULL)"))
        self.assertEqual(self.q("3 IN (1, 2)"), 0)
        self.assertIsNone(self.q("3 NOT IN (1, NULL)"))
        self.assertEqual(self.q("3 NOT IN (1, 2)"), 1)
        self.assertEqual(self.q("5 BETWEEN 1 AND 10"), 1)
        self.assertEqual(self.q("5 NOT BETWEEN 1 AND 3"), 1)
        self.assertEqual(self.q("'abc' LIKE 'a_c'"), 1)
        self.assertEqual(self.q("'a\nb' LIKE 'a%'"), 1)
        self.assertEqual(self.q("'ABC' LIKE 'abc'"), 0)
        self.assertEqual(self.q("'a.c' LIKE 'a.c'"), 1)
        self.assertEqual(self.q("'abc' LIKE 'a' || '%'"), 1)

    def test_like_is_fast_and_correct(self):
        import time
        t = time.time()
        self.assertEqual(self.q("'" + "a" * 200 + "' LIKE '" + "%a" * 30 + "%b'"), 0)
        self.assertLess(time.time() - t, 1)
        self.assertEqual(self.q("'abcabc' LIKE '%c_b%'"), 1)
        self.assertEqual(self.q("'' LIKE '%%'"), 1)
        self.assertEqual(self.q("'ab' LIKE 'a'"), 0)

    def test_deep_nesting_is_an_sql_error(self):
        with self.assertRaises(SQLError):
            new_db().execute("SELECT " + "(" * 5000 + "1" + ")" * 5000)

    def test_long_operator_chain(self):
        self.assertEqual(self.q("+".join(["1"] * 3000)), 3000)

    def test_functions(self):
        self.assertEqual(self.q("UPPER('aé')"), "Aé")
        self.assertEqual(self.q("lower('ABC')"), "abc")
        self.assertEqual(self.q("LENGTH('héllo')"), 5)
        self.assertEqual(self.q("ABS(-3)"), 3)
        self.assertEqual(self.q("TYPEOF(1.5)"), "real")
        self.assertEqual(self.q("TYPEOF(NULL)"), "null")
        self.assertEqual(self.q("COALESCE(NULL, NULL, 3)"), 3)
        self.assertIsNone(self.q("UPPER(NULL)"))
        with self.assertRaises(ExecutionError) as cm:
            self.q("UPPER(1, 2)")
        self.assertEqual(str(cm.exception), "wrong number of arguments to UPPER")
        with self.assertRaises(ExecutionError) as cm:
            self.q("nofn(1)")
        self.assertEqual(str(cm.exception), "no such function: nofn")


class TableTests(unittest.TestCase):
    def fails(self, db, sql, message=None):
        with self.assertRaises(ExecutionError) as cm:
            db.execute(sql)
        if message is not None:
            self.assertEqual(str(cm.exception), message)

    def test_ddl_errors(self):
        db = new_db("CREATE TABLE T (A INTEGER)")
        self.fails(db, "CREATE TABLE t (a INTEGER)", "table already exists: t")
        db.execute("CREATE TABLE IF NOT EXISTS t (a INTEGER)")
        self.fails(db, "CREATE TABLE u (a INTEGER, A TEXT)", "duplicate column name: A")
        self.fails(db, "CREATE TABLE u (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)",
                   "multiple primary keys for table u")
        self.fails(db, "CREATE TABLE u (a INTEGER DEFAULT 'x')",
                   "type mismatch for column a: expected INTEGER, got TEXT")
        self.fails(db, "DROP TABLE nope", "no such table: nope")
        db.execute("DROP TABLE IF EXISTS nope")
        db.execute("DROP TABLE t")
        self.fails(db, "SELECT * FROM t", "no such table: t")

    def test_storage_rules(self):
        db = new_db("CREATE TABLE t (Id INTEGER PRIMARY KEY, r REAL, s TEXT NOT NULL DEFAULT 'd', u INTEGER UNIQUE)")
        db.execute("INSERT INTO t (id, r, u) VALUES (1, 2, NULL), (2, 2.5, NULL)")
        self.assertEqual(db.execute("SELECT * FROM t"), [(1, 2.0, "d", None), (2, 2.5, "d", None)])
        self.assertIsInstance(db.execute("SELECT r FROM t")[0][0], float)
        self.fails(db, "INSERT INTO t (id) VALUES (1)", "UNIQUE constraint failed: t.Id")
        self.fails(db, "INSERT INTO t (id) VALUES (NULL)", "NOT NULL constraint failed: t.Id")
        self.fails(db, "INSERT INTO t (id) VALUES (3.0)",
                   "type mismatch for column Id: expected INTEGER, got REAL")
        self.fails(db, "INSERT INTO t (id, s) VALUES (3, NULL)", "NOT NULL constraint failed: t.s")
        self.fails(db, "INSERT INTO t VALUES (3)", "expected 4 values, got 1")
        self.fails(db, "INSERT INTO t (zz) VALUES (3)", "no such column: zz")
        self.fails(db, "INSERT INTO t (id, ID) VALUES (3, 3)", "duplicate column name: ID")
        db.execute("INSERT INTO t (id, u) VALUES (3, 5)")
        self.fails(db, "INSERT INTO t (id, u) VALUES (4, 5)", "UNIQUE constraint failed: t.u")
        self.fails(db, "INSERT INTO t (id, u) VALUES (4, 6), (4, 7)", "UNIQUE constraint failed: t.Id")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(3,)])

    def test_unique_text_case_sensitive(self):
        db = new_db("CREATE TABLE t (s TEXT UNIQUE); INSERT INTO t VALUES ('a'), ('A'), (NULL), (NULL)")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(4,)])

    def test_update(self):
        db = new_db("CREATE TABLE t (id INTEGER UNIQUE, a INTEGER, b INTEGER);"
                    "INSERT INTO t VALUES (1, 1, 2), (2, 3, 4), (3, 5, 6)")
        db.execute("UPDATE t SET id = id + 1")
        self.assertEqual(db.execute("SELECT id FROM t"), [(2,), (3,), (4,)])
        db.execute("UPDATE t SET a = b, b = a WHERE id > 2")
        self.assertEqual(db.execute("SELECT a, b FROM t"), [(1, 2), (4, 3), (6, 5)])
        self.fails(db, "UPDATE t SET id = 1")
        self.fails(db, "UPDATE t SET a = 'x'")
        self.fails(db, "UPDATE t SET zz = 1", "no such column: zz")
        self.fails(db, "UPDATE t SET a = 1, A = 2", "duplicate column name: A")
        self.assertEqual(db.execute("SELECT id FROM t"), [(2,), (3,), (4,)])

    def test_delete_and_where_semantics(self):
        db = new_db("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (0), (1), (NULL), (2)")
        self.assertEqual(db.execute("SELECT a FROM t WHERE a"), [(1,), (2,)])
        self.fails(db, "SELECT a FROM t WHERE 'x'")
        db.execute("DELETE FROM t WHERE a > 0")
        self.assertEqual(db.execute("SELECT a FROM t"), [(0,), (None,)])
        db.execute("DELETE FROM t")
        self.assertEqual(db.execute("SELECT a FROM t"), [])


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db(
            "CREATE TABLE a (id INTEGER, name TEXT, g TEXT);"
            "CREATE TABLE b (aid INTEGER, v INTEGER);"
            "INSERT INTO a VALUES (1, 'x', 'p'), (2, 'y', 'q'), (3, 'z', 'p'), (4, 'w', NULL);"
            "INSERT INTO b VALUES (1, 10), (1, 20), (3, 30)")

    def test_joins(self):
        r = self.db.execute("SELECT a.id, v FROM a JOIN b ON a.id = aid")
        self.assertEqual(r, [(1, 10), (1, 20), (3, 30)])
        r = self.db.execute("SELECT id, v FROM a LEFT OUTER JOIN b ON id = aid WHERE id > 1")
        self.assertEqual(r, [(2, None), (3, 30), (4, None)])
        r = self.db.execute("SELECT x.id FROM a AS x INNER JOIN a y ON x.id = y.id + 1")
        self.assertEqual(r, [(2,), (3,), (4,)])

    def test_name_resolution_errors(self):
        for sql, msg in [
            ("SELECT nope FROM a", "no such column: nope"),
            ("SELECT a.nope FROM a", "no such column: a.nope"),
            ("SELECT id FROM a JOIN a ON 1", None),
            ("SELECT a.id FROM a x", "no such column: a.id"),
            ("SELECT * FROM nope", "no such table: nope"),
        ]:
            with self.assertRaises(ExecutionError, msg=sql) as cm:
                self.db.execute(sql)
            if msg:
                self.assertEqual(str(cm.exception), msg)
        db = new_db("CREATE TABLE a (id INTEGER); CREATE TABLE b (id INTEGER)")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("SELECT id FROM a JOIN b ON 1")
        self.assertEqual(str(cm.exception), "ambiguous column name: id")

    def test_column_names(self):
        self.db.execute("SELECT NAME, count(*), id +  1 AS q, id/**/+ 2, 1 FROM a GROUP BY name, id")
        self.assertEqual(self.db.columns, ["name", "count(*)", "q", "id/**/+ 2", "1"])
        self.db.execute("SELECT b.*, a.id FROM a JOIN b ON 1 LIMIT 1")
        self.assertEqual(self.db.columns, ["aid", "v", "id"])
        before = list(self.db.columns)
        with self.assertRaises(ExecutionError):
            self.db.execute("SELECT zz FROM a")
        self.db.execute("DELETE FROM b")
        self.assertEqual(self.db.columns, before)

    def test_aggregates(self):
        db = self.db
        self.assertEqual(db.execute("SELECT COUNT(*), COUNT(g), SUM(id), AVG(id), MIN(name), MAX(id) FROM a"),
                         [(4, 3, 10, 2.5, "w", 4)])
        self.assertEqual(db.execute("SELECT COUNT(*), SUM(id), MIN(id) FROM a WHERE id > 99"), [(0, None, None)])
        self.assertEqual(db.execute("SELECT g, COUNT(*) FROM a GROUP BY g"), [("p", 2), ("q", 1), (None, 1)])
        self.assertEqual(db.execute("SELECT g FROM a GROUP BY g HAVING COUNT(*) > 1"), [("p",)])
        self.assertEqual(db.execute("SELECT g FROM a WHERE id > 99 GROUP BY g"), [])
        self.assertEqual(db.execute("SELECT SUM(v + 0.5) FROM b"), [(61.5,)])
        self.assertIsInstance(db.execute("SELECT SUM(v) FROM b")[0][0], int)
        for bad in ("SELECT id, COUNT(*) FROM a", "SELECT COUNT(COUNT(*)) FROM a",
                    "SELECT id FROM a WHERE COUNT(*) > 1", "SELECT SUM(*) FROM a",
                    "SELECT MAX(id, 1) FROM a", "SELECT MIN(id + name) FROM a",
                    "SELECT id FROM a GROUP BY name", "SELECT 1 FROM a HAVING id > 1"):
            with self.assertRaises(ExecutionError, msg=bad):
                db.execute(bad)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM a ORDER BY COUNT(*)"), [(4,)])

    def test_group_one_and_one_float(self):
        db = new_db("CREATE TABLE t (x REAL); INSERT INTO t VALUES (1), (1.0), (NULL), (NULL)")
        self.assertEqual(db.execute("SELECT x, COUNT(*) FROM t GROUP BY x"), [(1.0, 2), (None, 2)])

    def test_distinct_order_limit(self):
        db = self.db
        self.assertEqual(db.execute("SELECT DISTINCT g FROM a"), [("p",), ("q",), (None,)])
        self.assertEqual(db.execute("SELECT g FROM a ORDER BY g"), [(None,), ("p",), ("p",), ("q",)])
        self.assertEqual(db.execute("SELECT g, id FROM a ORDER BY g DESC, id DESC"),
                         [("q", 2), ("p", 3), ("p", 1), (None, 4)])
        self.assertEqual(db.execute("SELECT id AS k FROM a ORDER BY k DESC LIMIT 2 OFFSET 1"), [(3,), (2,)])
        self.assertEqual(db.execute("SELECT name, id FROM a ORDER BY 2 DESC LIMIT 1"), [("w", 4)])
        self.assertEqual(db.execute("SELECT id FROM a ORDER BY name"), [(4,), (1,), (2,), (3,)])
        self.assertEqual(db.execute("SELECT g FROM a ORDER BY 1 DESC, id"), [("q",), ("p",), ("p",), (None,)])
        with self.assertRaises(ExecutionError) as cm:
            db.execute("SELECT id FROM a ORDER BY 2")
        self.assertEqual(str(cm.exception), "ORDER BY position 2 out of range")
        with self.assertRaises(ExecutionError):
            db.execute("SELECT id FROM a ORDER BY nosuch")
        self.assertEqual(db.execute("SELECT 1 LIMIT 0"), [])

    def test_order_by_mixed_types(self):
        with self.assertRaises(ExecutionError):
            self.db.execute("SELECT id FROM a ORDER BY COALESCE(g, 1)")

    def test_from_less_and_star(self):
        self.assertEqual(new_db().execute("SELECT 1 + 1 AS two"), [(2,)])
        with self.assertRaises(ExecutionError):
            new_db().execute("SELECT *")


class TransactionTests(unittest.TestCase):
    def test_rollback_restores_schema(self):
        db = new_db("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES (1)")
        db.execute("BEGIN TRANSACTION")
        self.assertTrue(db.in_transaction)
        db.executescript("DROP TABLE t; CREATE TABLE u (b TEXT)")
        db.execute("ROLLBACK")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT a FROM t"), [(1,)])
        with self.assertRaises(ExecutionError):
            db.execute("SELECT * FROM u")

    def test_errors_and_failed_statement(self):
        db = new_db("CREATE TABLE t (a INTEGER UNIQUE)")
        for sql, msg in [("COMMIT", "no transaction is active"), ("ROLLBACK", "no transaction is active")]:
            with self.assertRaises(ExecutionError) as cm:
                db.execute(sql)
            self.assertEqual(str(cm.exception), msg)
        db.execute("BEGIN")
        with self.assertRaises(ExecutionError) as cm:
            db.execute("BEGIN")
        self.assertEqual(str(cm.exception), "cannot start a transaction within a transaction")
        db.execute("INSERT INTO t VALUES (1)")
        with self.assertRaises(ExecutionError):
            db.execute("INSERT INTO t VALUES (2), (1)")
        self.assertTrue(db.in_transaction)
        db.execute("COMMIT")
        self.assertEqual(db.execute("SELECT a FROM t"), [(1,)])

    def test_close_rolls_back(self):
        db = new_db("CREATE TABLE t (a INTEGER)")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        db.close()
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM t"), [(0,)])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "db.mini")

    def read_bytes(self):
        with open(self.path, "rb") as f:
            return f.read()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript(
            "CREATE TABLE T (Id INTEGER PRIMARY KEY, r REAL DEFAULT 1, s TEXT DEFAULT 'é' UNIQUE);"
            "INSERT INTO T (id, r, s) VALUES (1, 1.0, 'ü'), (2, 2, NULL);"
            "CREATE TABLE e (x INTEGER)")
        with open(self.path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        self.assertTrue(lines[1].startswith('{"table": "T", "columns": [{"name": "Id", "type": "INTEGER"'))
        self.assertTrue(lines[1].endswith('"rows": 2}'))
        self.assertEqual(lines[2], '[1, 1.0, "\\u00fc"]')
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t"), [(1, 1.0, "ü"), (2, 2.0, None)])
        self.assertEqual(db2.columns, ["Id", "r", "s"])
        self.assertIsInstance(db2.execute("SELECT r FROM t")[0][0], float)
        db2.execute("INSERT INTO t (id) VALUES (3)")
        self.assertEqual(db2.execute("SELECT r, s FROM t WHERE id = 3"), [(1.0, "é")])
        self.assertEqual(connect(self.path).execute("SELECT COUNT(*) FROM T"), [(3,)])
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO t (id) VALUES (1)")

    def test_empty_file_and_corruption(self):
        with open(self.path, "w"):
            pass
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])
        for content in ("NOPE\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table": "t", "columns": [], "rows": 2}\n[]\n'):
            with open(self.path, "w") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))

    def test_transaction_writes_only_on_commit(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        size = os.path.getsize(self.path)
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        self.assertEqual(os.path.getsize(self.path), size)
        db.execute("COMMIT")
        self.assertGreater(os.path.getsize(self.path), size)

    def test_failed_write_undoes_statement(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        before = self.read_bytes()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO t VALUES (1)")
            db.execute("BEGIN")
            db.execute("INSERT INTO t VALUES (2)")
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
        self.assertTrue(db.in_transaction)
        self.assertEqual(self.read_bytes(), before)
        self.assertEqual(os.listdir(self.dir.name), ["db.mini"])
        self.assertEqual(db.execute("SELECT a FROM t"), [(2,)])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT a FROM t"), [(2,)])

    def test_pathlike(self):
        import pathlib
        db = connect(pathlib.Path(self.path))
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertTrue(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
