import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def err(text):
    with_ = None
    try:
        loads(text)
    except ParseError as e:
        with_ = e
    assert with_ is not None, f"no error for {text!r}"
    return with_.line, with_.column


class ParsingTests(unittest.TestCase):
    def test_basic_and_global(self):
        c = loads("g=1\n[a.b]\nK = v ; c\nx=\n")
        self.assertEqual(c.sections(), ["a.b"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.get("a.b", "k"), "v")
        self.assertEqual(c.get("a.b", "x"), "")
        self.assertEqual(c.keys("a.b"), ["K", "x"])

    def test_empty_and_bom_crlf(self):
        self.assertEqual(loads("  \t").sections(), [])
        c = loads("\ufeff[a]\r\nk=1\r\n")
        self.assertEqual(dumps(c), "[a]\nk=1\n")
        with self.assertRaises(KeyError):
            c.keys("zz")
        with self.assertRaises(KeyError):
            c.keys("")

    def test_merge_sections_and_duplicates(self):
        c = loads("[a]\nx=1\n[b]\n[a]\ny=2\n")
        self.assertEqual(c.sections(), ["a", "b"])
        self.assertEqual(c.keys("a"), ["x", "y"])
        self.assertEqual(err("[a]\nx=1\n[a]\nX=2"), (4, 1))

    def test_errors(self):
        self.assertEqual(err("[a b]"), (1, 2))
        self.assertEqual(err("[a"), (1, 1))
        self.assertEqual(err("[a] x"), (1, 5))
        self.assertEqual(err("novalue"), (1, 1))
        self.assertEqual(err("\n\n-k=1"), (3, 1))
        self.assertEqual(err("  x"), (1, 3))
        self.assertEqual(err("k=1\n# c\n  x"), (3, 3))
        self.assertEqual(err('k="a;x'), (1, 3))
        self.assertEqual(err('k="a";x'), (1, 6))
        self.assertEqual(err(r'k="a\q"'), (1, 5))
        self.assertEqual(err(r'k="\ud800"'), (1, 4))
        self.assertEqual(err(r'k="\u12"'), (1, 4))
        self.assertEqual(str(ParseError("m", 2, 3)), "2:3: m")

    def test_values(self):
        c = loads(r'a="x\ty\u0041\ud83d\ude00" ;c' + '\nb=;x\nc = ;x\n'
                  + r'd=C:\dir' + '\ne=say "hi" # no\nf=a#b\n')
        self.assertEqual(c.get("", "a"), "x\tyA\U0001F600")
        self.assertEqual(c.get("", "b"), ";x")
        self.assertEqual(c.get("", "c"), "")
        self.assertEqual(c.get("", "d"), r"C:\dir")
        self.assertEqual(c.get("", "e"), 'say "hi"')
        self.assertEqual(c.get("", "f"), "a#b")

    def test_continuation_and_joins(self):
        c = loads("k = one\n  two\n\t[x]=3\nm =\n  a\nn = \"\"\n  b\n")
        self.assertEqual(c.get("", "k"), "one\ntwo\n[x]=3")
        self.assertEqual(c.get("", "m"), "a")
        self.assertEqual(c.get("", "n"), "\nb")
        j = loads("k = a\\\n   b\\\\\nz=1\\")
        self.assertEqual(j.get("", "k"), "ab\\\\")
        self.assertEqual(j.get("", "z"), "1")
        self.assertEqual(err("k=1\nbad\\\n"), (2, 1))
        self.assertEqual(err("\nk=1\n\n[a]\n\\\n x"), (5, 1))

    def test_roundtrip(self):
        t = "; c\n\n[a]  ; x\nk2 =  v \\\n  w\n[a]\nq=1"
        self.assertEqual(dumps(loads(t)), t)


class GetterTests(unittest.TestCase):
    def test_inheritance_and_default(self):
        c = loads("[a]\nx=1\n[a.b.c]\ny=2\n[:]\n" if False else "[a]\nx=1\n[a.b.c]\ny=2\n")
        self.assertEqual(c.get("a.b.c", "X"), "1")
        self.assertEqual(c.get("a.q.r", "x"), "1")
        self.assertEqual(c.get("a.b", "y", None), None)
        self.assertFalse(c.has("a.b.c", "x"))
        with self.assertRaises(KeyError):
            c.get("a", "y")
        g = loads("g=1\n[a]\n")
        self.assertEqual(g.get("a", "g", "d"), "d")

    def test_getint(self):
        c = loads('a=1_000\nb=007\nc=-0x1F\nd=" 1"\ne=1__0\nf=0x\ng=+5\nh=_1\n')
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "c"), -31)
        self.assertEqual(c.getint("", "g"), 5)
        for k in "def" + "h":
            with self.assertRaises(ValueError):
                c.getint("", k, 3)
        self.assertEqual(c.getint("", "nope", 3), 3)

    def test_getbool(self):
        c = loads("a=YES\nb=off\nc=maybe\n")
        self.assertIs(c.getbool("", "a"), True)
        self.assertIs(c.getbool("", "b"), False)
        with self.assertRaises(ValueError):
            c.getbool("", "c", True)

    def test_getlist(self):
        c = loads('a = x, "b,c" ,, d e\nb = a "b c" d\nd=\ne="a, b"\nl=1,\n  2\n')
        self.assertEqual(c.getlist("", "a"), ["x", "b,c", "d e"])
        self.assertEqual(c.getlist("", "b"), ["a b c d"])
        c.set("", "c", '"", x')
        c.set("", "c", '"", x')
        self.assertEqual(c.getlist("", "c"), ["", "x"])
        self.assertEqual(c.getlist("", "d"), [])
        self.assertEqual(c.getlist("", "e"), ["a", "b"])
        self.assertEqual(c.getlist("", "l"), ["1", "2"])

    def test_bad_list(self):
        c = Config()
        c.set("", "k", 'a, "b')
        with self.assertRaises(ValueError):
            c.getlist("", "k")
        c.set("", "k", r'"\q"')
        with self.assertRaises(ValueError):
            c.getlist("", "k")


