import unittest

from inilite import InterpolationError, ParseError, dumps, loads


def err(text):
    try:
        loads(text)
    except ParseError as e:
        return e.line, e.column
    raise AssertionError("expected ParseError")


class ParseTests(unittest.TestCase):
    def test_roundtrip_and_structure(self):
        t = "g=1\n; c\n[a.b]\nK = v ; c\n\n[a.b]\nz=\\\n  q\n[C]\n"
        c = loads(t)
        self.assertEqual(dumps(c), t)
        self.assertEqual(c.sections(), ["a.b", "C"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.keys("a.b"), ["K", "z"])
        self.assertEqual(c.keys("C"), [])
        self.assertEqual(c.get("a.b", "z"), "q")

    def test_continuation_and_values(self):
        c = loads('k = a\n  b\n   ; no\nx =\n  y\nq = "a" ;x\nu=;x\nw = ;x\nd=C:\\dir\n'
                  'm = a ;c\n  [h]\n  k=v\n')
        self.assertEqual(c.get("", "k"), "a\nb")
        self.assertEqual(c.get("", "x"), "y")
        self.assertEqual(c.get("", "q"), "a")
        self.assertEqual(c.get("", "u"), ";x")
        self.assertEqual(c.get("", "w"), "")
        self.assertEqual(c.get("", "d"), "C:\\dir")
        self.assertEqual(c.get("", "m"), "a\n[h]\nk=v")

    def test_join_bom_crlf(self):
        c = loads("\ufeffa = 1\\\r\n   2\r\nb=x\\\\\r\n")
        self.assertEqual(c.get("", "a"), "12")
        self.assertEqual(c.get("", "b"), "x\\\\")
        self.assertEqual(dumps(c), "a = 1\\\n   2\nb=x\\\\\n")
        self.assertEqual(loads("a=b\\").get("", "a"), "b")
        self.assertEqual(loads("a=1 ; c\\\nb=2").get("", "a"), "1")

    def test_quoted(self):
        c = loads('a="x\\n\\t\\u0041\\ud83d\\ude00\\"\\\\"\n')
        self.assertEqual(c.get("", "a"), 'x\n\tA\U0001F600"\\')

    def test_errors(self):
        cases = [
            ("a=1\n[x y]", (2, 2)), ("[a", (1, 1)), ("[a]  x", (1, 6)),
            ("novalue", (1, 1)), ("a b=1", (1, 1)), ("=1", (1, 1)),
            ("a=1\nA=2", (2, 1)), ("[s]\na=1\n[s]\nA=2", (4, 1)),
            ("  x", (1, 3)), ("a=1\n\n  x", (3, 3)), ("a=1\n;c\n  x", (3, 3)),
            ('a="x', (1, 3)), ('a="a";x', (1, 6)), ('a="\\q"', (1, 4)),
            ('a="\\u12"', (1, 4)), ('a="\\ud800"', (1, 4)), ('a="\\udc00"', (1, 4)),
            ("x\u00a0=1", (1, 1)), ("[]", (1, 2)), ("\u00a0a=1", (1, 1)),
        ]
        for text, pos in cases:
            self.assertEqual(err(text), pos, text)
        self.assertEqual(str(ParseError("m", 2, 3)), "2:3: m")

    def test_empty(self):
        for t in ("", " \t\n", "\n\n"):
            c = loads(t)
            self.assertEqual(c.sections(), [])
            self.assertEqual(dumps(c), t)
        with self.assertRaises(KeyError):
            loads("").keys("")


class LookupTests(unittest.TestCase):
    def test_inherit_and_default(self):
        c = loads("[a]\nx=1\n[a.b.c]\ny=2\n")
        self.assertEqual(c.get("a.b.c", "X"), "1")
        self.assertEqual(c.get("a.b", "y", None), None)
        self.assertFalse(c.has("a.b.c", "x"))
        with self.assertRaises(KeyError):
            c.get("a", "y")
        with self.assertRaises(KeyError):
            c.keys("a.b")

    def test_global_not_inherited(self):
        self.assertEqual(loads("g=1\n[a]\n").get("a", "g", "d"), "d")

    def test_int(self):
        c = loads("a=1_000\nb=007\nc=-0x_1\nd=0XfF\ne=+5\nf=1__0\ng=\" 1\"\nh=0x\ni=1_\n"
                  "j=\u0661\nk=-0x1_f\n")
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "d"), 255)
        self.assertEqual(c.getint("", "e"), 5)
        self.assertEqual(c.getint("", "k"), -31)
        for k in "cfghij":
            with self.assertRaises(ValueError, msg=k):
                c.getint("", k, 3)
        self.assertEqual(c.getint("", "zz", 3), 3)
        with self.assertRaises(KeyError):
            c.getint("", "zz")

    def test_bool(self):
        c = loads('a=Yes\nb=OFF\nc=2\nd="  on"\n')
        self.assertIs(c.getbool("", "a"), True)
        self.assertIs(c.getbool("", "b"), False)
        for k in "cd":
            with self.assertRaises(ValueError):
                c.getbool("", k, True)

    def test_list(self):
        c = loads('a = x, y ,, "p,q" , "" ,z\nb = a "b c" d\nc=\nd="a, b"\ne="x\\ny"\nf=a,"b\n')
        self.assertEqual(c.getlist("", "a"), ["x", "y", "p,q", "", "z"])
        self.assertEqual(c.getlist("", "b"), ["a b c d"])
        self.assertEqual(c.getlist("", "c"), [])
        self.assertEqual(c.getlist("", "d"), ["a", "b"])
        self.assertEqual(c.getlist("", "e"), ["x\ny"])
        with self.assertRaises(ValueError):
            c.getlist("", "f", [])
        self.assertEqual(c.getlist("", "n", ["d"]), ["d"])

    def test_interpolation(self):
        c = loads("g=G\n[a]\nx=1\ny=${x}-$$-${:g}\n[a.b]\nz=${y}${a:x}\nbad=$x\nun=${x\n"
                  "miss=${nope}\nc1=${c2}\nc2=${c1}\n[s]\nself=${self}\n")
        self.assertEqual(c.get("a", "y"), "1-$-G")
        self.assertEqual(c.get("a.b", "z"), "1-$-G1")
        self.assertEqual(c.get("a", "y", raw=True), "${x}-$$-${:g}")
        for k in ("bad", "un", "miss", "c1"):
            with self.assertRaises(InterpolationError):
                c.get("a.b", k, "dflt")
        with self.assertRaises(InterpolationError):
            c.get("s", "self")
        self.assertEqual(c.get("a", "nokey", "${x}"), "${x}")
        self.assertFalse(issubclass(InterpolationError, ValueError))

    def test_inherit_cycle(self):
        c = loads("[a]\nx=1\n[a.b]\nx=${x}\n")
        with self.assertRaises(InterpolationError):
            c.get("a.b", "x")
        with self.assertRaises(InterpolationError):
            c.getint("a.b", "x", 1)


