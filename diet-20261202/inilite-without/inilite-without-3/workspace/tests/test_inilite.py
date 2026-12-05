import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def err(text):
    with unittest.TestCase().assertRaises(ParseError) as cm:
        loads(text)
    return cm.exception.line, cm.exception.column


class ParsingTests(unittest.TestCase):
    def test_basic_and_global(self):
        c = loads("g=1\n[A.b]\nK = v ; c\nx=;y\ny = ;z\n")
        self.assertEqual(c.sections(), ["A.b"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.get("A.b", "k"), "v")
        self.assertEqual(c.get("A.b", "x"), ";y")
        self.assertEqual(c.get("A.b", "y"), "")
        self.assertEqual(c.keys("A.b"), ["K", "x", "y"])
        self.assertTrue(c.has("A.b", "k"))
        self.assertFalse(c.has("A", "g"))
        with self.assertRaises(KeyError):
            c.keys("nope")

    def test_crlf_bom_roundtrip(self):
        c = loads("\ufeff[a]\r\nk=1\r\n")
        self.assertEqual(dumps(c), "[a]\nk=1\n")
        t = "; c\n\n[a]  # x\n  \nk =  v\\\n   w # z\n"
        self.assertEqual(dumps(loads(t)), t)
        self.assertEqual(dumps(loads("")), "")
        self.assertEqual(loads("  \t\n").sections(), [])

    def test_join_and_continuation(self):
        c = loads("k = a\\\n   b\nm = x\n  y\n  z\nn =\n  q\nr = \"\"\n  s\n")
        self.assertEqual(c.get("", "k"), "ab")
        self.assertEqual(c.get("", "m"), "x\ny\nz")
        self.assertEqual(c.get("", "n"), "q")
        self.assertEqual(c.get("", "r"), "\ns")
        self.assertEqual(loads("k = a\\\\\n").get("", "k"), "a\\\\")
        self.assertEqual(loads("k = a\\").get("", "k"), "a")

    def test_merge_and_duplicates(self):
        c = loads("[a]\nx=1\n[b]\n[a]\ny=2\n")
        self.assertEqual(c.sections(), ["a", "b"])
        self.assertEqual(c.keys("a"), ["x", "y"])
        self.assertEqual(err("[a]\nx=1\n[a]\nX=2\n"), (4, 1))

    def test_quoted(self):
        c = loads('k = "a\\tb\\u0041\\ud83d\\ude00" ; c\n')
        self.assertEqual(c.get("", "k"), "a\tbA\U0001F600")
        loads('k = "a" ;x')
        self.assertEqual(err('k = "a";x'), (1, 8))
        self.assertEqual(err('k = "a'), (1, 5))
        self.assertEqual(err('k = "a\\q"'), (1, 7))
        self.assertEqual(err('k = "\\ud83d"'), (1, 6))
        self.assertEqual(err('k = "\\u12"'), (1, 6))
        self.assertEqual(loads("k = C:\\dir \"x\"").get("", "k"), 'C:\\dir "x"')

    def test_errors(self):
        self.assertEqual(err("\n[a b]"), (2, 2))
        self.assertEqual(err("[a"), (1, 1))
        self.assertEqual(err("[a] x"), (1, 5))
        self.assertEqual(err("novalue"), (1, 1))
        self.assertEqual(err("b d = 1"), (1, 1))
        self.assertEqual(err("[a]\n  x"), (2, 3))
        self.assertEqual(err("k=1\n# c\n  x"), (3, 3))
        self.assertEqual(str(ParseError("m", 2, 3)), "2:3: m")
        self.assertEqual(loads("k=1\n  [a]\n  b=c").get("", "k"), "1\n[a]\nb=c")


class GetterTests(unittest.TestCase):
    def test_inherit_and_default(self):
        c = loads("[a]\nx=1\n[a.b.c]\ny=2\n")
        self.assertEqual(c.get("a.b.c", "x"), "1")
        self.assertEqual(c.get("a.b.c", "zz", None), None)
        self.assertEqual(c.get("a", "y", "d"), "d")
        with self.assertRaises(KeyError):
            c.get("a", "y")
        self.assertEqual(loads("g=1").get("a", "g", "d"), "d")

    def test_int_bool_list(self):
        c = loads("a=1_000\nb=007\nc=-0x_1\nd=0xF_f\ne= 1\nf=1__0\nt=YES\nu=y\n"
                  'l = a "b c" d, ,"", "x,y"\nz=\nq="a, b"\n')
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "d"), 255)
        self.assertEqual(c.getint("", "e"), 1)  # unquoted value is trimmed
        with self.assertRaises(ValueError):
            c.getint("", "c")
        with self.assertRaises(ValueError):
            c.getint("", "f", 5)
        self.assertEqual(c.getint("", "missing", 5), 5)
        self.assertTrue(c.getbool("", "t"))
        with self.assertRaises(ValueError):
            c.getbool("", "u", True)
        self.assertEqual(c.getlist("", "l"), ["a b c d", "", "x,y"])
        self.assertEqual(c.getlist("", "z"), [])
        self.assertEqual(c.getlist("", "q"), ["a", "b"])
        with self.assertRaises(ValueError):
            loads('k = a "b').getlist("", "k")
        with self.assertRaises(ValueError):
            loads('k = a "\\q"').getlist("", "k")

    def test_interpolation(self):
        c = loads("g=G\n[a]\nx=1\n[a.b]\ny=${x}-$$-${:g}-${a:x}\nz=${z2}\nz2=${z}\n"
                  "bad=$x\nun=${x\nmiss=${nope}\nx2=${x2}\n")
        self.assertEqual(c.get("a.b", "y"), "1-$-G-1")
        self.assertEqual(c.get("a.b", "y", raw=True), "${x}-$$-${:g}-${a:x}")
        for k in ("z", "bad", "un", "miss", "x2"):
            with self.assertRaises(InterpolationError):
                c.get("a.b", k, "default")
        c = loads("[a]\nx=1\n[a.b]\nx=${x}\n")
        with self.assertRaises(InterpolationError):
            c.get("a.b", "x")
        # ${y} resolves in the section where x was found ([a]), not [a.b]
        with self.assertRaises(InterpolationError):
            loads("[a]\nx=${y}\n[a.b]\ny=2").get("a.b", "x")


