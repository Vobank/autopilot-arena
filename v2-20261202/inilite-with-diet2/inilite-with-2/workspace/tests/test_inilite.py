import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def perr(text):
    try:
        loads(text)
    except ParseError as e:
        return (e.line, e.column)
    raise AssertionError("no ParseError for %r" % text)


class ParseTests(unittest.TestCase):
    def test_basic_and_roundtrip(self):
        t = "g = 1\n; c\n[a.b]\nK = v ; x\n\n  \n[a.b]\nz=2\n"
        c = loads(t)
        self.assertEqual(dumps(c), t)
        self.assertEqual(c.sections(), ["a.b"])
        self.assertEqual(c.keys("a.b"), ["K", "z"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.get("a.b", "k"), "v")

    def test_bom_crlf(self):
        c = loads("\ufeff[a]\r\nk=1\r\n")
        self.assertEqual(dumps(c), "[a]\nk=1\n")
        self.assertEqual(loads("k=a\rb").get("", "k"), "a\rb")

    def test_empty(self):
        for t in ("", "  \n\t\n"):
            self.assertEqual(loads(t).sections(), [])
            self.assertEqual(dumps(loads(t)), t)

    def test_values(self):
        c = loads('a=;x\nb = ;x\nc = C:\\dir\nd = "a\\tb\\u0041\\ud83d\\ude00" ;z\n'
                  'e = x#y # z\nf="a" ;x\ng = "q"\n')
        self.assertEqual(c.get("", "a"), ";x")
        self.assertEqual(c.get("", "b"), "")
        self.assertEqual(c.get("", "c"), "C:\\dir")
        self.assertEqual(c.get("", "d"), "a\tbA\U0001F600")
        self.assertEqual(c.get("", "e"), "x#y")
        self.assertEqual(c.get("", "f"), "a")

    def test_continuation(self):
        c = loads("k =\n  a\n  b\nm = 1 \\\n   2\n")
        self.assertEqual(c.get("", "k"), "a\nb")
        self.assertEqual(c.get("", "m"), "1 2")
        self.assertEqual(loads("k = a\\").get("", "k"), "a")
        self.assertEqual(loads("k = a\\\\\nb=1").get("", "k"), "a\\\\")
        self.assertEqual(loads("k = a ;c \\\n b=1").get("", "k"), "a")
        self.assertEqual(loads("k = a\n [x]\n").get("", "k"), "a\n[x]")

    def test_errors(self):
        self.assertEqual(perr("[a b]"), (1, 2))
        self.assertEqual(perr("[a"), (1, 1))
        self.assertEqual(perr("x=1\n[a] x"), (2, 5))
        self.assertEqual(perr("novalue"), (1, 1))
        self.assertEqual(perr("a b = 1"), (1, 1))
        self.assertEqual(perr("a=1\n[s]\nA=2\n[s]\nb=1\nB=3"), (6, 1))
        self.assertEqual(perr("  x"), (1, 3))
        self.assertEqual(perr("a=1\n\n  x"), (3, 3))
        self.assertEqual(perr('a="abc'), (1, 3))
        self.assertEqual(perr('a="a";x'), (1, 6))
        self.assertEqual(perr('a="a\\q"'), (1, 5))
        self.assertEqual(perr('a="\\ud800"'), (1, 4))
        self.assertEqual(perr('a="\\u12"'), (1, 4))
        with self.assertRaises(ParseError) as cm:
            loads("a=1\n=x")
        self.assertEqual(str(cm.exception), "2:1: " + cm.exception.message)
        self.assertIsInstance(cm.exception, ValueError)

    def test_lone_backslash_line(self):
        self.assertEqual(perr("\\"), (1, 1))
        self.assertEqual(loads("\\\n[a]\n").sections(), ["a"])

    def test_logical_line_columns(self):
        self.assertEqual(perr('a = \\\n"x" y'), (1, 9))


class GetTests(unittest.TestCase):
    def test_inherit_and_default(self):
        c = loads("[a]\nx=1\n[a.b.c]\ny=2\n")
        self.assertEqual(c.get("a.b.c", "X"), "1")
        self.assertIsNone(c.get("a.b.c", "nope", None))
        with self.assertRaises(KeyError):
            c.get("a.b.c", "nope")
        with self.assertRaises(KeyError):
            c.keys("zz")
        self.assertFalse(c.has("a.b.c", "x"))

    def test_getint(self):
        c = loads("a=1_000\nb=007\nc=-0x1F\nd=1__0\ne=\" 5\"\nf=1_\ng=0x\nh=\u0663\n")
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "c"), -31)
        for k in "defgh":
            with self.assertRaises(ValueError):
                c.getint("", k, 5)
        self.assertEqual(c.getint("", "zz", 5), 5)

    def test_getbool(self):
        c = loads("a=YES\nb=Off\nc=2\n")
        self.assertTrue(c.getbool("", "a"))
        self.assertFalse(c.getbool("", "b"))
        with self.assertRaises(ValueError):
            c.getbool("", "c", True)

    def test_getlist(self):
        c = loads('a = x, "y,z" ,, "" , p "q r" s\nb=\nc="a, b"\ne=a,"b\n')
        self.assertEqual(c.getlist("", "a"), ["x", "y,z", "", "p q r s"])
        self.assertEqual(c.getlist("", "b"), [])
        self.assertEqual(c.getlist("", "c"), ["a", "b"])
        with self.assertRaises(ValueError):
            c.getlist("", "e", [])

    def test_interpolation(self):
        c = loads("g=G\n[a]\nx=1\n[a.b]\ny=${x}$$${:g}${a:x}\nz=${z}\nq=$\nr=${nope}\n"
                  "s=${t}\nt=${s}\nu=${\n")
        self.assertEqual(c.get("a.b", "y"), "1$G1")
        self.assertEqual(c.get("a.b", "y", raw=True), "${x}$$${:g}${a:x}")
        for k in "zqrstu":
            with self.assertRaises(InterpolationError):
                c.get("a.b", k, "d")
        c = loads("[a]\nx=1\n[a.b]\nx=${x}\n")
        with self.assertRaises(InterpolationError):
            c.get("a.b", "x")
        self.assertFalse(issubclass(InterpolationError, ValueError))
        self.assertEqual(c.get("a", "zz", "${x}"), "${x}")


