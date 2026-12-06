import json
import os
import tempfile
import unittest
from unittest import mock

import minisql
from minisql import ExecutionError, SQLError, connect


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def ex(self, sql):
        return self.db.execute(sql)

    def fails(self, sql, msg=None, cls=ExecutionError):
        with self.assertRaises(cls) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)


class LexParse(Base):
    def pos(self, sql, line, col, script=False):
        with self.assertRaises(SQLError) as cm:
            (self.db.executescript if script else self.db.execute)(sql)
        self.assertEqual((cm.exception.line, cm.exception.column), (line, col), sql)
        self.assertTrue(str(cm.exception).startswith(f"{line}:{col}: "))

    def test_errors_positions(self):
        self.pos("SELECT 1 +", 1, 11)
        self.pos("", 1, 1)
        self.pos("-- hi\n  ", 2, 3)
        self.pos("SELECT 1 @", 1, 10)
        self.pos("SELECT 12abc", 1, 8)
        self.pos("SELECT 'abc", 1, 8)
        self.pos("SELECT 1 /* x", 1, 10)
        self.pos("SELECT\n 1 FROM", 2, 8)
        self.pos("SELECT 1 SELECT 2", 1, 10)
        self.pos("SELECT 1; SELECT 2", 1, 11)
        self.pos("SELECT select", 1, 8)
        self.pos("SELECT 1 FROM t LIMIT 1 OFFSET", 1, 31)
        self.pos("SELECT 1 OFFSET 1", 1, 10)
        # lexical errors win over earlier syntax errors
        self.pos("SELECT FROM 'x", 1, 13)
        self.pos("SELECT 1 SELECT\n#", 2, 1)

    def test_script_parses_everything_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("CREATE TABLE t(a INTEGER); SELEC 1")
        self.fails("SELECT * FROM t", "no such table: t")
        self.pos("CREATE TABLE t(a INTEGER);\nSELECT 1 1", 2, 10, script=True)

    def test_tokens(self):
        self.assertEqual(self.ex("SELECT 1--2\n"), [(1,)])
        self.assertEqual(self.ex("SELECT 1., .5, 1e3, 2.5E-1 /* c */"),
                         [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(self.ex("SELECT 'it''s' ;"), [("it's",)])
        self.assertEqual(self.ex("SELECT 'a\nb'"), [("a\nb",)])
        self.assertEqual(self.ex("SELECT 1 != 2, 1 <> 1"), [(1, 0)])
        self.assertEqual(self.ex(";; SeLeCt 123456789012345678901234567890 * 10"),
                         [(1234567890123456789012345678900,)])

    def test_execute_rules(self):
        self.assertEqual(self.ex("SELECT 1;"), [(1,)])
        self.pos("SELECT 1;;", 1, 10)
        self.assertEqual(self.db.executescript(";;"), [])
        self.assertEqual(self.db.executescript("SELECT 1;; SELECT 2;"), [(2,)])
        with self.assertRaises(TypeError):
            self.db.execute(5)
        with self.assertRaises(TypeError):
            self.db.executescript(None)

    def test_error_class_hierarchy(self):
        self.assertTrue(issubclass(SQLError, ValueError))
        self.assertFalse(issubclass(ExecutionError, ValueError))
        self.assertFalse(issubclass(ExecutionError, SQLError))


class Ddl(Base):
    def test_create_drop(self):
        self.ex("CREATE TABLE Foo (Id INTEGER PRIMARY KEY, n TEXT DEFAULT 'x' NOT NULL)")
        self.fails("CREATE TABLE FOO (a INTEGER)", "table already exists: FOO")
        self.ex("CREATE TABLE IF NOT EXISTS foo (a INTEGER)")
        self.fails("CREATE TABLE t (a INTEGER, A TEXT)", "duplicate column name: A")
        self.fails("CREATE TABLE t (a INTEGER PRIMARY KEY, b TEXT PRIMARY KEY)",
                   "multiple primary keys for table t")
        self.fails("CREATE TABLE t (a INTEGER DEFAULT 'x')",
                   "type mismatch for column a: expected INTEGER, got TEXT")
        self.fails("CREATE TABLE t (a INTEGER DEFAULT 1.5)")
        self.ex("CREATE TABLE r (a REAL DEFAULT -3, b INTEGER DEFAULT NULL, c INTEGER DEFAULT +4)")
        self.ex("INSERT INTO r (b) VALUES (1)")
        self.assertEqual(self.ex("SELECT * FROM r"), [(-3.0, 1, 4)])
        self.assertEqual(self.db.columns, ["a", "b", "c"])
        self.ex("DROP TABLE r")
        self.fails("DROP TABLE r", "no such table: r")
        self.ex("DROP TABLE IF EXISTS r")
        self.fails("SELECT * FROM R", "no such table: R")

    def test_declared_names(self):
        self.ex("CREATE TABLE T (Alpha INTEGER)")
        self.ex("INSERT INTO t (ALPHA) VALUES (1)")
        self.ex("SELECT t.aLPHA, ALPHA FROM T")
        self.assertEqual(self.db.columns, ["Alpha", "Alpha"])


class Storage(Base):
    def setUp(self):
        super().setUp()
        self.ex("""CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT UNIQUE, v REAL,
                   n INTEGER NOT NULL DEFAULT 7)""")

    def test_checks(self):
        self.ex("INSERT INTO t (id, name, v) VALUES (1, 'a', 2)")
        self.assertEqual(self.ex("SELECT * FROM t"), [(1, "a", 2.0, 7)])
        self.assertIsInstance(self.ex("SELECT v FROM t")[0][0], float)
        self.fails("INSERT INTO t (id) VALUES (1.0)",
                   "type mismatch for column id: expected INTEGER, got REAL")
        self.fails("INSERT INTO t (id) VALUES (1)", "UNIQUE constraint failed: t.id")
        self.fails("INSERT INTO t (id) VALUES (1)", "UNIQUE constraint failed: t.id")
        self.fails("INSERT INTO t (id, name) VALUES (2, 'a')",
                   "UNIQUE constraint failed: t.name")
        self.ex("INSERT INTO t (id, name) VALUES (2, 'A'), (3, NULL), (4, NULL)")
        self.fails("INSERT INTO t (id) VALUES (NULL)", "NOT NULL constraint failed: t.id")
        self.fails("INSERT INTO t (id, n) VALUES (9, NULL)", "NOT NULL constraint failed: t.n")
        self.fails("INSERT INTO t (id, name) VALUES (9, 5)",
                   "type mismatch for column name: expected TEXT, got INTEGER")
        self.fails("INSERT INTO t VALUES (1, 2)", "expected 4 values, got 2")
        self.fails("INSERT INTO t (zz) VALUES (1)", "no such column: zz")
        self.fails("INSERT INTO t (id, ID) VALUES (1, 2)", "duplicate column name: ID")
        self.fails("INSERT INTO t (id) VALUES (x)", "no such column: x")
        self.fails("INSERT INTO t (id) VALUES (nosuch(1))", "no such function: nosuch")

    def test_unique_real_int_collide(self):
        self.ex("CREATE TABLE u (a REAL UNIQUE)")
        self.ex("INSERT INTO u VALUES (1)")
        self.fails("INSERT INTO u VALUES (1.0)", "UNIQUE constraint failed: u.a")

    def test_insert_atomic(self):
        self.ex("INSERT INTO t (id) VALUES (1)")
        self.fails("INSERT INTO t (id) VALUES (2), (3), (3)")
        self.assertEqual(self.ex("SELECT id FROM t"), [(1,)])

    def test_update_delete(self):
        self.ex("INSERT INTO t (id, v) VALUES (1, 1), (2, 2), (3, 3)")
        self.ex("UPDATE t SET id = id + 1")
        self.assertEqual(self.ex("SELECT id FROM t"), [(2,), (3,), (4,)])
        self.fails("UPDATE t SET id = 5", "UNIQUE constraint failed: t.id")
        self.assertEqual(self.ex("SELECT id FROM t"), [(2,), (3,), (4,)])
        self.ex("CREATE TABLE s (a INTEGER, b INTEGER)")
        self.ex("INSERT INTO s VALUES (1, 2)")
        self.ex("UPDATE s SET a = b, b = a")
        self.assertEqual(self.ex("SELECT * FROM s"), [(2, 1)])
        self.fails("UPDATE t SET n = NULL", "NOT NULL constraint failed: t.n")
        self.fails("UPDATE t SET v = 'x'", "type mismatch for column v: expected REAL, got TEXT")
        self.fails("UPDATE t SET nope = 1", "no such column: nope")
        self.fails("UPDATE t SET v = 1, V = 2", "duplicate column name: V")
        self.ex("DELETE FROM t WHERE id > 2")
        self.assertEqual(self.ex("SELECT id FROM t"), [(2,)])
        self.fails("DELETE FROM t WHERE 'a'")
        self.ex("DELETE FROM t")
        self.assertEqual(self.ex("SELECT id FROM t"), [])


class Expressions(Base):
    def one(self, sql):
        rows = self.ex("SELECT " + sql)
        self.assertEqual(len(rows), 1)
        return rows[0][0]

    def test_arith(self):
        for sql, want in [("7/2", 3), ("-7/2", -3), ("7/-2", -3), ("-7 % 3", -1), ("7 % -3", 1),
                          ("7.5 / 2", 3.75), ("1/0", None), ("1.5/0.0", None), ("5 % 0", None),
                          ("5.5 % 2", 1.5), ("1 + NULL", None), ("2 * 3 + 1", 7),
                          ("-(2 + 3)", -5), ("- - 2", 2), ("1 + 1.0", 2.0), ("1 = 1.0", 1)]:
            got = self.one(sql)
            self.assertEqual(got, want, sql)
            self.assertIs(type(got), type(want), sql)

    def test_logic(self):
        for sql, want in [("NULL = NULL", None), ("NULL IS NULL", 1), ("1 IS NOT NULL", 1),
                          ("0 AND NULL", 0), ("1 AND NULL", None), ("1 OR NULL", 1),
                          ("0 OR NULL", None), ("NOT NULL", None), ("NOT 5", 0),
                          ("1 OR 0 AND 0", 1), ("NOT 1 = 2", 1), ("2 IN (1, 2)", 1),
                          ("3 IN (1, NULL)", None), ("3 NOT IN (1, 2)", 1),
                          ("3 NOT IN (1, NULL)", None), ("NULL IN (1)", None),
                          ("2 BETWEEN 1 AND 3", 1), ("2 NOT BETWEEN 1 AND 3", 0),
                          ("NULL BETWEEN 1 AND 3", None), ("5 BETWEEN 1 AND 3", 0),
                          ("1 = 1 = 1", 1), ("2 = 1 = 0", 1), ("'a' < 'b'", 1),
                          ("'B' < 'a'", 1)]:
            self.assertEqual(self.one(sql), want, sql)

    def test_text(self):
        for sql, want in [("'a' || 'b'", "ab"), ("'a' || NULL", None),
                          ("'abc' LIKE 'a%'", 1), ("'abc' LIKE 'a_'", 0), ("'ABC' LIKE 'abc'", 0),
                          ("'a\nb' LIKE 'a%b'", 1), ("'a.c' LIKE 'a.c'", 1), ("'abc' LIKE 'a.c'", 0),
                          ("'abc' NOT LIKE 'x'", 1), ("NULL LIKE 'a'", None),
                          ("'a' || 'b' LIKE 'ab'", 1), ("UPPER('aé')", "Aé"), ("LOWER('AÉ')", "aÉ"),
                          ("LENGTH('héllo')", 5), ("ABS(-3)", 3), ("ABS(-2.5)", 2.5),
                          ("TYPEOF(1)", "integer"), ("TYPEOF(1.0)", "real"), ("TYPEOF('')", "text"),
                          ("TYPEOF(NULL)", "null"), ("COALESCE(NULL, NULL, 3, 'x')", 3),
                          ("UPPER(NULL)", None), ("coalesce(NULL)", None)]:
            self.assertEqual(self.one(sql), want, sql)

    def test_errors(self):
        for sql in ["1 + 'a'", "'a' < 1", "'a' AND 1", "NOT 'a'", "1 || 2", "1 LIKE 1",
                    "0 AND 'a' < 1", "UPPER(1)", "LENGTH(1)", "ABS('x')", "-'a'",
                    "3 IN (1, 'a')", "1 IN ('a', 1)", "1 BETWEEN 'a' AND 2", "'a' + NULL"]:
            self.fails("SELECT " + sql)
        self.fails("SELECT UPPER()", "wrong number of arguments to UPPER")
        self.fails("SELECT upper(1, 2)", "wrong number of arguments to UPPER")
        self.fails("SELECT COUNT()", "wrong number of arguments to COUNT")
        self.fails("SELECT SUM(*)")
        self.fails("SELECT foo(1)", "no such function: foo")
        self.fails("SELECT x", "no such column: x")
        self.fails("SELECT COUNT(1) WHERE COUNT(1)", None)

    def test_misuse(self):
        self.ex("CREATE TABLE t (a INTEGER)")
        self.fails("SELECT a FROM t WHERE COUNT(*) > 0", "misuse of aggregate function COUNT")
        self.fails("SELECT SUM(COUNT(a)) FROM t", "misuse of aggregate function COUNT")
        self.fails("SELECT a FROM t GROUP BY SUM(a)", "misuse of aggregate function SUM")
        self.fails("INSERT INTO t VALUES (MAX(1))", "misuse of aggregate function MAX")
        self.fails("UPDATE t SET a = MIN(a)", "misuse of aggregate function MIN")

    def test_no_shortcircuit_and_truthiness(self):
        self.ex("CREATE TABLE t (a INTEGER)")
        self.ex("INSERT INTO t VALUES (0), (1), (NULL), (2)")
        self.assertEqual(self.ex("SELECT a FROM t WHERE a"), [(1,), (2,)])
        self.assertEqual(self.ex("SELECT a FROM t WHERE NOT a"), [(0,)])
        self.fails("SELECT a FROM t WHERE 'x'")


class Select(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE emp (id INTEGER PRIMARY KEY, name TEXT, dept INTEGER, sal REAL);
            CREATE TABLE dept (did INTEGER PRIMARY KEY, dname TEXT);
            INSERT INTO emp VALUES (1,'ann',10,100),(2,'bob',10,200),(3,'cy',20,150),
                                   (4,'di',NULL,50),(5,'ed',30,NULL);
            INSERT INTO dept VALUES (10,'eng'),(20,'ops'),(40,'hr');
        """)

    def test_joins(self):
        self.assertEqual(
            self.ex("SELECT name, dname FROM emp JOIN dept ON dept = did"),
            [("ann", "eng"), ("bob", "eng"), ("cy", "ops")])
        self.assertEqual(
            self.ex("SELECT name, dname FROM emp e LEFT OUTER JOIN dept d ON e.dept = d.did"),
            [("ann", "eng"), ("bob", "eng"), ("cy", "ops"), ("di", None), ("ed", None)])
        self.assertEqual(self.ex("SELECT * FROM dept d INNER JOIN dept AS e ON d.did < e.did "
                                 "WHERE d.did = 10"),
                         [(10, "eng", 20, "ops"), (10, "eng", 40, "hr")])
        self.assertEqual(self.db.columns, ["did", "dname", "did", "dname"])
        self.assertEqual(self.ex("SELECT d.* FROM emp JOIN dept d ON 1 WHERE id = 1 AND did > 10"),
                         [(20, "ops"), (40, "hr")])
        self.fails("SELECT * FROM dept JOIN dept ON 1")
        self.fails("SELECT * FROM emp JOIN emp ON 1")
        self.fails("SELECT * FROM dept d JOIN emp ON d.did = dept.did", "no such column: dept.did")
        self.fails("SELECT * FROM dept d JOIN dept d ON 1")
        self.ex("SELECT * FROM dept a JOIN dept b ON 1")
        self.fails("SELECT did FROM dept a JOIN dept b ON 1", "ambiguous column name: did")
        self.fails("SELECT * FROM emp JOIN dept ON did = nope", "no such column: nope")
        self.fails("SELECT * FROM emp JOIN dept ON dept = did2", "no such column: did2")
        self.fails("SELECT * FROM emp e JOIN dept ON emp.id = 1", "no such column: emp.id")
        self.fails("SELECT * FROM emp JOIN zzz ON 1", "no such table: zzz")
        self.fails("SELECT z.* FROM emp", "no such table: z")

    def test_columns_names(self):
        self.ex("SELECT NAME, sal + 1, id /* c */ + 1 AS\n x, sal  *  2 FROM emp")
        self.assertEqual(self.db.columns, ["name", "sal + 1", "x", "sal  *  2"])
        self.ex("SELECT COUNT( * ) as C, count( * ), Max(id)+1 FROM emp")
        self.assertEqual(self.db.columns, ["C", "count( * )", "Max(id)+1"])
        self.ex("SELECT emp.Name n2, 1 FROM emp")
        self.assertEqual(self.db.columns, ["n2", "1"])
        self.ex("SELECT sal+id /* z */ - 1 FROM emp")
        self.assertEqual(self.db.columns, ["sal+id /* z */ - 1"])
        self.assertEqual(self.ex("SELECT 1, 'x'"), [(1, "x")])
        self.db.columns = ["keep"]
        self.fails("SELECT nope")
        self.assertEqual(self.db.columns, ["keep"])
        self.ex("DELETE FROM emp WHERE 0")
        self.assertEqual(self.db.columns, ["keep"])

    def test_order_limit(self):
        self.assertEqual(self.ex("SELECT name FROM emp ORDER BY sal"),
                         [("ed",), ("di",), ("ann",), ("cy",), ("bob",)])
        self.assertEqual(self.ex("SELECT name FROM emp ORDER BY sal DESC"),
                         [("bob",), ("cy",), ("ann",), ("di",), ("ed",)])
        self.assertEqual(self.ex("SELECT name FROM emp ORDER BY dept DESC, id DESC LIMIT 2"),
                         [("ed",), ("cy",)])
        self.assertEqual(self.ex("SELECT name n FROM emp ORDER BY N DESC LIMIT 2 OFFSET 1"),
                         [("di",), ("cy",)])
        self.assertEqual(self.ex("SELECT name, id FROM emp ORDER BY 2 DESC LIMIT 1"),
                         [("ed", 5)])
        self.assertEqual(self.ex("SELECT name FROM emp ORDER BY -id LIMIT 1"), [("ed",)])
        self.assertEqual(self.ex("SELECT id FROM emp LIMIT 0"), [])
        self.assertEqual(self.ex("SELECT id FROM emp LIMIT 2 OFFSET 10"), [])
        self.fails("SELECT id FROM emp ORDER BY 2", "ORDER BY position 2 out of range")
        self.fails("SELECT id FROM emp ORDER BY 0", "ORDER BY position 0 out of range")
        self.fails("SELECT id, name FROM emp ORDER BY id || name")
        self.ex("CREATE TABLE m (a INTEGER, b INTEGER)")
        self.ex("INSERT INTO m VALUES (1, 1), (1, 2), (2, 3), (1, 4)")
        self.assertEqual(self.ex("SELECT b FROM m ORDER BY a DESC"), [(3,), (1,), (2,), (4,)])

    def test_mixed_sort(self):
        self.db.executescript("CREATE TABLE x (a INTEGER, b TEXT); INSERT INTO x VALUES (1,'a'),(3,NULL)")
        self.fails("SELECT a FROM x ORDER BY COALESCE(b, a)")

    def test_distinct(self):
        self.ex("CREATE TABLE d (a INTEGER, b REAL)")
        self.ex("INSERT INTO d VALUES (1, 1), (1, 1), (NULL, NULL), (NULL, NULL), (2, 2.5)")
        self.assertEqual(self.ex("SELECT DISTINCT a, b FROM d"),
                         [(1, 1.0), (None, None), (2, 2.5)])
        self.assertEqual(self.ex("SELECT DISTINCT a FROM d ORDER BY a DESC"),
                         [(2,), (1,), (None,)])

    def test_aggregates(self):
        self.assertEqual(self.ex("SELECT COUNT(*), COUNT(sal), SUM(sal), AVG(sal), MIN(name), "
                                 "MAX(sal) FROM emp"),
                         [(5, 4, 500.0, 125.0, "ann", 200.0)])
        self.assertEqual(self.ex("SELECT SUM(id), AVG(id) FROM emp"), [(15, 3.0)])
        self.assertIsInstance(self.ex("SELECT SUM(id) FROM emp")[0][0], int)
        self.assertEqual(self.ex("SELECT COUNT(*), SUM(id), AVG(id), MIN(id) FROM emp WHERE 0"),
                         [(0, None, None, None)])
        self.assertEqual(self.ex("SELECT COUNT(*) FROM emp GROUP BY dept HAVING 0"), [])
        self.assertEqual(self.ex("SELECT dept, COUNT(*) FROM emp WHERE 0 GROUP BY dept"), [])
        self.assertEqual(self.ex("SELECT dept, COUNT(*) c, SUM(sal) FROM emp GROUP BY dept"),
                         [(10, 2, 300.0), (20, 1, 150.0), (None, 1, 50.0), (30, 1, None)])
        self.assertEqual(self.ex("SELECT dept FROM emp GROUP BY dept HAVING COUNT(*) > 1 "
                                 "ORDER BY MAX(id) DESC"), [(10,)])
        self.assertEqual(self.ex("SELECT dept, COUNT(*) FROM emp GROUP BY dept ORDER BY 2 DESC, "
                                 "dept DESC LIMIT 2"), [(10, 2), (30, 1)])
        self.assertEqual(self.ex("SELECT COUNT(*) FROM emp HAVING COUNT(*) > 3"), [(5,)])
        self.assertEqual(self.ex("SELECT dept + 1 FROM emp GROUP BY dept ORDER BY dept"),
                         [(None,), (11,), (21,), (31,)])
        self.fails("SELECT name, COUNT(*) FROM emp")
        self.fails("SELECT dept, name FROM emp GROUP BY dept")
        self.fails("SELECT dept FROM emp GROUP BY dept + 0")
        self.fails("SELECT * FROM emp GROUP BY dept")
        self.fails("SELECT dept FROM emp GROUP BY dept HAVING name = 'x'")
        self.fails("SELECT MIN(id + name) FROM emp")
        self.fails("SELECT SUM(name) FROM emp")
        self.fails("SELECT MAX(x) FROM emp", "no such column: x")
        self.assertEqual(self.ex("SELECT COUNT(*) FROM emp e JOIN dept d ON e.dept = d.did"), [(3,)])
        self.assertEqual(self.ex("SELECT d.dname, COUNT(e.id) FROM dept d LEFT JOIN emp e "
                                 "ON e.dept = d.did GROUP BY d.dname"),
                         [("eng", 2), ("ops", 1), ("hr", 0)])

    def test_group_one_vs_one_point_zero(self):
        self.ex("CREATE TABLE g (a REAL)")
        self.ex("INSERT INTO g VALUES (1), (1.0), (2)")
        self.assertEqual(self.ex("SELECT a, COUNT(*) FROM g GROUP BY a"), [(1.0, 2), (2.0, 1)])

    def test_errors_even_on_empty_tables(self):
        self.ex("CREATE TABLE z (a INTEGER)")
        self.fails("SELECT b FROM z", "no such column: b")
        self.fails("SELECT a FROM z WHERE b = 1", "no such column: b")
        self.fails("SELECT a FROM z JOIN z y ON 1 WHERE a = 1", "ambiguous column name: a")


class Transactions(Base):
    def test_basic(self):
        self.ex("CREATE TABLE t (a INTEGER)")
        self.assertFalse(self.db.in_transaction)
        self.ex("BEGIN")
        self.assertTrue(self.db.in_transaction)
        self.fails("BEGIN TRANSACTION", "cannot start a transaction within a transaction")
        self.ex("INSERT INTO t VALUES (1)")
        self.ex("CREATE TABLE u (b INTEGER)")
        self.ex("DROP TABLE t")
        self.ex("ROLLBACK TRANSACTION")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.ex("SELECT * FROM t"), [])
        self.fails("SELECT * FROM u")
        self.fails("COMMIT", "no transaction is active")
        self.fails("ROLLBACK", "no transaction is active")

    def test_failing_statement_keeps_transaction(self):
        self.ex("CREATE TABLE t (a INTEGER UNIQUE)")
        self.db.executescript("BEGIN; INSERT INTO t VALUES (1)")
        self.fails("INSERT INTO t VALUES (2), (1)")
        self.assertTrue(self.db.in_transaction)
        self.ex("COMMIT")
        self.assertEqual(self.ex("SELECT * FROM t"), [(1,)])

    def test_script_stops_on_error(self):
        with self.assertRaises(ExecutionError):
            self.db.executescript("CREATE TABLE t (a INTEGER); INSERT INTO t VALUES ('x'); "
                                  "DROP TABLE t")
        self.assertEqual(self.ex("SELECT * FROM t"), [])

    def test_close_rolls_back(self):
        self.ex("CREATE TABLE t (a INTEGER)")
        self.ex("BEGIN")
        self.ex("INSERT INTO t VALUES (1)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.ex("SELECT * FROM t"), [])


class Persistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "x.db")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("""
            CREATE TABLE T (Id INTEGER PRIMARY KEY, name TEXT DEFAULT 'é', v REAL DEFAULT 2,
                            n INTEGER NOT NULL DEFAULT -1);
            INSERT INTO T (Id, v) VALUES (1, 1.0), (2, 3);
            CREATE TABLE e (a INTEGER);
        """)
        with open(self.path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        head = json.loads(lines[1])
        self.assertEqual(head["table"], "T")
        self.assertEqual(head["rows"], 2)
        self.assertEqual(head["columns"][2], {"name": "v", "type": "REAL", "primary_key": False,
                                              "not_null": False, "unique": False, "default": 2.0})
        self.assertEqual(lines[2], '[1, "\\u00e9", 1.0, -1]')
        self.assertEqual(len(lines), 6)
        db2 = connect(self.path)
        self.assertEqual(db2.execute("SELECT * FROM t"),
                         [(1, "é", 1.0, -1), (2, "é", 3.0, -1)])
        self.assertIsInstance(db2.execute("SELECT v FROM t")[0][0], float)
        db2.execute("SELECT Id FROM T")
        self.assertEqual(db2.columns, ["Id"])
        with self.assertRaises(ExecutionError):
            db2.execute("INSERT INTO t (id) VALUES (3), (3)")

    def test_empty_db_and_empty_file(self):
        open(self.path, "w").close()
        db = connect(self.path)
        self.assertEqual(db.execute("SELECT 1"), [(1,)])
        db.execute("CREATE TABLE a (x INTEGER)")
        db.execute("DROP TABLE a")
        with open(self.path) as f:
            self.assertEqual(f.read(), "MINISQL 1\n")

    def test_transactions_write_on_commit(self):
        db = connect(self.path)
        db.execute("CREATE TABLE a (x INTEGER)")
        before = _read(self.path)
        db.execute("BEGIN")
        db.execute("INSERT INTO a VALUES (1)")
        self.assertEqual(_read(self.path), before)
        db.execute("COMMIT")
        self.assertNotEqual(_read(self.path), before)
        db.execute("BEGIN")
        db.execute("INSERT INTO a VALUES (2)")
        db.close()
        self.assertEqual(len(connect(self.path).execute("SELECT * FROM a")), 1)

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("CREATE TABLE a (x INTEGER)")
        before = _read(self.path)
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("INSERT INTO a VALUES (1)")
            db.execute("SELECT * FROM a")
            self.assertEqual(db.execute("SELECT * FROM a"), [])
            db.execute("BEGIN")
            db.execute("INSERT INTO a VALUES (1)")
            with self.assertRaises(ExecutionError):
                db.execute("COMMIT")
            self.assertTrue(db.in_transaction)
        self.assertEqual(_read(self.path), before)
        self.assertEqual(os.listdir(self.dir.name), ["x.db"])
        db.execute("COMMIT")
        self.assertEqual(connect(self.path).execute("SELECT * FROM a"), [(1,)])

    def test_corrupt(self):
        cases = ["garbage\n", "MINISQL 2\n", "MINISQL 1\nnot json\n",
                 'MINISQL 1\n{"table": "a", "columns": [], "rows": 1}\n',
                 'MINISQL 1\n{"table": "a", "columns": [{"name": "x", "type": "INTEGER", '
                 '"primary_key": false, "not_null": false, "unique": false, "default": null}],'
                 ' "rows": 1}\n[1]\n[2]\n',
                 'MINISQL 1\n{"table": "a", "columns": [{"name": "x", "type": "INTEGER", '
                 '"primary_key": false, "not_null": false, "unique": false, "default": null}],'
                 ' "rows": 1}\n[1, 2]\n']
        for text in cases:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"), text)

    def test_pathlike_and_whitespace(self):
        import pathlib
        with open(self.path, "w") as f:
            f.write('MINISQL 1\n  {"table":"a","columns":[{"name":"x","type":"REAL",'
                    '"primary_key":false,"not_null":false,"unique":false,"default":null}],'
                    '"rows":1}  \n [ 1.0 ] \n')
        db = connect(pathlib.Path(self.path))
        self.assertEqual(db.execute("SELECT x FROM a"), [(1.0,)])


class Regressions(Base):
    def test_like_is_not_exponential(self):
        self.assertEqual(self.ex("SELECT '" + "a" * 3000 + "' LIKE '" + "%a" * 8 + "b'"), [(0,)])
        self.assertEqual(self.ex("SELECT 'abcabc' LIKE '%b_a%', 'ab' LIKE 'a%%', '' LIKE '%'"),
                         [(1, 1, 1)])

    def test_deep_nesting_is_an_error(self):
        with self.assertRaises(ExecutionError):
            self.ex("SELECT " + "(" * 5000 + "1" + ")" * 5000)

    def test_rollback_needs_no_write(self):
        d = tempfile.mkdtemp()
        db = connect(os.path.join(d, "r.db"))
        db.execute("CREATE TABLE a (x INTEGER)")
        db.execute("BEGIN")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            db.execute("ROLLBACK")
        self.assertFalse(db.in_transaction)

    def test_load_validates_constraints(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "c.db")
        col = ('{"name": "x", "type": "INTEGER", "primary_key": true, "not_null": true, '
               '"unique": true, "default": null}')
        with open(path, "w") as f:
            f.write('MINISQL 1\n{"table": "a", "columns": [' + col
                    + '], "rows": 2}\n[1]\n[1]\n')
        with self.assertRaises(ExecutionError):
            connect(path)

    def test_load_rejects_nested_json_and_bad_names(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "n.db")
        for text in ["MINISQL 1\n" + "[" * 100000 + "\n",
                     'MINISQL 1\n{"table": "1 x", "columns": [], "rows": 0}\n']:
            with open(path, "w") as f:
                f.write(text)
            with self.assertRaises(ExecutionError):
                connect(path)


if __name__ == "__main__":
    unittest.main()
