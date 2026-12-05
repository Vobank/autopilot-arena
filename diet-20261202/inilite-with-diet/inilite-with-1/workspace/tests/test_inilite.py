import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


B = chr(92)


def perr(text):
    with unittest.TestCase().assertRaises(ParseError) as cm:
        loads(text)
    return cm.exception.line, cm.exception.column


class ParseTests(unittest.TestCase):
    def test_basic_and_global(self):
        c = loads("a = 1\n[S.x]\nB=two ; c\n")
        self.assertEqual(c.sections(), ["S.x"])
        self.assertEqual(c.keys(""), ["a"])
        self.assertEqual(c.get("S.x", "b"), "two")
        self.assertTrue(c.has("S.x", "B"))
        with self.assertRaises(KeyError):
            c.keys("nope")

    def test_error_str(self):
        with self.assertRaises(ParseError) as cm:
            loads("\nnoeq\n")
        self.assertEqual(str(cm.exception), "2:1: " + cm.exception.message)

    def test_error_positions(self):
        self.assertEqual(perr("[a b]"), (1, 2))
        self.assertEqual(perr("[ab"), (1, 1))
        self.assertEqual(perr("[ab]  x"), (1, 7))
        self.assertEqual(perr("1k"), (1, 1))
        self.assertEqual(perr("a=1\n\n  b"), (3, 3))
        self.assertEqual(perr("  b=1"), (1, 3))
        self.assertEqual(perr("a=1\nA=2"), (2, 1))
        self.assertEqual(perr("[s]\na=1\n[s]\nA=2"), (4, 1))
        self.assertEqual(perr("a=1\n;c\n x"), (3, 2))
        self.assertEqual(perr('a="x'), (1, 3))
        self.assertEqual(perr('a="x";y'), (1, 6))
        self.assertEqual(perr('a="x\\q"'), (1, 5))
        self.assertEqual(perr('a="\\u12"'), (1, 4))
        self.assertEqual(perr('a="\\ud800"'), (1, 4))
        self.assertEqual(perr('a="\\udc00"'), (1, 4))

    def test_values(self):
        c = loads('a=;x\nb = ;x\nc = C:\\dir\nd = "a\\tb\\u0041\\ud83d\\ude00" ;z\n'
                  'e = "q" \n f="\\\\"\ng = x#y # z\nh = "" \n')
        self.assertEqual(c.get("", "a"), ";x")
        self.assertEqual(c.get("", "b"), "")
        self.assertEqual(c.get("", "c"), "C:\\dir")
        self.assertEqual(c.get("", "d"), "a\tbA\U0001F600")
        self.assertEqual(c.get("", "g"), "x#y")

    def test_continuation_and_join(self):
        c = loads("a =\n  one\n  two\nb = x\n  [y]\n  k=v\nc = 1\\\n   2 ; z\\\n  3\n")
        self.assertEqual(c.get("", "a"), "one\ntwo")
        self.assertEqual(c.get("", "b"), "x\n[y]\nk=v")
        self.assertEqual(c.get("", "c"), "12")  # comment swallowed by the join
        self.assertEqual(c.get("", "c"), "12")

    def test_backslash_parity(self):
        c = loads("a = x\\\\\nb = y\\\\\\\n z\n")
        self.assertEqual(c.get("", "a"), "x\\\\")
        self.assertEqual(c.get("", "b"), "y\\\\z")
        self.assertEqual(loads("a = x\\").get("", "a"), "x")

    def test_line_rules(self):
        c = loads("\ufeffa=1\r\nb=2\rc\r\n")
        self.assertEqual(c.get("", "b"), "2\rc")
        self.assertEqual(dumps(c), "a=1\nb=2\rc\n")
        self.assertEqual(loads("  \n\t").sections(), [])
        with self.assertRaises(ParseError):
            loads("\u00a0a=1")

    def test_merge_and_order(self):
        c = loads("[b]\nx=1\n[a]\n[b]\ny=2\n")
        self.assertEqual(c.sections(), ["b", "a"])
        self.assertEqual(c.keys("b"), ["x", "y"])

    def test_roundtrip(self):
        t = "; hi\n\n[a]  ; c\nk =  v \\\n  w\n\n# x\n  \n[b]\nz=\n"
        self.assertEqual(dumps(loads(t)), t)
        self.assertEqual(dumps(loads("")), "")


class GetterTests(unittest.TestCase):
    def test_inherit_default(self):
        c = loads("[a]\nx=1\n[a.b.c]\ny=2\n[q]\nx=9\n")
        self.assertEqual(c.get("a.b.c", "X"), "1")
        self.assertEqual(c.get("a.b.c", "y"), "2")
        self.assertEqual(c.get("a.b", "y", None), None)
        self.assertEqual(c.get("zz", "x", "d"), "d")
        with self.assertRaises(KeyError):
            c.get("q.r", "nope")
        c = loads("g=1\n[a]\n")
        with self.assertRaises(KeyError):
            c.get("a", "g")
        self.assertEqual(c.get("", "g"), "1")

    def test_int(self):
        c = loads("a=1_000\nb=007\nc=-0x_1\nd=+0XfF\ne=0x1_f\nf=\" 1\"\ng=1__0\nh=_1\ni=\n")
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "d"), 255)
        self.assertEqual(c.getint("", "e"), 31)
        for k in "cfghi":
            with self.assertRaises(ValueError):
                c.getint("", k, 5)
        self.assertEqual(c.getint("", "zz", 5), 5)
        with self.assertRaises(KeyError):
            c.getint("", "zz")

    def test_bool(self):
        c = loads("a=Yes\nb=OFF\nc=1\nd=maybe\ne=\"true\"\n")
        self.assertIs(c.getbool("", "a"), True)
        self.assertIs(c.getbool("", "b"), False)
        self.assertIs(c.getbool("", "c"), True)
        self.assertIs(c.getbool("", "e"), True)
        with self.assertRaises(ValueError):
            c.getbool("", "d", True)

    def test_list(self):
        c = loads('a = x, "y,z" ,, ""\nb = a "b c" d\nc =\nd = "a, b"\n')
        self.assertEqual(c.getlist("", "a"), ["x", "y,z", ""])
        self.assertEqual(c.getlist("", "b"), ["a b c d"])
        self.assertEqual(c.getlist("", "c"), [])
        self.assertEqual(c.getlist("", "d"), ["a", "b"])
        c = loads("a = x\n  y , z\n")
        self.assertEqual(c.getlist("", "a"), ["x\ny", "z"])

    def test_list_errors(self):
        c = loads('a = x, "y\nc = x, "\\q"\n')
        for k in "ac":
            with self.assertRaises(ValueError):
                c.getlist("", k, [])