class SetTests(unittest.TestCase):
    def test_replace_and_insert(self):
        c = loads("a=1\n\n[s]\nK = v\n  more\nL=2\n\n[t]\n")
        c.set("s", "k", "new")
        c.set("s", "M", "m")
        c.set("t", "z", "")
        c.set("", "g", "top")
        c.set("u", "w", "1")
        self.assertEqual(
            dumps(c),
            "a=1\ng = top\n\n[s]\nK = new\nL=2\nM = m\n\n[t]\nz =\n\n[u]\nw = 1\n")

    def test_new_section_spacing(self):
        c = loads("")
        c.set("a", "k", "v")
        self.assertEqual(dumps(c), "[a]\nk = v\n")
        c = loads("x=1")
        c.set("a", "k", "v")
        self.assertEqual(dumps(c), "x=1\n\n[a]\nk = v\n")

    def test_continuation_replaced_and_dangling(self):
        c = loads("k = 1\\\n 2\nj=3\\")
        c.set("", "k", "x")
        c.set("", "n", "y")
        self.assertEqual(dumps(c), "k = x\nj=3\nn = y\n")

    def test_trailing_join_before_final_newline(self):
        c = loads("[a]\nk=1 \\\n")
        c.set("a", "j", "2")
        self.assertEqual(dumps(c), "[a]\nk=1 \nj = 2\n")

    def test_quoting_roundtrip(self):
        for v in ["", " a", "a ", 'q"q', "a;b", "a#b", "c\\d", "l\nl",
                  "\x01\x7f", "$x", "${y}", "\t", "\u00e9"]:
            c = loads("")
            c.set("s", "k", v)
            self.assertEqual(loads(dumps(c)).get("s", "k"), v)
            self.assertEqual(c.get("s", "k"), v)
        c = loads("")
        c.set("", "k", "$x")
        self.assertEqual(dumps(c), "k = $$x\n")
        self.assertEqual(c.get("", "k"), "$x")
        c.set("", "k", "a\x01")
        self.assertEqual(dumps(c), 'k = "a\\u0001"\n')

    def test_validation(self):
        c = loads("")
        with self.assertRaises(TypeError):
            c.set("a", "k", 1)
        with self.assertRaises(ValueError):
            c.set("a b", "k", "v")
        with self.assertRaises(ValueError):
            c.set("a", "k k", "v")


if __name__ == "__main__":
    unittest.main()
