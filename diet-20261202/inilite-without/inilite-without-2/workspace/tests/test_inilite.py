import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def perr(text):
    with unittest.TestCase().assertRaises(ParseError) as cm:
        loads(text)
    return cm.exception


class ParseTests(unittest.TestCase):
    def test_basic_and_global(self):
        c = loads("\ufeffg = 1\r\n[a.b]\r\nKey = v ; c\r\n[a.b]\r\nx=;y\r\nz = ;y\n")
        self.assertEqual(c.sections(), ["a.b"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.keys("a.b"), ["Key", "x", "z"])
        self.assertEqual(c.get("a.b", "KEY"), "v")
        self.assertEqual(c.get("a.b", "x"), ";y")
        self.assertEqual(c.get("a.b", "z"), "")
        self.assertFalse(c.has("a", "key"))
        with self.assertRaises(KeyError):
            c.keys("nope")

    def test_empty(self):
        for t in ("", "  \n\t\n", "; c\n"):
            self.assertEqual(loads(t).sections(), [])

    def test_errors(self):
        for text, line, col in [
            ("[a b]", 1, 2), ("[ab", 1, 1), ("[a] x", 1, 5), ("[a];x\n", 1, 4),
            ("novalue", 1, 1), ("k=1\n\n-k=v", 3, 1), ("=v", 1, 1),
            ("k=1\nK=2", 2, 1), ("  x", 1, 3), ("k=1\n;c\n  x", 3, 3),
            ('k="a";x', 1, 6), ('k="a', 1, 3), ('k="\\q"', 1, 4),
            ('k="\\u12"', 1, 4), ('k="\\ud800"', 1, 4), ('k="\\udc00"', 1, 4),
            ("[a]\n[b]\n  x", 3, 3),
        ]:
            e = perr(text)
            self.assertEqual((e.line, e.column), (line, col), text)
            self.assertEqual(str(e).split(":")[:2], [str(line), str(col)])

    def test_quoted(self):
        c = loads('k = "a\\tb\\u0041\\uD83D\\ude00\\"\\\\" ; c\nj="a" ;x\n')
        self.assertEqual(c.get("", "k"), 'a\tbA\U0001F600"\\')
        self.assertEqual(c.get("", "j"), "a")
        self.assertEqual(loads("k=C:\\dir \"x\"").get("", "k"), 'C:\\dir "x"')

    def test_continuation(self):
        c = loads("k = a\n  b\n\tc\nj =\n  x\nm = ; c\n  y\nn = 1\\\n   2 ; c\\\n  3\n")
        self.assertEqual(c.get("", "k"), "a\nb\nc")
        self.assertEqual(c.get("", "j"), "x")
        self.assertEqual(c.get("", "m"), "y")
        self.assertEqual(c.get("", "n"), "12")
        c = loads("k = a\n  [s]\n   x = y\n")
        self.assertEqual(c.get("", "k"), "a\n[s]\nx = y")
        self.assertEqual(loads("k = a\\").get("", "k"), "a")
        self.assertEqual(loads("k = a\\\\\\").get("", "k"), "a\\\\")  # odd -> dropped one

    def test_roundtrip(self):
        t = "; hi\n\n" +"[a]\nx = 1 \\\n  2\n\n  # c\n[b]\ny=\"q\"\n"
        self.assertEqual(dumps(loads(t)), t)
        self.assertEqual(dumps(loads("\ufeffa=1\r\nb=2")), "a=1\nb=2")


class GetTests(unittest.TestCase):
    def test_inherit_default(self):
        c = loads("[a]\nx=1\n[a.b.c]\ny=2\n[q]\n")
        self.assertEqual(c.get("a.b.c", "x"), "1")
        self.assertEqual(c.get("a.b.c", "Y"), "2")
        self.assertEqual(c.get("z.w", "x", None), None)
        self.assertEqual(c.getint("q", "x", 5), 5)
        with self.assertRaises(KeyError):
            c.get("q", "x")
        g = loads("x=1\n")
        with self.assertRaises(KeyError):
            g.get("a", "x")

    def test_getint(self):
        c = loads("a=1_000\nb=007\nc=-0x1F\nd=1__0\ne= \nf=1 2\ng=\nh=+5\ni=0x\n")
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "c"), -31)
        self.assertEqual(c.getint("", "h"), 5)
        for k in "defgi":
            with self.assertRaises(ValueError):
                c.getint("", k, 3)

    def test_getbool(self):
        c = loads("a=Yes\nb=OFF\nc=2\nd=\"\\ttrue\"\n")
        self.assertIs(c.getbool("", "a"), True)
        self.assertIs(c.getbool("", "b"), False)
        for k in "cd":
            with self.assertRaises(ValueError):
                c.getbool("", k, True)

    def test_getlist(self):
        c = loads('a = x, "b,c" ,, d e\nb = a "b c" d\nc=\nd="a, b"\ne = x, ""\nf="\\"u"\ng=a,"b\n')
        self.assertEqual(c.getlist("", "a"), ["x", "b,c", "d e"])
        self.assertEqual(c.getlist("", "b"), ["a b c d"])
        self.assertEqual(c.getlist("", "c"), [])
        self.assertEqual(c.getlist("", "d"), ["a", "b"])
        self.assertEqual(c.getlist("", "e"), ["x", ""])
        with self.assertRaises(ValueError):
            c.getlist("", "g")
        self.assertEqual(loads('k = "a\\n b"\n').getlist("", "k"), ["a\n b"])
        self.assertEqual(loads('k = a,\n  b\n').getlist("", "k"), ["a", "b"])

    def test_interpolation(self):
        g = loads("g=G\n[a]\nx=1\ny=${x}-$$-${b:z}-${:g}\n[b]\nz=2\n[a.s]\nw=${x}\n"
                  "[c]\nbad=$x\nun=${x\nmiss=${nope}\nc1=${c2}\nc2=${c1}\n")
        self.assertEqual(g.get("a", "y"), "1-$-2-G")
        self.assertEqual(g.get("a.s", "w"), "1")
        self.assertEqual(g.get("a", "y", raw=True), "${x}-$$-${b:z}-${:g}")
        for k in ("bad", "un", "miss", "c1"):
            with self.assertRaises(InterpolationError):
                g.get("c", k, "default")
        cyc = loads("[a]\nx=1\n[a.b]\nx=${x}\n")
        with self.assertRaises(InterpolationError):
            cyc.get("a.b", "x")