class InterpolationTests(unittest.TestCase):
    def test_refs(self):
        c = loads("g = G\n[a]\nx = 1\ny = $${x} ${x}-${:g}-${b:z}\n[a.c]\nw = ${y}!\n[b]\nz = ${a:x}\n")
        self.assertEqual(c.get("a", "y"), "${x} 1-G-1")
        self.assertEqual(c.get("a.c", "w"), "${x} 1-G-1!")
        self.assertEqual(c.get("a", "y", raw=True), "$${x} ${x}-${:g}-${b:z}")
        self.assertEqual(c.get("a", "missing", "${d}"), "${d}")

    def test_errors(self):
        for body in ("x=$", "x=$a", "x=${y", "x=${nope}", "x=${x}",
                     "x=${y}\ny=${x}", "[a]\nx=1\n[a.b]\nx=${x}"):
            c = loads(body)
            sec = "a.b" if body.startswith("[a]") else ""
            with self.assertRaises(InterpolationError, msg=body):
                c.get(sec, "x", "dflt")
        self.assertFalse(issubclass(InterpolationError, ValueError))
        with self.assertRaises(InterpolationError):
            loads("x = $").getint("", "x", 1)


class SetTests(unittest.TestCase):
    def test_replace(self):
        c = loads("A = 1 \\\n  2\n[s]\nA=3\n")
        c.set("", "a", "new")
        c.set("s", "a", "")
        self.assertEqual(dumps(c), "A = new\n[s]\nA =\n")

    def test_new_key_positions(self):
        c = loads("[a]\nx=1\n  cont\n\n[b]\n; c\n")
        c.set("a", "y", "2")
        c.set("b", "z", "3")
        c.set("", "g", "0")
        self.assertEqual(dumps(c), "g = 0\n[a]\nx=1\n  cont\ny = 2\n\n[b]\nz = 3\n; c\n")

    def test_new_section_and_empty(self):
        c = loads("")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "[s]\nk = v\n")
        c.set("t.u", "k", "v")
        self.assertEqual(dumps(c), "[s]\nk = v\n\n[t.u]\nk = v\n")
        c = loads("a=1")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "a=1\n\n[s]\nk = v\n")
        c = loads("a=1\n\n")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "a=1\n\n[s]\nk = v\n")

    def test_value_encoding_roundtrip(self):
        c = loads("")
        for v in ["", " a", "a ", "a;b", "a#b", 'q"q', "b\\s", "$x", "${y}", "t\tt",
                  "l\nl", "\x01\x7f", "\r", "\u00a0x", "\U0001F600", "a $$ b"]:
            c.set("", "k", v)
            c.set("s", "k", v)
            self.assertEqual(c.get("", "k"), v, repr(v))
            self.assertEqual(loads(dumps(c)).get("s", "k"), v, repr(v))
        c.set("", "k", "a\x01b")
        self.assertIn('k = "a\\u0001b"', dumps(c))

    def test_validation(self):
        c = loads("")
        with self.assertRaises(TypeError):
            c.set("s", "k", 1)
        for sec, key in (("s p", "k"), ("s", "k k"), ("s", "")):
            with self.assertRaises(ValueError):
                c.set(sec, key, "v")


class RegressionTests(unittest.TestCase):
    def test_set_after_eof_backslash(self):
        c = loads("[s]\na = 1 \\")
        c.set("s", "b", "2")
        self.assertEqual(loads(dumps(c)).get("s", "b"), "2")
        self.assertEqual(loads(dumps(c)).get("s", "a"), "1")
        c = loads("[s]\\")
        c.set("s", "k", "v")
        self.assertEqual(c.get("s", "k"), "v")

    def test_deep_chain(self):
        t = "\n".join("k%d=${k%d}" % (i, i + 1) for i in range(2000)) + "\nk2000=1\n"
        self.assertEqual(loads(t).get("", "k0"), "1")

    def test_lone_backslash_line(self):
        for t in (B, "[a]\nk=1\n" + B + "\n", B + "\n" + B):
            self.assertEqual(perr(t)[1], 1)

    def test_dot_prefixed_section_skips_global(self):
        self.assertEqual(loads("k=G\n").get(".x", "k", "d"), "d")

    def test_huge_int(self):
        self.assertEqual(loads("k=" + "9" * 5000).getint("", "k"), 10 ** 5000 - 1)


if __name__ == "__main__":
    unittest.main()
