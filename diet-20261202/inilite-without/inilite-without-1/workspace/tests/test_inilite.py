import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def perr(text):
    with unittest.TestCase().assertRaises(ParseError) as cm:
        loads(text)
    return cm.exception.line, cm.exception.column


class ParseTests(unittest.TestCase):
    def test_basic(self):
        c = loads("\ufeffg=1\r\n[a.b]\r\nKey = v ; c\r\n")
        self.assertEqual(c.sections(), ["a.b"])
        self.assertEqual(c.get("", "G"), "1")
        self.assertEqual(c.keys("a.b"), ["Key"])
        self.assertEqual(c.get("a.b", "key"), "v")
        self.assertEqual(dumps(c), "g=1\n[a.b]\nKey = v ; c\n")
        with self.assertRaises(KeyError):
            c.keys("zz")

    def test_roundtrip(self):
        t = "; c\n\n[a]\nx = 1 \\\n  2\n  more\n\n[b] # hi\ny=\"q\" ;z\n"
        self.assertEqual(dumps(loads(t)), t)
        self.assertEqual(loads(t).get("a", "x"), "1 2\nmore")
        self.assertEqual(loads("  \n\t").sections(), [])

    def test_values(self):
        c = loads('a=;x\nb = ;x\nc="a\\u00e9\\ud83d\\ude00\\n" #c\nd=C:\\dir\ne = "a" ;x\nf=x#y\ng=x #y\n')
        self.assertEqual(c.get("", "a"), ";x")
        self.assertEqual(c.get("", "b"), "")
        self.assertEqual(c.get("", "c"), "a\u00e9\U0001F600\n")
        self.assertEqual(c.get("", "d"), "C:\\dir")
        self.assertEqual(c.get("", "e"), "a")
        self.assertEqual(c.get("", "f"), "x#y")
        self.assertEqual(c.get("", "g"), "x")

    def test_empty_first_fragment_dropped(self):
        c = loads("a =\n  x\n  y\nb = ;c\n  z\n")
        self.assertEqual(c.get("", "a"), "x\ny")
        self.assertEqual(c.get("", "b"), "z")

    def test_errors(self):
        self.assertEqual(perr("[a b]"), (1, 2))
        self.assertEqual(perr("\n[ab"), (2, 1))
        self.assertEqual(perr("[ab] x"), (1, 6))
        self.assertEqual(perr("novalue"), (1, 1))
        self.assertEqual(perr("a b=1"), (1, 1))
        self.assertEqual(perr("a=1\nA=2"), (2, 1))
        self.assertEqual(perr("[s]\na=1\n[s]\nA=2"), (4, 1))
        self.assertEqual(perr("  x"), (1, 3))
        self.assertEqual(perr("a=1\n\n  x"), (3, 3))
        self.assertEqual(perr("a=1\n;c\n  x"), (3, 3))
        self.assertEqual(perr('a="x'), (1, 3))
        self.assertEqual(perr('a="a";x'), (1, 6))
        self.assertEqual(perr('a="\\q"'), (1, 4))
        self.assertEqual(perr('a="\\ud800"'), (1, 4))
        self.assertEqual(perr('a="\\u12"'), (1, 4))
        self.assertEqual(perr("a b\\\nc=1"), (1, 1))
        self.assertEqual(str(ParseError("m", 3, 4)), "3:4: m")
        self.assertTrue(issubclass(ParseError, ValueError))
        self.assertFalse(issubclass(InterpolationError, ValueError))

    def test_backslash_join(self):
        c = loads("a = 1 \\\n   2 ; x \\\n  3\nb=\\\\\nc=4\\")
        self.assertEqual(c.get("", "a"), "1 2")
        self.assertEqual(c.get("", "b"), "\\\\")
        self.assertEqual(c.get("", "c"), "4")


