import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from minisql import ExecutionError, SQLError, connect


class Base(unittest.TestCase):
    def setUp(self):
        self.db = connect()

    def rows(self, sql):
        return self.db.execute(sql)

    def bad(self, sql, msg=None, exc=ExecutionError):
        with self.assertRaises(exc) as cm:
            self.db.execute(sql)
        if msg is not None:
            self.assertEqual(str(cm.exception), msg)
        return cm.exception


class LexParse(Base):
    def test_error_positions(self):
        e = self.bad("SELECT\n  1 $", exc=SQLError)
        self.assertEqual((e.line, e.column), (2, 5))
        self.assertTrue(str(e).startswith("2:5: "))
        e = self.bad("select 1 x y", exc=SQLError)
        self.assertEqual((e.line, e.column), (1, 12))
        e = self.bad("select 1 + -- c\n", exc=SQLError)
        self.assertEqual((e.line, e.column), (2, 1))
        self.assertEqual(self.bad("select 12abc", exc=SQLError).column, 8)
        self.assertEqual(self.bad("select 'abc", exc=SQLError).column, 8)
        self.assertEqual(self.bad("select /* x", exc=SQLError).column, 8)

    def test_lexical_before_syntax(self):
        self.assertEqual(self.bad("select from from ~", exc=SQLError).column, 18)

    def test_numbers_strings_comments(self):
        self.assertEqual(self.rows("select 1., .5, 1e3, 2.5E-1, 'it''s', 1--2\n"),
                         [(1.0, 0.5, 1000.0, 0.25, "it's", 1)])
        self.assertEqual(self.rows("select /* a */ 'a\nb' -- x"), [("a\nb",)])

    def test_execute_one_statement(self):
        self.assertEqual(self.rows("; select 1;"), [(1,)])
        self.bad("select 1; select 2", exc=SQLError)
        self.bad("select 1;;", exc=SQLError)
        e = self.bad("  ", exc=SQLError)
        self.assertEqual((e.line, e.column), (1, 3))
        with self.assertRaises(TypeError):
            self.db.execute(5)
        with self.assertRaises(TypeError):
            self.db.executescript(None)

    def test_script_parses_all_first(self):
        with self.assertRaises(SQLError):
            self.db.executescript("create table t(a integer); insert into t values (1) 5;")
        self.bad("select * from t", "no such table: t")
        self.assertEqual(self.db.executescript(""), [])
        self.assertEqual(self.db.executescript("create table t(a integer);;insert into t values (4); select a from t"),
                         [(4,)])

    def test_script_failure_keeps_earlier(self):
        with self.assertRaises(ExecutionError):
            self.db.executescript("create table t(a integer); select * from nope; create table u(a integer)")
        self.rows("select * from t")
        self.bad("select * from u")

    def test_reserved_word_not_identifier(self):
        self.bad("create table select (a integer)", exc=SQLError)
        self.bad("select 1 from t limit 1 offset", exc=SQLError)
        self.bad("select 1 offset 2", exc=SQLError)

    def test_error_classes(self):
        self.assertFalse(issubclass(ExecutionError, ValueError))
        self.assertTrue(issubclass(SQLError, ValueError))