class RegressionTests(unittest.TestCase):
    def test_review_findings(self):
        self.assertEqual(err("[a]\nk=1\n\\\n"), (3, 1))
        self.assertEqual(err("\\\n"), (1, 1))
        self.assertEqual(loads("k=" + "1" * 5000).getint("", "k") % 1000, 111)
        self.assertEqual(loads('a="\\"\\" x"\n').getlist("", "a"), [" x"])
        self.assertEqual(loads('a=x,"" ,y\n').getlist("", "a"), ["x", "", "y"])
        deep = "".join(f"k{i}=${{k{i + 1}}}\n" for i in range(3000)) + "k3000=1\n"
        with self.assertRaises(InterpolationError):
            loads(deep).get("", "k0")
        self.assertFalse(loads("k=1").has("", "K"))


class SetTests(unittest.TestCase):
    def test_replace_existing(self):
        c = loads("[a]\nKey = old\\\n  more\n  cont\nother=1\n")
        c.set("a", "key", "new")
        self.assertEqual(dumps(c), "[a]\nKey = new\nother=1\n")
        c.set("a", "KEY", "")
        self.assertEqual(dumps(c), "[a]\nKey =\nother=1\n")
        self.assertEqual(c.get("a", "key"), "")

    def test_insert_positions(self):
        c = loads("; top\n[a]\nx=1\n  cont\n\n[b]\n")
        c.set("a", "y", "2")
        c.set("b", "z", "3")
        c.set("", "g", "0")
        c.set("n.m", "k", "v")
        self.assertEqual(
            dumps(c), "g = 0\n; top\n[a]\nx=1\n  cont\ny = 2\n\n[b]\nz = 3\n\n[n.m]\nk = v\n")

    def test_empty_and_unterminated(self):
        for text, want in (("", "[s]\nk = v\n"), ("a=1", "a=1\n\n[s]\nk = v\n"),
                           ("a=1\n\n", "a=1\n\n[s]\nk = v\n")):
            c = loads(text)
            c.set("s", "k", "v")
            self.assertEqual(dumps(c), want)
        c = loads("[a]\nx=1\\")
        c.set("a", "y", "2")
        self.assertEqual(dumps(c), "[a]\nx=1\ny = 2\n")

    def test_quoting_roundtrip(self):
        values = ["", " a", "a ", "a;b", "#x", 'q"q', "back\\slash", "$x", "${y}", "l1\nl2",
                  "t\tx", "\x01\x7f", "\u00fcn\u00ef \u00a0", "\U0001F600", "a=b", "[x]", "x\r"]
        c = loads("")
        for i, v in enumerate(values):
            c.set("s", f"k{i}", v)
        c2 = loads(dumps(c))
        for i, v in enumerate(values):
            self.assertEqual(c.get("s", f"k{i}"), v)
            self.assertEqual(c2.get("s", f"k{i}"), v)
        c.set("s", "e", "$")
        self.assertEqual(dumps(c).splitlines()[-1], "e = $$")
        c.set("s", "f", "\x01 ")
        self.assertIn('f = "\\u0001 "', dumps(c))

    def test_validation(self):
        c = loads("")
        with self.assertRaises(TypeError):
            c.set("a", "b", 1)
        for sec, key in (("a b", "k"), ("a", "-k"), ("a", "k k")):
            with self.assertRaises(ValueError):
                c.set(sec, key, "v")
        self.assertEqual(dumps(c), "")


if __name__ == "__main__":
    unittest.main()
