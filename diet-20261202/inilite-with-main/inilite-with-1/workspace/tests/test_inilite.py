import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def err(text):
    with_err = None
    try:
        loads(text)
    except ParseError as e:
        with_err = e
    assert with_err is not None, f"no error for {text!r}"
    return with_err.line, with_err.column


class ParseTests(unittest.TestCase):
    def test_basic(self):
        c = loads("g=1\n[a.b]\nK = v ; c\n[a.b]\nx=\"q\\u00e9\\n\" # z\n")
        self.assertEqual(c.sections(), ["a.b"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.keys("a.b"), ["K", "x"])
        self.assertEqual(c.get("a.b", "k"), "v")
        self.assertEqual(c.get("a.b", "x"), "q\u00e9\n")

    def test_empty_and_bom_crlf(self):
        self.assertEqual(loads("").sections(), [])
        self.assertEqual(loads("  \n\t").sections(), [])
        c = loads("\ufeff[a]\r\nk=1\r\n")
        self.assertEqual(dumps(c), "[a]\nk=1\n")
        self.assertEqual(c.get("a", "k"), "1")

    def test_unquoted_comments(self):
        c = loads("a=;x\nb = ;x\nc=x;y #z\nd=x ;y\ne=C:\\dir\nf=a\"b\n")
        self.assertEqual(c.get("", "a"), ";x")
        self.assertEqual(c.get("", "b"), "")
        self.assertEqual(c.get("", "c"), "x;y")
        self.assertEqual(c.get("", "d"), "x")
        self.assertEqual(c.get("", "e"), "C:\\dir")
        self.assertEqual(c.get("", "f"), 'a"b')

    def test_continuation_and_join(self):
        c = loads("k = a\n  b\n\t\"c\"\nj = x \\\n   y\nm =\n  z\n")
        self.assertEqual(c.get("", "k"), "a\nb\nc")
        self.assertEqual(c.get("", "j"), "x y")
        self.assertEqual(c.get("", "m"), "z")
        self.assertEqual(loads("a=1\\").get("", "a"), "1")
        self.assertEqual(loads("a=1\\\\\nb=2").get("", "a"), "1\\\\")

    def test_errors(self):
        self.assertEqual(err("[a b]"), (1, 2))
        self.assertEqual(err("\n[a"), (2, 1))
        self.assertEqual(err("[a] x"), (1, 5))
        self.assertEqual(err("novalue"), (1, 1))
        self.assertEqual(err("a b=1"), (1, 1))
        self.assertEqual(err("a=1\n\nA=2"), (3, 1))
        self.assertEqual(err("[s]\na=1\n[s]\nA=1"), (4, 1))
        self.assertEqual(err("  x"), (1, 3))
        self.assertEqual(err("a=1\n; c\n  x"), (3, 3))
        self.assertEqual(err('a="x'), (1, 3))
        self.assertEqual(err('a="x\\q"'), (1, 5))
        self.assertEqual(err('a="\\ud800"'), (1, 4))
        self.assertEqual(err('a="\\u12"'), (1, 4))
        self.assertEqual(err('a="a";x'), (1, 6))
        loads('a="a" ;x')
        self.assertEqual(str(ParseError(3, 4, "m")), "3:4: m")
        self.assertEqual(err("a=1\\\n  =2\nb"), (3, 1))

    def test_surrogate_pair(self):
        self.assertEqual(loads('a="\\uD83D\\ude00"').get("", "a"), "\U0001F600")

    def test_roundtrip(self):
        t = "; hi\n\n[a]\n  ; c\nk  =  v \\\n  w\n\n[b.c]\nx=1\n"
        self.assertEqual(dumps(loads(t)), t)
        self.assertEqual(dumps(loads("a=1")), "a=1")


class GetTests(unittest.TestCase):
    def setUp(self):
        self.c = loads("[a]\nx=1\nn = 1_000\n[a.b]\ny=${x}\n[a.b.c]\nz=${a:x}${:g}\n"
                       "[l]\nv=a, \"b,c\" ,, \"\" , d\n")

    def test_inherit(self):
        self.assertEqual(self.c.get("a.b.c", "x"), "1")
        self.assertEqual(self.c.get("a.b.c", "y"), "1")
        self.assertEqual(self.c.get("q.r", "x", "d"), "d")
        with self.assertRaises(KeyError):
            self.c.get("q", "x")
        self.assertFalse(self.c.has("a.b", "x"))

    def test_int(self):
        c = loads("a=1_000\nb=0X_f\nc=0xF_f\nd=-007\ne= 5\nf=1__0\ng=1_\nh=+0x10\n")
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "c"), 255)
        self.assertEqual(c.getint("", "d"), -7)
        self.assertEqual(c.getint("", "h"), 16)
        for k in "bfg":
            with self.assertRaises(ValueError):
                c.getint("", k, 0)
        self.assertEqual(c.getint("", "zz", 9), 9)

    def test_bool(self):
        c = loads("a=Yes\nb=OFF\nc=2\n")
        self.assertIs(c.getbool("", "a"), True)
        self.assertIs(c.getbool("", "b"), False)
        with self.assertRaises(ValueError):
            c.getbool("", "c", True)

    def test_list(self):
        self.assertEqual(self.c.getlist("l", "v"), ["a", "b,c", "", "d"])
        c = loads('a="x, y"\nb=\nc=a "b c" d\nd="\\"\\\\q\\""\ne=x,"y\n')
        self.assertEqual(c.getlist("", "a"), ["x", "y"])
        self.assertEqual(c.getlist("", "b"), [])
        self.assertEqual(c.getlist("", "c"), ["a b c d"])
        for k in "de":
            with self.assertRaises(ValueError):
                c.getlist("", k)

    def test_interpolation(self):
        c = loads("g=G\n[a]\nx=1\n[a.b]\nx=${x}\n[s]\np=$$${:g}\nq=$\nr=${nope}\nt=${s\n")
        with self.assertRaises(InterpolationError):
            c.get("a.b", "x", "d")
        self.assertEqual(c.get("s", "p"), "$G")
        self.assertEqual(c.get("s", "p", raw=True), "$$${:g}")
        for k in "qrt":
            with self.assertRaises(InterpolationError):
                c.get("s", k, "d")
        self.assertFalse(issubclass(InterpolationError, ValueError))
        c = loads("a=${b}\nb=${a}\n")
        with self.assertRaises(InterpolationError):
            c.get("", "a")