class Expr(Base):
    def test_arith(self):
        self.assertEqual(self.rows("select 7/2, -7/2, 7/-2, -7%3, 7%-3, 7.5%2, 1/0, 1%0.0, 1+1.0, 2*3"),
                         [(3, -3, -3, -1, 1, 1.5, None, None, 2.0, 6)])
        self.assertIsInstance(self.rows("select 1+1.0")[0][0], float)
        self.assertEqual(self.rows("select 10000000000000000000000*10"), [(10 ** 23,)])
        self.bad("select 'a' + 1")
        self.bad("select -'a'")

    def test_logic(self):
        self.assertEqual(self.rows("select null and 0, null and 1, null or 1, null or 0, not null, 1 = null, "
                                   "null = null"), [(0, None, 1, None, None, None, None)])
        self.bad("select 0 and 'a' < 1")
        self.bad("select 'a' and 1")
        self.assertEqual(self.rows("select 1 = 1.0, 'a' < 'b', 1 <> 2, 1 != 1"), [(1, 1, 1, 0)])
        self.bad("select 1 = 'a'")

    def test_in_between_like(self):
        self.assertEqual(self.rows("select 1 in (1, null), 2 in (1, null), 2 in (1, 3), 2 not in (1, 3), null in (1), "
                                   "2 not in (1, null)"), [(1, None, 0, 1, None, None)])
        self.assertEqual(self.rows("select 2 between 1 and 3, 2 not between 1 and 3, null between 1 and 2, "
                                   "5 between 1+1 and 2*3"), [(1, 0, None, 1)])
        self.assertEqual(self.rows("select 'abc' like 'a%', 'abc' like 'a_', 'a\nb' like 'a%', 'ABC' like 'abc', "
                                   "'abc' not like 'x%', null like 'a', 'a.c' like 'a.c', 'abc' like 'a' || '%'"),
                         [(1, 0, 1, 0, 1, None, 1, 1)])
        self.bad("select 1 like 'a'")
        self.bad("select 1 in (1, 'a')")

    def test_precedence(self):
        self.assertEqual(self.rows("select 1 or 0 and 0, not 1 = 2, 2 + 3 * 4, -2 * 3, 1 < 2 = 1"),
                         [(1, 1, 14, -6, 1)])
        self.assertEqual(self.rows("select 1 is null, null is not null, 1 is not null, 1 + null is null"),
                         [(0, 0, 1, 1)])

    def test_functions(self):
        self.assertEqual(self.rows("select upper('aé'), lower('ABÉ'), length('aé'), abs(-3), abs(-2.5), "
                                   "typeof(1), typeof(1.0), typeof('a'), typeof(null), coalesce(null, null, 3), "
                                   "upper(null), UPPER('x')"),
                         [("Aé", "abÉ", 2, 3, 2.5, "integer", "real", "text", "null", 3, None, "X")])
        self.bad("select upper(1)")
        self.bad("select upper('a', 'b')", "wrong number of arguments to UPPER")
        self.bad("select nope(1)", "no such function: nope")
        self.bad("select count(1, 2)", "wrong number of arguments to COUNT")
        self.bad("select sum(*)")
        self.bad("select 'a' || 1")
        self.assertEqual(self.rows("select 'a' || null, 'a' || 'b'"), [(None, "ab")])

    def test_like_pathological_and_edges(self):
        self.assertEqual(self.rows("select '' like '%', '' like '_', 'ab' like '%b', 'ab' like 'a%b%', "
                                   "'abab' like '%ab', 'a' like 'a%%'"), [(1, 0, 1, 1, 1, 1)])
        self.assertEqual(self.rows("select '" + "a" * 60 + "' like '" + "%a" * 20 + "%b'"), [(0,)])

    def test_deep_nesting_is_execution_error(self):
        self.bad("select " + "+".join(["1"] * 5000))

    def test_column_text(self):
        self.rows("select count(*), 1 +  /*c*/ 2 , 3 as x, 4 y")
        self.assertEqual(self.db.columns, ["count(*)", "1 +  /*c*/ 2", "x", "y"])


