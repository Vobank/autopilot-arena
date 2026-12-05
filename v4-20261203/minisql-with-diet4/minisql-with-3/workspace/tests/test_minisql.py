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

    def fails(self, sql, message=None, cls=ExecutionError):
        with self.assertRaises(cls) as cm:
            self.db.execute(sql)
        if message is not None:
            self.assertEqual(str(cm.exception), message)


class LexParse(Base):
    def test_error_positions(self):
        for sql, pos in [("select 1 +\n", "2:1"), ("select 1 $", "1:10"), ("select 'ab", "1:8"),
                         ("select /* x", "1:8"), ("select 12ab", "1:8"), ("  ", "1:3"),
                         ("select 1 select", "1:10"), ("select 1;;", "1:10"),
                         ("select -- c", "1:12")]:
            with self.assertRaises(SQLError) as cm:
                self.db.execute(sql)
            self.assertTrue(str(cm.exception).startswith(pos + ": "), (sql, str(cm.exception)))

    def test_lexical_before_syntax(self):
        with self.assertRaises(SQLError) as cm:
            self.db.execute("select from from ?")
        self.assertEqual((cm.exception.line, cm.exception.column), (1, 18))

    def test_numbers_and_comments(self):
        self.assertEqual(self.q("select 1--2\n"), [(1,)])
        self.assertEqual(self.q("select 1., .5, 1e3, 2.5E-1 /* c */"), [(1.0, 0.5, 1000.0, 0.25)])
        self.assertEqual(self.q("select 'it''s'"), [("it's",)])
        self.assertEqual(self.q("select 1 != 2, 1 <> 1"), [(1, 0)])

    def test_script_parses_all_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("create table t(a integer); select ;")
        self.fails("select * from t", "no such table: t")
        self.assertEqual(self.db.executescript(";;"), [])
        self.assertEqual(self.db.executescript("create table t(a integer);;select 1;select 2"), [(2,)])

    def test_type_error(self):
        with self.assertRaises(TypeError):
            self.db.execute(1)


class Expressions(Base):
    def test_arithmetic(self):
        self.assertEqual(self.q("select 7/2, -7/2, -7 % 3, 7.5 % 2, 1/0, 1 % 0.0, 2*3+1"),
                         [(3, -3, -1, 1.5, None, None, 7)])

    def test_logic(self):
        self.assertEqual(self.q("select NULL and 0, NULL or 1, not NULL, NULL = NULL, 1 = 1.0"),
                         [(0, 1, None, None, 1)])
        self.fails("select 0 and 'a' < 1")
        self.fails("select 'a' and 1")

    def test_in_between_like(self):
        self.assertEqual(self.q("select 1 in (2, NULL), 1 not in (2, 3), 2 between 1 and 3, "
                                "'abc' like 'a%', 'a\nb' like 'a_b', 'A' like 'a'"),
                         [(None, 1, 1, 1, 1, 0)])
        self.fails("select 1 like 'a'")

    def test_functions(self):
        self.assertEqual(self.q("select upper('aé'), length('aé'), abs(-2), typeof(1.5), "
                               "typeof(NULL), coalesce(NULL, 3), UPPER(NULL)"),
                         [("Aé", 2, 2, "real", "null", 3, None)])
        self.fails("select upper(1, 2)", "wrong number of arguments to UPPER")
        self.fails("select Foo(1)", "no such function: Foo")

    def test_concat(self):
        self.assertEqual(self.q("select 'a' || 'b', 'a' || NULL"), [("ab", None)])
        self.fails("select 'a' || 1")

    def test_columns_text(self):
        self.q("select count(*),  1 +  /* x */ 2 , 3 as Z")
        self.assertEqual(self.db.columns, ["count(*)", "1 +  /* x */ 2", "Z"])