class SetTests(unittest.TestCase):
    def test_replace_and_insert(self):
        c = loads("; top\n[a]\nK = 1 \\\n  2\n  more\nz=3\n[b]\n")
        c.set("a", "k", "new")
        c.set("a", "n", "v")
        c.set("b", "m", "w")
        self.assertEqual(dumps(c), "; top\n[a]\nK = new\nz=3\nn = v\n[b]\nm = w\n")
        c.set("c.d", "x", "")
        self.assertTrue(dumps(c).endswith("m = w\n\n[c.d]\nx =\n"))
        c.set("", "g", "1")
        self.assertTrue(dumps(c).startswith("g = 1\n; top\n"))
        c.set("", "h", "2")
        self.assertTrue(dumps(c).startswith("g = 1\nh = 2\n; top\n"))

    def test_text_edge(self):
        c = loads("")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "[s]\nk = v\n")
        c = loads("a=1\n\n")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "a=1\n\n[s]\nk = v\n")

    def test_quoting_roundtrip(self):
        for v in ["", " a", "a ", "a;b", "#", 'q"q', "b\\s", "l\nl", "\x01\x7f", "$x", "${y}", "$$",
                  "\U0001F600", "a b"]:
            c = loads("")
            c.set("s", "k", v)
            c2 = loads(dumps(c))
            self.assertEqual(c2.get("s", "k", raw=False) if "$" not in v else c2.get("s", "k", raw=True)
                             .replace("$$", "$"), v)
            self.assertEqual(dumps(c2), dumps(c))
        c = loads("")
        c.set("s", "k", "a\n\x01")
        self.assertEqual(dumps(c), '[s]\nk = "a\\n\\u0001"\n')

    def test_errors(self):
        c = loads("")
        with self.assertRaises(TypeError):
            c.set("s", "k", 1)
        with self.assertRaises(ValueError):
            c.set("s s", "k", "v")
        with self.assertRaises(ValueError):
            c.set("s", "k k", "v")


if __name__ == "__main__":
    unittest.main()