class DDLDML(Base):
    def setUp(self):
        super().setUp()
        self.db.execute("CREATE TABLE People (Id INTEGER PRIMARY KEY, Name TEXT NOT NULL, "
                        "Score REAL DEFAULT 1, Tag TEXT UNIQUE)")

    def test_create_errors(self):
        self.bad("create table PEOPLE (a integer)", "table already exists: PEOPLE")
        self.rows("create table if not exists people (a integer)")
        self.bad("create table x (a integer, A text)", "duplicate column name: A")
        self.bad("create table x (a integer primary key, b integer primary key)",
                 "multiple primary keys for table x")
        self.bad("create table x (a integer default 'a')",
                 "type mismatch for column a: expected INTEGER, got TEXT")
        self.bad("create table x (a integer default 1.5)")
        self.rows("create table x (a real default -1, b text default null, c integer default +2)")
        self.rows("insert into x (a) values (1)")
        self.assertEqual(self.rows("select * from x"), [(1.0, None, 2)])
        self.bad("drop table nope", "no such table: nope")
        self.rows("drop table if exists nope")
        self.rows("drop table PEOPLE")
        self.bad("select * from people", "no such table: people")

    def test_insert(self):
        self.rows("insert into people (name, id) values ('a', 1), ('b', 2)")
        self.assertEqual(self.rows("select * from people"), [(1, "a", 1.0, None), (2, "b", 1.0, None)])
        self.assertIsInstance(self.rows("select score from people")[0][0], float)
        self.assertEqual(self.db.columns, ["Score"])
        self.bad("insert into people values (1, 'x')", "expected 4 values, got 2")
        self.bad("insert into people (id, nope) values (1, 2)", "no such column: nope")
        self.bad("insert into people (id, ID) values (1, 2)", "duplicate column name: ID")
        self.bad("insert into people values (3, 3, 1, null)",
                 "type mismatch for column Name: expected TEXT, got INTEGER")
        self.bad("insert into people values (3.0, 'x', 1, null)",
                 "type mismatch for column Id: expected INTEGER, got REAL")
        self.bad("insert into people values (3, null, 1, null)", "NOT NULL constraint failed: People.Name")
        self.bad("insert into people values (null, 'x', 1, null)", "NOT NULL constraint failed: People.Id")
        self.bad("insert into people values (1, 'x', 1, null)", "UNIQUE constraint failed: People.Id")
        self.bad("insert into people (id, name) values (7, 'x'), (7, 'y')", "UNIQUE constraint failed: People.Id")
        self.assertEqual(len(self.rows("select * from people")), 2)
        self.rows("insert into people (id, name, tag) values (3, 'x', null), (4, 'y', null), (5, 'z', 'T')")
        self.bad("insert into people (id, name, tag) values (6, 'x', 't'), (7, 'y', 'T')",
                 "UNIQUE constraint failed: People.Tag")
        self.rows("insert into people (id, name, tag) values (6, 'x', 't')")
        self.bad("insert into people (id, name) values (9, 'a'), (10, upper(1))")
        self.bad("insert into people (id, name) values (9, zzz)", "no such column: zzz")
        self.bad("insert into people (id, name) values (9, count(*))", "misuse of aggregate function COUNT")
        self.bad("insert into people (id, name) values (9, nofn(1))", "no such function: nofn")

    def test_real_unique_collision(self):
        self.rows("create table r (a real unique)")
        self.rows("insert into r values (1)")
        self.bad("insert into r values (1.0)", "UNIQUE constraint failed: r.a")

    def test_update(self):
        self.rows("insert into people (id, name) values (1,'a'),(2,'b'),(3,'c')")
        self.rows("update people set id = id + 1")
        self.assertEqual(self.rows("select id from people"), [(2,), (3,), (4,)])
        self.bad("update people set id = 5", "UNIQUE constraint failed: People.Id")
        self.assertEqual(self.rows("select id from people"), [(2,), (3,), (4,)])
        self.rows("create table s (a integer, b integer)")
        self.rows("insert into s values (1, 2)")
        self.rows("update s set a = b, b = a")
        self.assertEqual(self.rows("select * from s"), [(2, 1)])
        self.bad("update s set a = 1, A = 2", "duplicate column name: A")
        self.bad("update s set c = 1", "no such column: c")
        self.bad("update s set a = 'x'")
        self.bad("update s set a = 1 where 'x'")
        self.rows("update s set a = 9 where null")
        self.assertEqual(self.rows("select * from s"), [(2, 1)])
        self.bad("update people set name = null", "NOT NULL constraint failed: People.Name")

    def test_delete_and_where(self):
        self.rows("create table s (a integer)")
        self.rows("insert into s values (0), (1), (null), (2)")
        self.rows("delete from s where a")
        self.assertEqual(self.rows("select a from s"), [(0,), (None,)])
        self.bad("delete from s where 'a'")
        self.rows("delete from s")
        self.assertEqual(self.rows("select a from s"), [])

    def test_columns_only_by_select(self):
        self.rows("select 1 as one")
        self.rows("insert into people (id, name) values (1, 'a')")
        self.assertEqual(self.db.columns, ["one"])
        self.bad("select nope")
        self.assertEqual(self.db.columns, ["one"])