class InterpolationTests(unittest.TestCase):
    def test_ok(self):
        c = loads("g=G\n[a]\nx=1\ny=${x}-$$-${:g}\n[a.b]\nz=${y}${a:x}\n")
        self.assertEqual(c.get("a", "y"), "1-$-G")
        self.assertEqual(c.get("a.b", "z"), "1-$-G1")
        self.assertEqual(c.get("a", "y", raw=True), "${x}-$$-${:g}")
        self.assertEqual(c.get("a", "zz", "${x}"), "${x}")

    def test_errors(self):
        c = loads("[a]\nx=1\n[a.b]\nx=${x}\nbad=$x\nun=${x\nmiss=${nope}\n"
                  "p=${q}\nq=${p}\n")
        for k in ("x", "bad", "un", "miss", "p"):
            with self.assertRaises(InterpolationError):
                c.get("a.b", k, "dflt")
        self.assertFalse(issubclass(InterpolationError, ValueError))


class SetTests(unittest.TestCase):
    def test_replace_insert_append(self):
        c = loads("a=1\n  more\n; c\n[s]\nK=1\n\nj=2\n[t]\n")
        c.set("", "A", "x")
        c.set("s", "new", "")
        c.set("t", "n", "v")
        c.set("u", "k", "v")
        c.set("s", "k", "q")
        self.assertEqual(dumps(c), "a = x\n; c\n[s]\nK = q\n\nj=2\nnew =\n[t]\nn = v\n\n[u]\nk = v\n")

    def test_global_top_and_empty(self):
        c = loads("[a]\n")
        c.set("", "g", "1")
        c.set("a", "x", "2")
        self.assertEqual(dumps(c), "g = 1\n[a]\nx = 2\n")
        e = loads("")
        e.set("s", "k", "v")
        self.assertEqual(dumps(e), "[s]\nk = v\n")
        e2 = loads("a=1\n\n")
        e2.set("s", "k", "v")
        self.assertEqual(dumps(e2), "a=1\n\n[s]\nk = v\n")

    def test_quoting_roundtrip(self):
        for v in ["", " a", "a ", "a;b", "#", 'q"q', "b\\s","$x ${y}", "l1\nl2",
                  "\x01\x7f\r\t", "é\u00a0", "a=b"]:
            c = Config()
            c.set("s", "k", v)
            c2 = loads(dumps(c))
            self.assertEqual(c.get("s", "k", raw=False), v)
            self.assertEqual(c2.get("s", "k"), v, repr(dumps(c)))
        c = Config()
        c.set("", "k", "a\x01;")
        self.assertEqual(dumps(c), 'k = "a\\u0001;"\n')

    def test_dangling_backslash_at_eof(self):
        c = loads("a = 1\\")
        c.set("", "b", "2")
        self.assertEqual((c.get("", "a"), c.get("", "b")), ("1", "2"))
        c = loads("[s]\\")
        c.set("s", "k", "v")
        self.assertEqual(c.keys("s"), ["k"])

    def test_dangling_blank_continuation_keeps_value(self):
        c = loads("x = 1\n \\")
        before = c.get("", "x")
        c.set("", "a", "V")
        self.assertEqual((c.get("", "x"), c.get("", "a")), (before, "V"))

    def test_big_int(self):
        self.assertEqual(loads("k=" + "9" * 5000).getint("", "k"), 10**5000 - 1)

    def test_validation(self):
        c = Config()
        with self.assertRaises(TypeError):
            c.set("a", "k", 1)
        with self.assertRaises(ValueError):
            c.set("a b", "k", "v")
        with self.assertRaises(ValueError):
            c.set("a", "-k", "v")


if __name__ == "__main__":
    unittest.main()
