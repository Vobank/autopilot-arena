import os
import tempfile
import unittest
from unittest import mock

import minisql
from minisql import ExecutionError, SQLError, connect


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def q(self, sql):
        return self.db.execute(sql)

    def err(self, sql, msg=None, cls=ExecutionError):
        with self.assertRaises(cls) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)
        return cm.exception

    def pos(self, sql, line, col, script=False):
        with self.assertRaises(SQLError) as cm:
            (self.db.executescript if script else self.db.execute)(sql)
        self.assertEqual((cm.exception.line, cm.exception.column), (line, col), str(cm.exception))
        self.assertTrue(str(cm.exception).startswith(f"{line}:{col}: "))


class TestLexerParser(Base):
    def test_numbers_and_comments(self):
        self.assertEqual(self.q("SELECT 1--2"), [(1,)])
        self.assertEqual(self.q("SELECT 1., .5, 1e3, 2.5E-1 /* c */"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(self.q("select 12345678901234567890123 * 10"), [(123456789012345678901230,)])

    def test_lex_errors(self):
        self.pos("SELECT 1a", 1, 8)
        self.pos("SELECT 1\n  @", 2, 3)
        self.pos("SELECT 'abc", 1, 8)
        self.pos("SELECT 1 /* x", 1, 10)
        self.pos("SELECT\n  'a\nb", 2, 3)
        self.pos("SELEC 1 @", 1, 9)  # lexical error beats syntax error

    def test_syntax_errors(self):
        self.pos("", 1, 1)
        self.pos("-- hi\n", 2, 1)
        self.pos("SELECT 1 2", 1, 10)
        self.pos("SELECT", 1, 7)
        self.pos("SELECT 1;;", 1, 10)
        self.pos("SELECT 1 LIMIT 1 OFFSET", 1, 24)
        self.pos("SELECT select", 1, 8)
        self.pos("SELECT 1 OFFSET 2", 1, 10)
        self.assertTrue(issubclass(SQLError, ValueError))
        self.assertFalse(issubclass(ExecutionError, ValueError))

    def test_strings(self):
        self.assertEqual(self.q("SELECT 'it''s', 'a\nb'"), [("it's", "a\nb")])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.db.execute(5)
        with self.assertRaises(TypeError):
            self.db.executescript(None)

    def test_script_parses_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("CREATE TABLE t(a INTEGER); SELECT FROM")
        self.err("SELECT * FROM t", "no such table: t")
        self.pos("CREATE TABLE t(a INTEGER);\n\nSELECT FROM", 3, 8, script=True)
        self.assertEqual(self.db.executescript(";;"), [])
        self.assertEqual(self.db.executescript("SELECT 1; SELECT 2;"), [(2,)])
        self.pos("SELECT 1 SELECT 2", 1, 10, script=True)


class TestExpressions(Base):
    def test_arith(self):
        self.assertEqual(self.q("SELECT 7/2, -7/2, 7/-2, -7%3, 7%-3, 7.5%2, 1/0, 1%0.0, 2*3.0"),
                         [(3, -3, -3, -1, 1, 1.5, None, None, 6.0)])
        self.assertEqual(self.q("SELECT -(-3), +4, 1+2*3, (1+2)*3, 'a'||'b'||'c'"), [(3, 4, 7, 9, "abc")])

    def test_logic(self):
        self.assertEqual(self.q("SELECT 1=1, NULL=NULL, 0 AND NULL, 1 AND NULL, 1 OR NULL, 0 OR NULL, NOT NULL, NOT 5"),
                         [(1, None, 0, None, 1, None, None, 0)])
        self.assertEqual(self.q("SELECT NULL IS NULL, 1 IS NOT NULL, 1 = 1.0, 'a' < 'b', 1 = 2 = 0"),
                         [(1, 1, 1, 1, 1)])
        self.err("SELECT 0 AND 'a' < 1")
        self.err("SELECT 1 < 'a'")
        self.err("SELECT 'a' + 1")
        self.err("SELECT 1 || 2")
        self.err("SELECT NOT 'a'")
        self.err("SELECT 1 FROM (SELECT 1)", cls=SQLError)

    def test_in_between_like(self):
        self.assertEqual(self.q("SELECT 2 IN (1,2), 3 IN (1,NULL), 3 NOT IN (1,2), NULL IN (1), 3 NOT IN (1,NULL)"),
                         [(1, None, 1, None, None)])
        self.err("SELECT 1 IN (1, 'a')")
        self.assertEqual(self.q("SELECT 2 BETWEEN 1 AND 3, 5 NOT BETWEEN 1 AND 3, NULL BETWEEN 1 AND 2, 1 BETWEEN 0 AND 1+1"),
                         [(1, 1, None, 1)])
        self.assertEqual(self.q("SELECT 'abc' LIKE 'a%', 'abc' LIKE 'a_', 'a\nb' LIKE 'a%', 'ABC' LIKE 'abc', 'abc' NOT LIKE 'x', 'a.c' LIKE 'a.c', NULL LIKE 'a'"),
                         [(1, 0, 1, 0, 1, 1, None)])
        self.err("SELECT 1 LIKE 'a'")

    def test_functions(self):
        self.assertEqual(self.q("SELECT UPPER('aé'), lower('ABÉ'), LENGTH('héé'), ABS(-3), ABS(-2.5), TYPEOF(1), TYPEOF(1.0), TYPEOF('a'), TYPEOF(NULL), COALESCE(NULL, NULL, 3), UPPER(NULL)"),
                         [("Aé", "abÉ", 3, 3, 2.5, "integer", "real", "text", "null", 3, None)])
        self.err("SELECT UPPER()", "wrong number of arguments to UPPER")
        self.err("SELECT upper(1, 2)", "wrong number of arguments to UPPER")
        self.err("SELECT nope(1)", "no such function: nope")
        self.err("SELECT UPPER(1)")
        self.err("SELECT SUM(*)", "wrong number of arguments to SUM")
        self.err("SELECT COUNT(1, 2)", "wrong number of arguments to COUNT")
        self.err("SELECT COUNT(COUNT(*))", "misuse of aggregate function COUNT")

    def test_columns_names(self):
        self.q("CREATE TABLE T (Id INTEGER, Name TEXT)")
        self.q("SELECT ID, name AS n, id +  1, upper(/* c */ name) FROM t")
        self.assertEqual(self.db.columns, ["Id", "n", "id +  1", "upper(/* c */ name)"])
        self.q("SELECT count(*) FROM t")
        self.assertEqual(self.db.columns, ["count(*)"])
        self.q("SELECT * FROM t")
        self.assertEqual(self.db.columns, ["Id", "Name"])
        self.err("SELECT nope FROM t")
        self.assertEqual(self.db.columns, ["Id", "Name"])


class TestTables(Base):
    def setUp(self):
        super().setUp()
        self.q("CREATE TABLE Users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL DEFAULT 1, tag TEXT UNIQUE)")

    def test_ddl_errors(self):
        self.err("CREATE TABLE USERS (a INTEGER)", "table already exists: USERS")
        self.q("CREATE TABLE IF NOT EXISTS users (a INTEGER)")
        self.err("CREATE TABLE x (a INTEGER, A TEXT)", "duplicate column name: A")
        self.err("CREATE TABLE x (a INTEGER PRIMARY KEY, b INTEGER PRIMARY KEY)", "multiple primary keys for table x")
        self.err("CREATE TABLE x (a INTEGER DEFAULT 1.5)",
                 "type mismatch for column a: expected INTEGER, got REAL")
        self.q("CREATE TABLE y (a REAL DEFAULT -2, b TEXT DEFAULT NULL)")
        self.assertEqual(self.q("INSERT INTO y (b) VALUES ('z')"), [])
        self.assertEqual(self.q("SELECT * FROM y"), [(-2.0, "z")])
        self.assertIsInstance(self.q("SELECT a FROM y")[0][0], float)
        self.q("DROP TABLE IF EXISTS nope")
        self.err("DROP TABLE nope", "no such table: nope")
        self.q("DROP TABLE y")
        self.err("SELECT * FROM y", "no such table: y")

    def test_insert_rules(self):
        self.q("INSERT INTO users (id, name) VALUES (1, 'a'), (2, 'b')")
        self.assertEqual(self.q("SELECT * FROM users"), [(1, "a", 1.0, None), (2, "b", 1.0, None)])
        self.err("INSERT INTO users VALUES (3, 'c')", "expected 4 values, got 2")
        self.err("INSERT INTO users (id, nope) VALUES (3, 'c')", "no such column: nope")
        self.err("INSERT INTO users (id, ID) VALUES (3, 'c')", "duplicate column name: ID")
        self.err("INSERT INTO users (id, name) VALUES (3, 4)",
                 "type mismatch for column name: expected TEXT, got INTEGER")
        self.err("INSERT INTO users (id, name) VALUES (3.0, 'c')",
                 "type mismatch for column id: expected INTEGER, got REAL")
        self.err("INSERT INTO users (id) VALUES (3)", "NOT NULL constraint failed: Users.name")
        self.err("INSERT INTO users (id, name) VALUES (NULL, 'x')", "NOT NULL constraint failed: Users.id")
        self.err("INSERT INTO users (id, name) VALUES (1, 'x')", "UNIQUE constraint failed: Users.id")
        self.err("INSERT INTO users (id, name) VALUES (5, 'x'), (5, 'y')", "UNIQUE constraint failed: Users.id")
        self.err("INSERT INTO users (id, name) VALUES (6, 'x'), (7, nope(1))", "no such function: nope")
        self.err("INSERT INTO users (id, name) VALUES (id, 'x')", "no such column: id")
        self.assertEqual(len(self.q("SELECT * FROM users")), 2)  # atomic
        self.q("INSERT INTO users (id, name, tag) VALUES (3, 'x', NULL), (4, 'y', NULL), (5, 'z', 'T'), (6, 'w', 't')")
        self.err("INSERT INTO users (id, name, tag) VALUES (7, 'q', 't')", "UNIQUE constraint failed: Users.tag")

    def test_unique_int_float(self):
        self.q("CREATE TABLE r (v REAL UNIQUE)")
        self.q("INSERT INTO r VALUES (1)")
        self.err("INSERT INTO r VALUES (1.0)", "UNIQUE constraint failed: r.v")

    def test_update(self):
        self.q("CREATE TABLE n (id INTEGER UNIQUE, a INTEGER, b INTEGER)")
        self.q("INSERT INTO n VALUES (1,1,2),(2,3,4),(3,5,6)")
        self.q("UPDATE n SET id = id + 1")
        self.q("UPDATE n SET a = b, b = a WHERE id > 2")
        self.assertEqual(self.q("SELECT * FROM n"), [(2, 1, 2), (3, 4, 3), (4, 6, 5)])
        self.err("UPDATE n SET id = 1", "UNIQUE constraint failed: n.id")
        self.err("UPDATE n SET a = 'x'", "type mismatch for column a: expected INTEGER, got TEXT")
        self.err("UPDATE n SET zz = 1", "no such column: zz")
        self.err("UPDATE n SET a = 1, A = 2", "duplicate column name: A")
        self.assertEqual(self.q("SELECT id FROM n"), [(2,), (3,), (4,)])
        self.err("UPDATE n SET a = 1 WHERE 'x'")
        self.q("DELETE FROM n WHERE a > 3")
        self.assertEqual(self.q("SELECT id FROM n"), [(2,)])
        self.q("DELETE FROM n")
        self.assertEqual(self.q("SELECT id FROM n"), [])


class TestSelect(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE a (id INTEGER, g TEXT, v INTEGER);
            CREATE TABLE b (id INTEGER, w TEXT);
            INSERT INTO a VALUES (1,'x',10),(2,'y',NULL),(3,'x',30),(4,NULL,5),(5,'y',7);
            INSERT INTO b VALUES (1,'one'),(1,'uno'),(3,'three');
        """)

    def test_joins(self):
        self.assertEqual(self.q("SELECT a.id, w FROM a JOIN b ON a.id = b.id"),
                         [(1, "one"), (1, "uno"), (3, "three")])
        self.assertEqual(self.q("SELECT a.id, w FROM a LEFT OUTER JOIN b ON a.id = b.id WHERE a.id < 3"),
                         [(1, "one"), (1, "uno"), (2, None)])
        self.assertEqual(self.q("SELECT x.id, y.id FROM a x INNER JOIN a AS y ON y.id = x.id + 1 LIMIT 2"),
                         [(1, 2), (2, 3)])
        self.err("SELECT id FROM a JOIN b ON a.id = b.id", "ambiguous column name: id")
        self.err("SELECT a.id FROM a x", "no such column: a.id")
        self.err("SELECT * FROM a JOIN a ON 1")
        self.err("SELECT * FROM a JOIN b ON c.id = 1", "no such column: c.id")
        self.err("SELECT * FROM a JOIN b ON w = 1 JOIN b c ON 1")  # ambiguous/dup
        self.assertEqual(self.q("SELECT b.* FROM a JOIN b ON a.id=b.id LIMIT 1"), [(1, "one")])
        self.assertEqual(self.db.columns, ["id", "w"])

    def test_aggregates(self):
        self.assertEqual(self.q("SELECT COUNT(*), COUNT(v), SUM(v), AVG(v), MIN(g), MAX(v) FROM a"),
                         [(5, 4, 52, 13.0, "x", 30)])
        self.assertEqual(self.q("SELECT COUNT(*), SUM(v), MIN(v) FROM a WHERE id > 99"), [(0, None, None)])
        self.assertEqual(self.q("SELECT g, COUNT(*) FROM a WHERE id > 99 GROUP BY g"), [])
        self.assertEqual(self.q("SELECT g, COUNT(*) c, SUM(v) FROM a GROUP BY g ORDER BY g DESC"),
                         [("y", 2, 7), ("x", 2, 40), (None, 1, 5)])
        self.assertEqual(self.q("SELECT g FROM a GROUP BY g HAVING COUNT(*) > 1 ORDER BY COUNT(*), g"),
                         [("x",), ("y",)])
        self.assertEqual(self.q("SELECT SUM(v + 0.5) FROM a"), [(54.0,)])
        self.err("SELECT id, COUNT(*) FROM a")
        self.err("SELECT g, id FROM a GROUP BY g")
        self.err("SELECT * FROM a WHERE COUNT(*) > 1", "misuse of aggregate function COUNT")
        self.err("SELECT SUM(g) FROM a")
        self.err("SELECT MIN(id + g) FROM a")
        self.assertEqual(self.q("SELECT COUNT(*) FROM a HAVING COUNT(*) > 99"), [])

    def test_order_limit_distinct(self):
        self.assertEqual(self.q("SELECT id FROM a ORDER BY v"), [(2,), (4,), (5,), (1,), (3,)])
        self.assertEqual(self.q("SELECT id FROM a ORDER BY v DESC"), [(3,), (1,), (5,), (4,), (2,)])
        self.assertEqual(self.q("SELECT g, id FROM a ORDER BY g DESC, id DESC"),
                         [("y", 5), ("y", 2), ("x", 3), ("x", 1), (None, 4)])
        self.assertEqual(self.q("SELECT id AS k FROM a ORDER BY k DESC LIMIT 2 OFFSET 1"), [(4,), (3,)])
        self.assertEqual(self.q("SELECT id FROM a ORDER BY 1 DESC LIMIT 1"), [(5,)])
        self.assertEqual(self.q("SELECT DISTINCT g FROM a"), [("x",), ("y",), (None,)])
        self.assertEqual(self.q("SELECT id FROM a ORDER BY id LIMIT 0"), [])
        self.err("SELECT id FROM a ORDER BY 2", "ORDER BY position 2 out of range")
        self.err("SELECT id FROM a ORDER BY 0", "ORDER BY position 0 out of range")
        self.err("SELECT id FROM a ORDER BY g || 'x' + 1")
        self.assertEqual(self.q("SELECT 1 + 1"), [(2,)])
        self.assertEqual(self.q("SELECT id FROM a WHERE v"), [(1,), (3,), (4,), (5,)])

    def test_mixed_order_key(self):
        self.db.execute("CREATE TABLE m (x INTEGER)")
        self.db.execute("INSERT INTO m VALUES (1),(2)")
        self.err("SELECT id FROM a ORDER BY id, g + 1")


class TestTransactions(Base):
    def test_basic(self):
        self.q("CREATE TABLE t (a INTEGER)")
        self.q("BEGIN")
        self.assertTrue(self.db.in_transaction)
        self.err("BEGIN TRANSACTION", "cannot start a transaction within a transaction")
        self.q("INSERT INTO t VALUES (1)")
        self.err("INSERT INTO t VALUES ('x')")
        self.assertTrue(self.db.in_transaction)
        self.q("CREATE TABLE u (b TEXT)")
        self.q("DROP TABLE t")
        self.q("ROLLBACK")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("SELECT * FROM t"), [])
        self.err("SELECT * FROM u")
        self.err("COMMIT", "no transaction is active")
        self.err("ROLLBACK", "no transaction is active")
        self.q("BEGIN")
        self.q("INSERT INTO t VALUES (2)")
        self.q("COMMIT TRANSACTION")
        self.assertEqual(self.q("SELECT * FROM t"), [(2,)])

    def test_close_rolls_back(self):
        self.q("CREATE TABLE t (a INTEGER)")
        self.q("BEGIN")
        self.q("INSERT INTO t VALUES (1)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("SELECT * FROM t"), [])


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "db.txt")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.execute("CREATE TABLE T (Id INTEGER PRIMARY KEY, r REAL DEFAULT 1, s TEXT UNIQUE NOT NULL DEFAULT 'é')")
        db.execute("INSERT INTO T (Id, r, s) VALUES (1, 1, 'a'), (2, 2.5, 'ü')")
        with open(self.path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        self.assertIn('"table": "T"', lines[1])
        self.assertEqual(lines[2], '[1, 1.0, "a"]')
        self.assertEqual(lines[3], '[2, 2.5, "\\u00fc"]')
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t"), [(1, 1.0, "a"), (2, 2.5, "ü")])
        self.assertIsInstance(db2.execute("SELECT r FROM t")[0][0], float)
        db2.execute("INSERT INTO t (Id, s) VALUES (3, 'z')")
        self.assertEqual(db2.execute("SELECT r FROM t WHERE id = 3"), [(1.0,)])
        self.assertEqual(db2.execute("SELECT Id FROM T"), [(1,), (2,), (3,)])
        self.assertEqual(db2.columns, ["Id"])
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO t VALUES (3, 1, 'q')")

    def test_transaction_writes_on_commit_only(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(1,)])

    def test_empty_file_and_corrupt(self):
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("SELECT 1"), [(1,)])
        for bad in ["NOPE\n", "MINISQL 1\n{bad\n",
                    'MINISQL 1\n{"table": "t", "columns": [], "rows": 2}\n[]\n',
                    'MINISQL 1\n{"table": "t", "columns": [{"name":"a","type":"INTEGER","primary_key":false,"not_null":false,"unique":false,"default":null}], "rows": 1}\n[1, 2]\n']:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(bad)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))

    def test_failed_write_undoes_statement(self):
        db = connect(self.path)
        db.execute("CREATE TABLE t (a INTEGER)")
        with open(self.path, "rb") as f:
            before = f.read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO t VALUES (1)")
            db.execute("BEGIN")
            db.execute("INSERT INTO t VALUES (2)")
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
            self.assertTrue(db.in_transaction)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.listdir(self.tmp.name), ["db.txt"])
        self.assertEqual(db.execute("SELECT * FROM t"), [(2,)])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM t"), [(2,)])

    def test_pathlike(self):
        import pathlib
        db = connect(pathlib.Path(self.path))
        db.execute("CREATE TABLE t (a INTEGER)")
        self.assertTrue(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()


class TestHostileInput(Base):
    def test_like_is_linear(self):
        self.assertEqual(self.q("SELECT '" + "a" * 60 + "' LIKE '" + "%a" * 10 + "%b'"), [(0,)])
        self.assertEqual(self.q("SELECT 'abcabc' LIKE '%b_a%', 'ab' LIKE 'a', 'a' LIKE '%', '' LIKE '%%'"),
                         [(1, 0, 1, 1)])

    def test_deep_nesting(self):
        with self.assertRaises((SQLError, ExecutionError)):
            self.q("SELECT 1 WHERE " + " OR ".join(["0"] * 2000))
        with self.assertRaises(SQLError):
            self.q("SELECT " + "(" * 3000 + "1" + ")" * 3000)

    def test_huge_integer_literal(self):
        self.pos("SELECT " + "1" * 5000, 1, 8)

    def test_parenthesised_column_name(self):
        self.q("CREATE TABLE t (a INTEGER)")
        self.q("SELECT (a) FROM t")
        self.assertEqual(self.db.columns, ["(a)"])


class TestStrictLoad(unittest.TestCase):
    COL = '{"name":"a","type":"INTEGER","primary_key":%s,"not_null":false,"unique":%s,"default":null}'

    def load(self, body):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x")
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write("MINISQL 1\n" + body)
            return connect(path).execute("SELECT * FROM t")

    def test_rejects(self):
        for rows, pk in [("[[1, 2]]", "false"), ("[true]", "false"), ("[1]\n[1]", "true")]:
            n = rows.count("\n") + 1
            body = '{"table":"t","columns":[%s],"rows":%d}\n%s\n' % (self.COL % (pk, pk), n, rows)
            with self.assertRaises(ExecutionError):
                self.load(body)

    def test_accepts(self):
        body = '{"table": "t", "columns": [%s], "rows": 1}\n[ 7 ]\n' % (self.COL % ("false", "false"))
        self.assertEqual(self.load(body), [(7,)])


class TestMoreEdges(Base):
    def test_group_and_distinct_edges(self):
        self.db.executescript("CREATE TABLE t (a INTEGER, b REAL); INSERT INTO t VALUES (1, 1), (1, 1.0), (NULL, 2), (NULL, 3)")
        self.assertEqual(self.q("SELECT a, COUNT(*) FROM t GROUP BY a"), [(1, 2), (None, 2)])
        self.assertEqual(self.q("SELECT DISTINCT b FROM t ORDER BY b DESC"), [(3.0,), (2.0,), (1.0,)])
        self.assertEqual(self.q("SELECT a FROM t GROUP BY a ORDER BY a DESC"), [(1,), (None,)])
        self.assertEqual(self.q("SELECT COUNT(*) FROM t WHERE a IS NULL"), [(2,)])

    def test_failed_statement_keeps_columns(self):
        self.q("SELECT 1 AS one")
        with self.assertRaises(SQLError):
            self.q("SELECT 1 +")
        self.assertEqual(self.db.columns, ["one"])
        self.q("CREATE TABLE t (a INTEGER)")
        self.assertEqual(self.db.columns, ["one"])


class TestUniqueCache(Base):
    def test_cache_survives_failures_and_rollback(self):
        self.q("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        self.q("INSERT INTO t VALUES (1)")
        self.err("INSERT INTO t VALUES (2), (1)")
        self.q("INSERT INTO t VALUES (2)")
        self.q("BEGIN")
        self.q("INSERT INTO t VALUES (3)")
        self.err("INSERT INTO t VALUES (3)")
        self.q("ROLLBACK")
        self.q("INSERT INTO t VALUES (3)")
        self.q("DELETE FROM t WHERE id = 1")
        self.q("INSERT INTO t VALUES (1)")
        self.q("UPDATE t SET id = id + 10")
        self.q("INSERT INTO t VALUES (1)")
        self.err("INSERT INTO t VALUES (11)")
        self.assertEqual(self.q("SELECT id FROM t ORDER BY id"), [(1,), (11,), (12,), (13,)])


class TestScriptSemantics(Base):
    def test_failure_stops_script_keeps_earlier(self):
        with self.assertRaises(ExecutionError):
            self.db.executescript("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES ('x'); CREATE TABLE u (b INTEGER)")
        self.assertEqual(self.q("SELECT * FROM t"), [])
        self.err("SELECT * FROM u", "no such table: u")

    def test_failure_inside_script_transaction(self):
        with self.assertRaises(ExecutionError):
            self.db.executescript("CREATE TABLE t (a INTEGER); BEGIN; INSERT INTO t VALUES (1); INSERT INTO t VALUES ('x')")
        self.assertTrue(self.db.in_transaction)
        self.q("ROLLBACK")
        self.assertEqual(self.q("SELECT * FROM t"), [])

    def test_last_result_returned(self):
        self.assertEqual(self.db.executescript("SELECT 1; CREATE TABLE t (a INTEGER)"), [])


class TestCloseWithFile(unittest.TestCase):
    def test_close_discards_uncommitted_and_keeps_committed(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "db")
            db = connect(path)
            db.execute("CREATE TABLE t (a INTEGER)")
            db.execute("INSERT INTO t VALUES (1)")
            db.execute("BEGIN")
            db.execute("INSERT INTO t VALUES (2)")
            db.close()
            self.assertEqual(connect(path).execute("SELECT a FROM t"), [(1,)])


class TestOrderMixed(Base):
    def test_mixed_key_and_on_scope(self):
        self.db.executescript("CREATE TABLE a (x INTEGER); CREATE TABLE b (y INTEGER); INSERT INTO a VALUES (1), (2)")
        self.err("SELECT x FROM a ORDER BY x || 'a'")
        self.err("SELECT x FROM a JOIN b ON y = 1 JOIN a z ON z.x = c.x")
        self.err("SELECT * FROM a JOIN b ON y = 1 JOIN a ON 1")