class Select(Base):
    def setUp(self):
        super().setUp()
        self.db.executescript("""
            create table emp (id integer primary key, name text, dept integer, sal real);
            create table dept (id integer primary key, title text);
            insert into dept values (1, 'eng'), (2, 'ops'), (3, 'hr');
            insert into emp values (1, 'ann', 1, 10), (2, 'bob', 1, 20), (3, 'cy', 2, 5), (4, 'di', null, 7);
        """)

    def test_joins(self):
        self.assertEqual(self.rows("select e.name, d.title from emp e join dept d on e.dept = d.id"),
                         [("ann", "eng"), ("bob", "eng"), ("cy", "ops")])
        self.assertEqual(self.rows("select name, title from emp left outer join dept on emp.dept = dept.id"),
                         [("ann", "eng"), ("bob", "eng"), ("cy", "ops"), ("di", None)])
        self.assertEqual(self.rows("select d.*, e.id from dept d left join emp e on e.dept = d.id and e.sal > 15"),
                         [(1, "eng", 2), (2, "ops", None), (3, "hr", None)])
        self.assertEqual(self.db.columns, ["id", "title", "id"])
        self.bad("select id from emp join dept on 1", "ambiguous column name: id")
        self.bad("select emp.id from emp e", "no such column: emp.id")
        self.bad("select * from emp, dept", exc=SQLError)
        self.bad("select * from emp join emp on 1")
        self.bad("select * from emp a join dept a on 1")
        self.bad("select * from emp a join dept b on c.x = 1", "no such column: c.x")
        self.bad("select * from emp a join dept b on b.id = x.id join dept c on 1")

    def test_name_errors_on_empty_table(self):
        self.rows("create table z (a integer)")
        self.bad("select nope from z", "no such column: nope")

    def test_star_and_names(self):
        self.rows("select * from emp")
        self.assertEqual(self.db.columns, ["id", "name", "dept", "sal"])
        self.rows("select EMP.NAME, SAL * 2 from emp")
        self.assertEqual(self.db.columns, ["name", "SAL * 2"])
        self.assertEqual(self.rows("select 1 where 0"), [])
        self.assertEqual(self.rows("select 1 x where 1"), [(1,)])

    def test_group_by(self):
        self.assertEqual(self.rows("select dept, count(*), sum(sal), avg(sal), min(name), max(sal) from emp "
                                   "group by dept"),
                         [(1, 2, 30.0, 15.0, "ann", 20.0), (2, 1, 5.0, 5.0, "cy", 5.0),
                          (None, 1, 7.0, 7.0, "di", 7.0)])
        self.assertEqual(self.rows("select dept from emp group by dept having count(*) > 1"), [(1,)])
        self.assertEqual(self.rows("select count(*), sum(sal), avg(sal), min(sal), count(sal) from emp where 0"),
                         [(0, None, None, None, 0)])
        self.assertEqual(self.rows("select dept from emp where 0 group by dept"), [])
        self.assertEqual(self.rows("select count(dept), sum(id) from emp"), [(3, 10)])
        self.bad("select name, count(*) from emp")
        self.bad("select name from emp group by dept")
        self.bad("select count(*) from emp where count(*) > 1", "misuse of aggregate function COUNT")
        self.bad("select sum(count(*)) from emp")
        self.bad("select min(name + 1) from emp")
        self.assertEqual(self.rows("select dept + 1 from emp group by dept order by 1 desc"),
                         [(3,), (2,), (None,)])
        self.assertEqual(self.rows("select 1 from emp having 0"), [])
        self.rows("create table m (a integer, b text)")
        self.rows("insert into m values (1, 'a'), (2, 'b')")
        self.bad("select min(a) from m group by a having min(a) = 1 and min(b + 1)")
        self.assertEqual(self.rows("select sum(a), sum(a * 1.5), avg(a) from m"), [(3, 4.5, 1.5)])
        self.bad("select min(a), max(a + b) from m")

    def test_group_key_numeric_equal(self):
        self.rows("create table m (a real)")
        self.rows("insert into m values (1), (1.0), (null), (null)")
        self.assertEqual(self.rows("select a, count(*) from m group by a"), [(1.0, 2), (None, 2)])

    def test_order_limit_distinct(self):
        self.assertEqual(self.rows("select name from emp order by dept desc, name"),
                         [("cy",), ("ann",), ("bob",), ("di",)])
        self.assertEqual(self.rows("select name from emp order by dept, name desc"),
                         [("di",), ("bob",), ("ann",), ("cy",)])
        self.assertEqual(self.rows("select name n from emp order by n limit 2 offset 1"), [("bob",), ("cy",)])
        self.assertEqual(self.rows("select name, sal from emp order by 2"),
                         [("cy", 5.0), ("di", 7.0), ("ann", 10.0), ("bob", 20.0)])
        self.assertEqual(self.rows("select distinct dept from emp order by dept"), [(None,), (1,), (2,)])
        self.assertEqual(self.rows("select distinct dept from emp"), [(1,), (2,), (None,)])
        self.assertEqual(self.rows("select sal as dept from emp order by dept limit 1"), [(5.0,)])
        self.bad("select name from emp order by 2", "ORDER BY position 2 out of range")
        self.bad("select name from emp order by 0", "ORDER BY position 0 out of range")
        self.bad("select name from emp order by name, sal + name")
        self.assertEqual(self.rows("select id from emp order by dept desc"), [(3,), (1,), (2,), (4,)])
        self.assertEqual(self.rows("select name from emp limit 0"), [])

    def test_order_mixed_types(self):
        self.rows("create table m (a integer, b text)")
        self.rows("insert into m values (1, 'x'), (2, 'y')")
        self.bad("select a from m order by a + b")
        self.rows("create table n (a integer, b text)")
        self.rows("insert into n values (1, 'x'), (2, null)")
        self.bad("select a from n order by coalesce(b, 5)")