class SetTests(unittest.TestCase):
    def test_replace_and_insert(self):
        c = loads("g=1\n[a]\nK = x\\\n y\n; c\n[b]\n[a]\nm=1\n")
        c.set("a", "k", "new")
        c.set("a", "n", "")
        c.set("b", "q", "1")
        c.set("", "h", "2")
        self.assertEqual(dumps(c), "g=1\nh = 2\n[a]\nK = new\n; c\n[b]\nq = 1\n[a]\nm=1\nn =\n")
        c2 = loads("")
        c2.set("", "a", "1")
        c2.set("s", "b", "2")
        c2.set("s", "C", "3")
        self.assertEqual(dumps(c2), "a = 1\n\n[s]\nb = 2\nC = 3\n")
        c3 = loads("[x]\n\n")
        c3.set("y", "k", "v")
        self.assertEqual(dumps(c3), "[x]\n\n[y]\nk = v\n")
        c4 = loads("# only")
        c4.set("", "k", "v")
        self.assertEqual(dumps(c4), "k = v\n# only\n")

    def test_encoding_roundtrip(self):
        c = loads("")
        vals = ["", " a", "a ", 'q"q', "a;b", "#", "\\", "a\nb", "\t", "\x01\x7f",
                "$x ${y}", "plain", "é\u2028"]
        for i, v in enumerate(vals):
            c.set("s", f"k{i}", v)
        c = loads(dumps(c))
        self.assertEqual(c.get("s", "k9", raw=True), "\x01\x7f")
        for i, v in enumerate(vals):
            self.assertEqual(c.get("s", f"k{i}"), v)
        self.assertIn('"\\u0001\\u007f"', dumps(c))

    def test_set_errors(self):
        c = loads("")
        with self.assertRaises(TypeError):
            c.set("a", "k", 1)
        with self.assertRaises(ValueError):
            c.set("a b", "k", "v")
        with self.assertRaises(ValueError):
            c.set("a", "-k", "v")


if __name__ == "__main__":
    unittest.main()