class Tables(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE People (Id INTEGER PRIMARY KEY, Name TEXT NOT NULL UNIQUE,
                                 Score REAL DEFAULT 1, Note TEXT DEFAULT 'x');
            INSERT INTO people (name, id) VALUES ('ann', 1), ('bob', 2);
        """)

    def test_defaults_and_real(self):
        self.assertEqual(self.q("select * from people"), [(1, "ann", 1.0, "x"), (2, "bob", 1.0, "x")])
        self.assertEqual(self.db.columns, ["Id", "Name", "Score", "Note"])
        self.q("select iD, PEOPLE.name from people")
        self.assertEqual(self.db.columns, ["Id", "Name"])

    def test_errors(self):
        self.fails("create table PEOPLE(a integer)", "table already exists: PEOPLE")
        self.q("create table if not exists people(a integer)")
        self.fails("create table z(a integer, A text)", "duplicate column name: A")
        self.fails("create table z(a integer primary key, b integer primary key)",
                   "multiple primary keys for table z")
        self.fails("create table z(a integer default 'x')",
                   "type mismatch for column a: expected INTEGER, got TEXT")
        self.fails("insert into people values (3, 'c')", "expected 4 values, got 2")
        self.fails("insert into people (id, id) values (3, 4)", "duplicate column name: id")
        self.fails("insert into people (zz) values (3)", "no such column: zz")
        self.fails("insert into people values (3.0, 'c', 1, 'x')",
                   "type mismatch for column Id: expected INTEGER, got REAL")
        self.fails("insert into people (id) values (3)", "NOT NULL constraint failed: People.Name")
        self.fails("insert into people values (3, 'ann', 1, 'x')",
                   "UNIQUE constraint failed: People.Name")
        self.fails("insert into people values (3, 'c', 1, 'x'), (3, 'd', 1, 'x')",
                   "UNIQUE constraint failed: People.Id")
        self.assertEqual(len(self.q("select * from people")), 2)  # atomic
        self.fails("drop table nope", "no such table: nope")
        self.q("drop table if exists nope")

    def test_update_semantics(self):
        self.q("update people set id = id + 1")
        self.assertEqual(self.q("select id from people"), [(2,), (3,)])
        self.fails("update people set id = 5")
        self.assertEqual(self.q("select id from people"), [(2,), (3,)])
        self.db.execute("create table s(a integer, b integer)")
        self.q("insert into s values (1, 2)")
        self.q("update s set a = b, b = a")
        self.assertEqual(self.q("select a, b from s"), [(2, 1)])

    def test_delete_and_where(self):
        self.q("delete from people where id = 1")
        self.assertEqual(self.q("select name from people"), [("bob",)])
        self.fails("delete from people where 'a'")
        self.q("delete from people")
        self.assertEqual(self.q("select * from people"), [])

    def test_unique_nulls(self):
        self.q("create table u(a integer unique)")
        self.q("insert into u values (NULL), (NULL), (1)")
        self.fails("insert into u values (1)")

    def test_columns_only_on_select(self):
        self.q("select 1 as one")
        self.q("delete from people where 0")
        self.assertEqual(self.db.columns, ["one"])
        self.fails("select nope from people")
        self.assertEqual(self.db.columns, ["one"])


class Selects(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            CREATE TABLE a (id INTEGER, g TEXT, v INTEGER);
            CREATE TABLE b (id INTEGER, w TEXT);
            INSERT INTO a VALUES (1,'x',10),(2,'y',20),(3,'x',NULL),(4,NULL,5);
            INSERT INTO b VALUES (1,'p'),(1,'q'),(3,'r');
        """)

    def test_joins(self):
        self.assertEqual(self.q("select a.id, w from a join b on a.id = b.id"),
                         [(1, "p"), (1, "q"), (3, "r")])
        self.assertEqual(self.q("select a.id, w from a left outer join b on a.id = b.id "
                                "where a.id > 1"), [(2, None), (3, "r"), (4, None)])
        self.fails("select id from a join b on a.id = b.id", "ambiguous column name: id")
        self.fails("select q.id from a", "no such column: q.id")
        self.fails("select * from a join a on 1")
        self.fails("select * from a x join b on a.id = b.id", "no such column: a.id")

    def test_group_having(self):
        self.assertEqual(self.q("select g, count(*), count(v), sum(v), avg(v), min(v), max(g) "
                                "from a group by g"),
                         [("x", 2, 1, 10, 10.0, 10, "x"), ("y", 1, 1, 20, 20.0, 20, "y"),
                          (None, 1, 1, 5, 5.0, 5, None)])
        self.assertEqual(self.q("select g from a group by g having count(*) > 1"), [("x",)])
        self.assertEqual(self.q("select count(*), sum(v) from a where id > 100"), [(0, None)])
        self.assertEqual(self.q("select g from a where id > 100 group by g"), [])
        self.fails("select id from a group by g")
        self.fails("select * from a where count(*) > 1", "misuse of aggregate function COUNT")
        self.fails("select sum(count(*)) from a")

    def test_order_limit_distinct(self):
        self.assertEqual(self.q("select v from a order by v"), [(None,), (5,), (10,), (20,)])
        self.assertEqual(self.q("select v from a order by v desc"), [(20,), (10,), (5,), (None,)])
        self.assertEqual(self.q("select g as k, id from a order by k desc, 2 desc"),
                         [("y", 2), ("x", 3), ("x", 1), (None, 4)])
        self.assertEqual(self.q("select distinct g from a order by 1 limit 2 offset 1"),
                         [("x",), ("y",)])
        self.fails("select id from a order by 2", "ORDER BY position 2 out of range")
        self.fails("select id from a order by g, v + id || 'a'")

    def test_no_from_and_star(self):
        self.assertEqual(self.q("select 1 + 1"), [(2,)])
        self.q("select b.*, a.id from a join b on a.id = b.id")
        self.assertEqual(self.db.columns, ["id", "w", "id"])
        self.fails("select *")


