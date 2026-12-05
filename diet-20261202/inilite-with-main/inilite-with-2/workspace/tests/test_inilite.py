import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def err(text):
    try:
        loads(text)
    except ParseError as e:
        return e.line, e.column
    raise AssertionError("no ParseError for %r" % text)


class ParseTests(unittest.TestCase):
    def test_basic_and_global(self):
        c = loads("g = 1\n[a]\nK = v ; c\n[a.b]\nx=\n")
        self.assertEqual(c.sections(), ["a", "a.b"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.get("a", "k"), "v")
        self.assertEqual(c.keys("a"), ["K"])
        self.assertEqual(c.get("a.b", "x"), "")
        self.assertRaises(KeyError, c.keys, "zz")

    def test_bom_crlf_and_lone_cr(self):
        c = loads("\ufeff[a]\r\nk = v\r\nj = a\rb\r\n")
        self.assertEqual(c.get("a", "j"), "a\rb")
        self.assertEqual(dumps(c), "[a]\nk = v\nj = a\rb\n")

    def test_empty_files(self):
        self.assertEqual(loads("").sections(), [])
        self.assertEqual(loads(" \t\n\n").sections(), [])

    def test_merge_and_duplicates(self):
        c = loads("[a]\nx=1\n[b]\n[a]\ny=2\n")
        self.assertEqual(c.sections(), ["a", "b"])
        self.assertEqual(c.keys("a"), ["x", "y"])
        self.assertEqual(err("[a]\nx=1\n[a]\nX=2\n"), (4, 1))

    def test_errors(self):
        self.assertEqual(err("[a b]"), (1, 2))
        self.assertEqual(err("[]"), (1, 2))
        self.assertEqual(err("\n[a"), (2, 1))
        self.assertEqual(err("[a]  x"), (1, 6))
        self.assertEqual(err("[a] ; ok\nnoeq"), (2, 1))
        self.assertEqual(err("-k = 1"), (1, 1))
        self.assertEqual(err(" x = 1"), (1, 2))
        self.assertEqual(err("k = 1\n\n  more"), (3, 3))
        self.assertEqual(err("k = 1\n; c\n  more"), (3, 3))
        self.assertEqual(err("[a]\n  more"), (2, 3))
        self.assertEqual(str(ParseError("m", 3, 4)), "3:4: m")
        self.assertTrue(issubclass(ParseError, ValueError))

    def test_continuation(self):
        c = loads("k = a\n  [b]\n\tx = y ; c\n")
        self.assertEqual(c.get("", "k"), "a\n[b]\nx = y")
        c = loads("k =\n  a\n  b\n")
        self.assertEqual(c.get("", "k"), "a\nb")
        c = loads("k = ; c\n  a\n")
        self.assertEqual(c.get("", "k"), "a")

    def test_backslash_join(self):
        c = loads("k = a\\\n   b\\\\\nj = 1\n")
        self.assertEqual(c.get("", "k"), "ab\\\\")
        self.assertEqual(c.get("", "j"), "1")
        c = loads("k = a ; c\\\n  d\n")
        self.assertEqual(c.get("", "k"), "a")
        self.assertEqual(loads("k = a\\").get("", "k"), "a")
        self.assertEqual(err("k = 1\nj\\\n= 2\nbad"), (4, 1))
        self.assertEqual(err('k = 1\nx = "a\\\n\\q"'), (2, 7))

    def test_join_leaving_nothing(self):
        self.assertEqual(loads("\\").sections(), [])
        self.assertEqual(loads("\\\n").sections(), [])
        self.assertEqual(err("k = 1\n\\\n  \n  x"), (4, 3))
        self.assertEqual(dumps(loads("a = 1\n\\")), "a = 1\n\\")

    def test_quoted(self):
        def g(t):
            return loads("k = " + t).get("", "k", raw=True)
        self.assertEqual(g(r'"a\n\t\r\\\" b"'), 'a\n\t\r\\" b')
        self.assertEqual(g(r'"\u00E9\u00e9"'), "éé")
        self.assertEqual(g(r'"\ud83d\ude00"'), "\U0001F600")
        self.assertEqual(g('"a" ;x'), "a")
        self.assertEqual(g('""'), "")
        self.assertEqual(err('k = "a";x'), (1, 8))
        self.assertEqual(err('k = "a'), (1, 5))
        self.assertEqual(err(r'k = "ab\q"'), (1, 8))
        self.assertEqual(err(r'k = "\u12"'), (1, 6))
        self.assertEqual(err(r'k = "\ud83d"'), (1, 6))
        self.assertEqual(err(r'k = "\ude00"'), (1, 6))
        self.assertEqual(err(r'k = "\ud83dx"'), (1, 6))

    def test_unquoted(self):
        def g(t):
            return loads(t).get("", "k", raw=True)
        self.assertEqual(g("k=;x"), ";x")
        self.assertEqual(g("k = ;x"), "")
        self.assertEqual(g("k = a;b #c"), "a;b")
        self.assertEqual(g("k = C:\\dir"), "C:\\dir")
        self.assertEqual(g('k = say "hi"'), 'say "hi"')
        self.assertEqual(g("k = a\u00a0"), "a\u00a0")


class ConfigTests(unittest.TestCase):
    def test_inheritance_and_default(self):
        c = loads("[a]\nx=1\n[a.b.c]\ny=2\n")
        self.assertEqual(c.get("a.b.c", "X"), "1")
        self.assertEqual(c.get("a.q.r", "x"), "1")
        self.assertFalse(c.has("a.b.c", "x"))
        self.assertEqual(c.get("a", "zz", None), None)
        self.assertRaises(KeyError, c.get, "a", "zz")
        self.assertEqual(c.get("a", "zz", "${bad"), "${bad")
        g = loads("x=1\n[a]\n")
        self.assertRaises(KeyError, g.get, "a", "x")

    def test_getint(self):
        c = loads("a=1_000\nb=007\nc=-0x_1\nd=0XfF\ne=+5\nf=1__0\ng= 1\nh=\ni=0x\n"
                  "j=-0x1_F\nk=1_\n")
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "d"), 255)
        self.assertEqual(c.getint("", "e"), 5)
        self.assertEqual(c.getint("", "j"), -31)
        self.assertEqual(c.getint("", "g"), 1)
        for k in "cfhik":
            self.assertRaises(ValueError, c.getint, "", k, 3)
        self.assertEqual(c.getint("", "zz", 3), 3)
        self.assertRaises(KeyError, c.getint, "", "zz")
        self.assertRaises(ValueError, loads('a="1 "').getint, "", "a")
        self.assertRaises(ValueError, loads("a=\u0663").getint, "", "a")

    def test_getint_huge(self):
        c = loads("a=" + "9" * 5000 + "\nb=-007\n")
        self.assertEqual(c.getint("", "a"), 10 ** 5000 - 1)
        self.assertEqual(c.getint("", "b"), -7)

    def test_getbool(self):
        c = loads('a=YES\nb=Off\nc=1\nd=maybe\ne="true "\n')
        self.assertIs(c.getbool("", "a"), True)
        self.assertIs(c.getbool("", "b"), False)
        self.assertIs(c.getbool("", "c"), True)
        self.assertRaises(ValueError, c.getbool, "", "d", True)
        self.assertRaises(ValueError, c.getbool, "", "e")
        self.assertIs(c.getbool("", "zz", None), None)

    def test_getlist(self):
        def gl(v):
            return loads("k=" + v).getlist("", "k")
        self.assertEqual(gl(" a, b ,,c"), ["a", "b", "c"])
        self.assertEqual(gl(""), [])
        self.assertEqual(gl(" , ,"), [])
        self.assertEqual(gl('a "b c" d'), ["a b c d"])
        self.assertEqual(gl('x, "a, b" ,"" , " p "'), ["x", "a, b", "", " p "])
        self.assertEqual(gl('"a, b"'), ["a", "b"])
        c = loads("k = a,\n  b ,\n  c\n")
        self.assertEqual(c.getlist("", "k"), ["a", "b", "c"])
        c = loads('k = a, "\\u00e9\\n"\n')
        self.assertEqual(c.getlist("", "k"), ["a", "\u00e9\n"])
        c = loads('k = a, \\"b\n')
        self.assertRaises(ValueError, c.getlist, "", "k", [])
        c = loads('k = a, "b\\q"\n')
        self.assertRaises(ValueError, c.getlist, "", "k")

    def test_interpolation(self):
        c = loads("x=1\n[a]\ny=${:x}-${:X}-$$\nz=${b:w}\n[b]\nw=${a:y}\n"
                  "[a.s]\nq=${y}\n")
        self.assertEqual(c.get("a", "y"), "1-1-$")
        self.assertEqual(c.get("a.s", "q"), "1-1-$")
        self.assertEqual(c.get("a", "y", raw=True), "${:x}-${:X}-$$")
        self.assertEqual(c.get("a", "z"), "1-1-$")
        self.assertEqual(c.getint("", "x"), 1)

    def test_interpolation_errors(self):
        cases = [("k=$x", "", "k"), ("k=${x", "", "k"), ("k=${nope}", "", "k"),
                 ("k=${k}", "", "k"), ("k=a$", "", "k"), ("k=${a:b}", "", "k"),
                 ("a=${b}\nb=${c}\nc=${a}", "", "a"),
                 ("[a]\nx=1\n[a.b]\nx=${x}", "a.b", "x")]
        for text, sec, key in cases:
            self.assertRaises(InterpolationError, loads(text).get, sec, key, "d")
        self.assertFalse(issubclass(InterpolationError, ValueError))
        c = loads('a = "$$x"\nb = ${a}\n')
        self.assertEqual(c.get("", "b"), "$x")