class Transactions(Base):
    def test_basic(self):
        self.db.execute("create table t (a integer)")
        self.db.execute("begin")
        self.assertTrue(self.db.in_transaction)
        self.db.executescript("insert into t values (1); create table u (a integer); drop table t")
        self.bad("begin transaction", "cannot start a transaction within a transaction")
        self.bad("insert into u values ('x')")
        self.assertTrue(self.db.in_transaction)
        self.db.execute("rollback transaction")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.rows("select * from t"), [])
        self.bad("select * from u")
        self.bad("commit", "no transaction is active")
        self.bad("rollback", "no transaction is active")
        self.db.execute("begin")
        self.db.execute("insert into t values (1)")
        self.db.execute("commit")
        self.assertEqual(self.rows("select * from t"), [(1,)])

    def test_close_rolls_back(self):
        self.db.execute("create table t (a integer)")
        self.db.execute("begin")
        self.db.execute("insert into t values (1)")
        self.db.close()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.rows("select * from t"), [])


class Persistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "db.mini")

    def test_roundtrip_and_format(self):
        db = connect(self.path)
        self.assertFalse(os.path.exists(self.path))
        db.executescript("create table T (A integer primary key, b real default 1.5 not null, c text unique);"
                         "insert into T (a, b, c) values (1, 2.0, 'é'), (2, 3, null);")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], "MINISQL 1")
        self.assertEqual(lines[-1], "")
        meta = json.loads(lines[1])
        self.assertEqual(meta["table"], "T")
        self.assertEqual(meta["rows"], 2)
        self.assertEqual(meta["columns"][1], {"name": "b", "type": "REAL", "primary_key": False,
                                              "not_null": True, "unique": False, "default": 1.5})
        self.assertEqual(lines[2], '[1, 2.0, "\\u00e9"]')
        db2 = connect(self.path)
        self.assertEqual(db2.execute("select * from t"), [(1, 2.0, "é"), (2, 3.0, None)])
        self.assertEqual(db2.columns, ["A", "b", "c"])
        self.assertIsInstance(db2.execute("select b from t")[0][0], float)
        with self.assertRaises(ExecutionError):
            db2.execute("insert into t (a, c) values (3, 'é')")
        db2.execute("insert into t (a) values (3)")
        self.assertEqual(connect(self.path).execute("select b from t where a = 3"), [(1.5,)])

    def test_empty_and_pathlike(self):
        open(self.path, "w").close()
        db = connect(pathlib.Path(self.path))
        db.execute("create table t (a integer)")
        with open(self.path) as f:
            self.assertIn("MINISQL 1", f.read())
        db.execute("drop table t")
        with open(self.path) as f:
            self.assertEqual(f.read(), "MINISQL 1\n")

    def test_transaction_writes(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        db.execute("begin")
        db.execute("insert into t values (1)")
        self.assertEqual(connect(self.path).execute("select * from t"), [])
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])
        db.execute("begin")
        db.execute("insert into t values (2)")
        db.close()
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_write_failure(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        with open(self.path) as f:
            before = f.read()
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("insert into t values (1)")
        self.assertEqual(os.listdir(self.tmp.name), ["db.mini"])
        with open(self.path) as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(db.execute("select * from t"), [])
        db.execute("begin")
        db.execute("insert into t values (1)")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(ExecutionError):
                db.execute("commit")
        self.assertTrue(db.in_transaction)
        db.execute("commit")
        self.assertEqual(connect(self.path).execute("select * from t"), [(1,)])

    def test_unreadable_path(self):
        with self.assertRaises(ExecutionError):
            connect(self.tmp.name)

    def test_rollback_needs_no_write(self):
        db = connect(self.path)
        db.execute("create table t (a integer)")
        db.execute("begin")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            db.execute("rollback")
        self.assertFalse(db.in_transaction)

    def test_corrupt(self):
        col = ('{"name": "a", "type": "INTEGER", "primary_key": false, "not_null": false, '
               '"unique": false, "default": null}')
        cases = ["garbage\n", "MINISQL 2\n", "MINISQL 1\n{bad\n",
                 'MINISQL 1\n{"table": "t", "columns": [%s], "rows": 2}\n[1]\n' % col,
                 'MINISQL 1\n{"table": "t", "columns": [%s], "rows": 1}\n[1, 2]\n' % col]
        for text in cases:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            with self.assertRaises(ExecutionError) as cm:
                connect(self.path)
            self.assertTrue(str(cm.exception).startswith("corrupt database file"), text)

    def test_reader_accepts_whitespace(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write('MINISQL 1\n{ "table" : "t", "columns": [ {"name":"a","type":"REAL","primary_key":false,'
                    '"not_null":false,"unique":false,"default":null} ], "rows": 1 }\n [ 1.0 ] \n')
        self.assertEqual(connect(self.path).execute("select a from t"), [(1.0,)])


if __name__ == "__main__":
    unittest.main()