class GetTests(unittest.TestCase):
    def test_inherit_and_default(self):
        c = loads("[a]\nx=1\n[a.b.c]\ny=2\n[]".replace("[]", ""))
        self.assertEqual(c.get("a.b.c", "x"), "1")
        self.assertEqual(c.get("q", "x", None), None)
        self.assertEqual(c.get("a", "y", "d"), "d")
        with self.assertRaises(KeyError):
            c.get("a", "y")
        g = loads("x=1\n[a]\n")
        with self.assertRaises(KeyError):
            g.get("a", "x")
        self.assertFalse(c.has("a.b.c", "x"))

    def test_getint(self):
        c = loads("a=1_000\nb=007\nc=-0x_f\nd=0xF_f\ne= 1\nf=1__0\ng=+5\nh=-0X1f\ni=1_\n")
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "g"), 5)
        self.assertEqual(c.getint("", "h"), -31)
        self.assertEqual(c.getint("", "d"), 255)
        for k in "cfi":
            with self.assertRaises(ValueError):
                c.getint("", k, 3)
        self.assertEqual(c.getint("", "e"), 1)  # parser strips whitespace
        self.assertEqual(c.getint("", "zz", 3), 3)
        c.set("", "w", " 1")
        with self.assertRaises(ValueError):
            c.getint("", "w")

    def test_getbool(self):
        c = loads("a=YES\nb=off\nc=2\n")
        self.assertIs(c.getbool("", "a"), True)
        self.assertIs(c.getbool("", "b"), False)
        with self.assertRaises(ValueError):
            c.getbool("", "c", True)

    def test_getlist(self):
        c = loads('a=x, y ,,z\nb=a "b c" d, "", "x,y"\nc="a, b"\nd=\ne=\\"x\nf=a\\b, "\\q"\n')
        self.assertEqual(c.getlist("", "a"), ["x", "y", "z"])
        self.assertEqual(c.getlist("", "b"), ["a b c d", "", "x,y"])
        self.assertEqual(c.getlist("", "c"), ["a", "b"])
        self.assertEqual(c.getlist("", "d"), [])
        for k in "ef":
            with self.assertRaises(ValueError):
                c.getlist("", k)

    def test_interpolation(self):
        c = loads("g=G\n[a]\nx=1\ny=${x}-${:g}-$$-${a:x}\n[a.b]\nz=${y}\n"
                  "bad=$x\nun=${x\nmiss=${nope}\n[c]\np=${q}\nq=${p}\n")
        self.assertEqual(c.get("a", "y"), "1-G-$-1")
        self.assertEqual(c.get("a.b", "z"), "1-G-$-1")
        self.assertEqual(c.get("a", "y", raw=True), "${x}-${:g}-$$-${a:x}")
        for s, k in (("a.b", "bad"), ("a.b", "un"), ("a.b", "miss"), ("c", "p")):
            with self.assertRaises(InterpolationError):
                c.get(s, k, "dflt")
        d = loads("[a]\nx=1\n[a.b]\nx=${x}\n")
        with self.assertRaises(InterpolationError):
            d.get("a.b", "x")
        self.assertEqual(loads("a=${b}\n").get("", "z", "${b}"), "${b}")


class SetTests(unittest.TestCase):
    def test_replace(self):
        c = loads("[s]\nKey = 1 \\\n 2\n  3\nother=1\n")
        c.set("s", "key", "n")
        self.assertEqual(dumps(c), "[s]\nKey = n\nother=1\n")
        c.set("s", "other", "")
        self.assertEqual(dumps(c), "[s]\nKey = n\nother =\n")

    def test_new_key(self):
        c = loads("a=1\n[s]\nx=1\\\n 2\n; c\n[t]\n[s]\n")
        c.set("s", "y", "v")
        c.set("t", "z", "w")
        c.set("", "g", "1")
        self.assertEqual(dumps(c), "a=1\ng = 1\n[s]\nx=1\\\n 2\ny = v\n; c\n[t]\nz = w\n[s]\n")
        e = Config("")
        e.set("", "k", "v")
        self.assertEqual(dumps(e), "k = v\n")
        f = loads("; hi")
        f.set("", "k", "v")
        self.assertEqual(dumps(f), "k = v\n; hi\n")

    def test_new_section(self):
        e = Config("")
        e.set("a", "k", "v")
        self.assertEqual(dumps(e), "[a]\nk = v\n")
        e.set("b", "k", "v")
        self.assertEqual(dumps(e), "[a]\nk = v\n\n[b]\nk = v\n")
        f = loads("x=1\n\n")
        f.set("b", "k", "v")
        self.assertEqual(dumps(f), "x=1\n\n[b]\nk = v\n")
        g = loads("x=1\\")
        g.set("b", "k", "v")
        self.assertEqual(dumps(g), "x=1\\\n\n[b]\nk = v\n")

    def test_quoting_roundtrip(self):
        c = Config("")
        vals = ["", " a", "a ", 'q"q', "a\\b", "a;b", "a#b", "l1\nl2", "t\tx", "\x01\x7f", "$x ${y}", "é", "plain"]
        for i, v in enumerate(vals):
            c.set("s", "k%d" % i, v)
        c2 = loads(dumps(c))
        for i, v in enumerate(vals):
            self.assertEqual(c2.get("s", "k%d" % i, raw=True), v.replace("$", "$$") if False else v.replace("$", "$$"))
            self.assertEqual(c2.get("s", "k%d" % i, raw=True), c.get("s", "k%d" % i, raw=True))
        c.set("s", "d", "a $$ b")
        self.assertEqual(c.get("s", "d"), "a $$ b")
        self.assertIn('k7 = "l1\\nl2"', dumps(c))
        self.assertIn('k9 = "\\u0001\\u007f"', dumps(c))

    def test_validation(self):
        c = Config("")
        with self.assertRaises(TypeError):
            c.set("a", "k", 1)
        with self.assertRaises(ValueError):
            c.set("a b", "k", "v")
        with self.assertRaises(ValueError):
            c.set("a", "k k", "v")


if __name__ == "__main__":
    unittest.main()