class WriteTests(unittest.TestCase):
    def test_roundtrip(self):
        t = "; c\n\n[a]\nk   =   v ; c\n  cont\nj = x\\\n   y\n\n#z\n[b.c]\n"
        self.assertEqual(dumps(loads(t)), t)
        self.assertEqual(dumps(loads("")), "")
        self.assertEqual(dumps(loads("  \n")), "  \n")
        self.assertEqual(dumps(loads("k = 1")), "k = 1")

    def test_set_existing(self):
        c = loads("[a]\nKey = 1\n  more\nz = 2\n[b]\nkey = x\n")
        c.set("a", "KEY", "new")
        self.assertEqual(dumps(c), "[a]\nKey = new\nz = 2\n[b]\nkey = x\n")
        c.set("a", "z", "")
        self.assertEqual(c.get("a", "z"), "")
        self.assertIn("z =\n", dumps(c))

    def test_set_new_key_positions(self):
        c = loads("[a]\nx = 1\n  c\n; comment\n[b]\n[a]\n")
        c.set("a", "y", "2")
        self.assertEqual(dumps(c), "[a]\nx = 1\n  c\ny = 2\n; comment\n[b]\n[a]\n")
        c.set("b", "q", "1")
        self.assertEqual(
            dumps(c), "[a]\nx = 1\n  c\ny = 2\n; comment\n[b]\nq = 1\n[a]\n")
        g = loads("; top\n[a]\n")
        g.set("", "g", "1")
        self.assertEqual(dumps(g), "g = 1\n; top\n[a]\n")
        g.set("", "h", "2")
        self.assertEqual(dumps(g), "g = 1\nh = 2\n; top\n[a]\n")

    def test_set_new_section(self):
        c = loads("")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "[s]\nk = v\n")
        c = loads("a = 1")
        c.set("s.t", "k", "v")
        self.assertEqual(dumps(c), "a = 1\n\n[s.t]\nk = v\n")
        c = loads("a = 1\n\n")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "a = 1\n\n[s]\nk = v\n")
        self.assertEqual(c.sections(), ["s"])

    def test_set_quoting_roundtrip(self):
        values = ["", "plain", " lead", "trail ", "a;b", "a#b", 'q"q', "b\\s",
                  "tab\tx", "nl\nx", "\x01\x7f", "$x ${y}", "$$", "é\u00a0",
                  "\U0001F600", "a\r", "\ud800"]
        c = loads("")
        for i, v in enumerate(values):
            c.set("s", f"k{i}", v)
        c2 = loads(dumps(c))
        for i, v in enumerate(values):
            self.assertEqual(c.get("s", f"k{i}"), v)
            self.assertEqual(c2.get("s", f"k{i}"), v)
        self.assertTrue(dumps(c).endswith("\n"))
        c.set("s", "e", ' a\x01"')
        self.assertIn('e = " a\\u0001\\""\n', dumps(c))

    def test_set_after_dangling_backslash(self):
        c = loads("[a]\nk = 1\\\n")
        c.set("a", "j", "2")
        self.assertEqual(c.get("a", "k"), "1")
        self.assertEqual(c.get("a", "j"), "2")
        c = loads("[a]\\")
        c.set("a", "j", "2")
        self.assertEqual(c.keys("a"), ["j"])

    def test_new_section_after_dangling_backslash(self):
        c = loads("a = b\\")
        c.set("n", "k", "v")
        self.assertEqual(dumps(c), "a = b\n\n[n]\nk = v\n")

    def test_set_validation(self):
        c = loads("")
        self.assertRaises(TypeError, c.set, "a", "k", 1)
        self.assertRaises(ValueError, c.set, "a b", "k", "v")
        self.assertRaises(ValueError, c.set, "a", "k k", "v")
        self.assertRaises(ValueError, c.set, "a", "", "v")
        self.assertRaises(ValueError, c.set, "a..b", "k", "v")


if __name__ == "__main__":
    unittest.main()