class Transactions(Base):
    def test_rollback_commit(self):
        self.q("create table t(a integer)")
        self.q("begin")
        self.assertTrue(self.db.in_transaction)
        self.q("insert into t values (1)")
        self.fails("insert into t values ('x')")
        self.q("create table u(a integer)")
        self.q("rollback transaction")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.q("select * from t"), [])
        self.fails("select * from u")
        self.fails("commit", "no transaction is active")
        self.q("begin")
        self.fails("begin", "cannot start a transaction within a transaction")
        self.q("drop table t")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.q("select * from t")


class Persistence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "db.txt")

    def tearDown(self):
        self.dir.cleanup()

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("create table T(Id integer primary key, r real default 1, s text);"
                         "insert into t values (1, 2, 'é'), (2, 1.0, NULL);")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertIn('"rows": 2', lines[1])
        self.assertEqual(lines[3], "[2, 1.0, null]")
        self.assertIn("\\u00e9", lines[2])
        self.assertEqual(lines[-1], "")
        db2 = connect(self.path)
        rows = db2.execute("select * from t")
        self.assertEqual(rows, [(1, 2.0, "é"), (2, 1.0, None)])
        self.assertIsInstance(rows[1][1], float)
        self.assertEqual(db2.columns, ["Id", "r", "s"])
        db2.execute("insert into t (id) values (3)")
        self.assertEqual(db2.execute("select r from t where id = 3"), [(1.0,)])
        self.assertEqual(os.listdir(self.dir.name), ["db.txt"])

    def test_transaction_writes_on_commit(self):
        db = connect(self.path)
        db.execute("create table t(a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(connect(self.path).execute("select * from t"), [])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("create table t(a integer)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
        self.assertEqual(db.execute("select * from t"), [])
        self.assertEqual(os.listdir(self.dir.name), ["db.txt"])
        db.execute("begin")
        db.execute("insert into t values (2)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(2,)])

    def test_corrupt(self):
        col = ('{"name": "a", "type": "INTEGER", "primary_key": false, "not_null": false, '
               '"unique": false, "default": null}')
        for content in ["nope\n", "MINISQL 1\n{bad\n",
                        'MINISQL 1\n{"table": "t", "columns": [%s], "rows": 2}\n[1]\n' % col]:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(content)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"))
        open(self.path, "w").close()
        self.assertEqual(connect(self.path).execute("select 1"), [(1,)])


if __name__ == "__main__":
    unittest.main()


class Hardening(Base):
    def test_deep_nesting(self):
        with self.assertRaises((SQLError, ExecutionError)):
            self.db.execute("SELECT " + "(" * 30000 + "1" + ")" * 30000)

    def test_check_order_and_overflow(self):
        self.q("create table t(a integer not null, b integer)")
        self.fails("insert into t values (NULL, 'x')", "type mismatch for column b: expected INTEGER, got TEXT")
        self.fails("select 1e308 * 10")
        with self.assertRaises(SQLError):
            self.db.execute("select 1e999")

    def test_corrupt_values(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x")
            col = ('{"name": "a", "type": "INTEGER", "primary_key": false, "not_null": false, '
                   '"unique": true, "default": null}')
            for rows in ('["abc"]', '[true]', '[[1]]', '[1]\n[1]'):
                n = rows.count("\n") + 1
                with open(path, "w") as f:
                    f.write('MINISQL 1\n{"table": "t", "columns": [%s], "rows": %d}\n%s\n' % (col, n, rows))
                with self.assertRaises(ExecutionError):
                    connect(path)