class SetTests(unittest.TestCase):
    def test_replace_insert(self):
        c = loads("[a]\nk = 1 \\\n  2\nj=3\n\n[b]\n")
        c.set("a", "K", "new")
        self.assertEqual(dumps(c), "[a]\nk = new\nj=3\n\n[b]\n")
        c.set("a", "z", "")
        c.set("b", "q", "x")
        self.assertEqual(dumps(c), "[a]\nk = new\nj=3\nz =\n\n[b]\nq = x\n")
        c.set("c.d", "w", "1")
        self.assertTrue(dumps(c).endswith("q = x\n\n[c.d]\nw = 1\n"))

    def test_global_and_empty(self):
        c = loads("")
        c.set("", "a", "1")
        c.set("s", "b", "2")
        self.assertEqual(dumps(c), "a = 1\n\n[s]\nb = 2\n")
        c = loads("[s]\n")
        c.set("", "g", "1")
        self.assertEqual(dumps(c), "g = 1\n[s]\n")
        c = loads("[s]")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "[s]\nk = v\n")
        c = loads("a=1")
        c.set("t", "k", "v")
        self.assertEqual(dumps(c), "a=1\n\n[t]\nk = v\n")

    def test_value_roundtrip(self):
        c = loads("")
        vals = ["", " a", "a ", "x;y", 'q"', "b\\", "$x", "${y}", "t\tz", "n\nm",
                "\x01\x7f", "#", "caf\u00e9", "a b", "\r"]
        for i, v in enumerate(vals):
            c.set("s", f"k{i}", v)
        c2 = loads(dumps(c))
        for i, v in enumerate(vals):
            self.assertEqual(c2.get("s", f"k{i}"), v)
            self.assertEqual(c.get("s", f"k{i}"), v)
        c.set("", "q", "a;b")
        self.assertIn('q = "a;b"\n', dumps(c))
        c.set("", "u", "\x01")
        self.assertIn('u = "\\u0001"', dumps(c))

    def test_dangling_backslash_at_eof(self):
        c = loads("[a]\nv = 1\\")
        c.set("a", "w", "2")
        self.assertEqual(c.get("a", "v"), "1")
        self.assertEqual(c.get("a", "w"), "2")

    def test_invalid(self):
        c = loads("")
        with self.assertRaises(TypeError):
            c.set("a", "b", 1)
        with self.assertRaises(ValueError):
            c.set("a b", "k", "v")
        with self.assertRaises(ValueError):
            c.set("a", "-k", "v")


if __name__ == "__main__":
    unittest.main()
