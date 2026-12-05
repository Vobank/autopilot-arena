import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def perr(text):
    """Return (line, column) of the ParseError for text, or None."""
    try:
        loads(text)
    except ParseError as e:
        assert str(e).startswith(f"{e.line}:{e.column}: ")
        return (e.line, e.column)
    return None


class ParseTests(unittest.TestCase):
    def test_basic(self):
        c = loads("g=1\n[a.b]\nK = v ; c\nx=\n")
        self.assertEqual(c.sections(), ["a.b"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.get("a.b", "k"), "v")
        self.assertEqual(c.get("a.b", "x"), "")

    def test_empty(self):
        for t in ("", "  \n\t\n"):
            c = loads(t)
            self.assertEqual(c.sections(), [])
            self.assertEqual(dumps(c), t)
        with self.assertRaises(KeyError):
            loads("").keys("")

    def test_bom_crlf(self):
        c = loads("\ufeff[a]\r\nk=1\r\n")
        self.assertEqual(dumps(c), "[a]\nk=1\n")
        self.assertEqual(c.get("a", "k"), "1")
        self.assertEqual(loads("k=1\rx").get("", "k"), "1\rx")

    def test_roundtrip(self):
        t = "; c\n\n[a]\nk=1\nx = 1 \\\n  2 ; z\n\n# h\n[a]\ny=\\\n"
        self.assertEqual(dumps(loads(t)), t)

    def test_errors(self):
        cases = {
            "[a b]": (1, 2), "[]": (1, 2), "[abc": (1, 1), "[a] x": (1, 5),
            "[a];x": (1, 4), "k": (1, 1),"-1 = x\n": (1, 1), "=x": (1, 1), "a b=1": (1, 1),
            "a=1\na=2": (2, 1), "A=1\n[s]\n[s]\nb=1\nB=2": (5, 1),
            "  x=1": (1, 3), "a=1\n\n  b": (3, 3), "a=1\n; c\n  b": (3, 3),
            "[s]\na=1\n[t]\n  b": (4, 3),
            'k="a': (1, 3), 'k="a"x': (1, 6), 'k="a";x': (1, 6),
            'k="\\q"': (1, 4), 'k="ab\\u12"': (1, 6), 'k="\\ud800"': (1, 4),
            'k="\\udc00"': (1, 4), 'k="\\ud800\\u0041"': (1, 4),
            "a=1\nb \\\n c": (2, 1),
        }
        for text, pos in cases.items():
            self.assertEqual(perr(text), pos, text)

    def test_ok_variants(self):
        self.assertEqual(loads('k="a" ;x').get("", "k"), "a")
        self.assertEqual(loads('k="a" #x').get("", "k"), "a")
        self.assertEqual(loads("k=;x").get("", "k"), ";x")
        self.assertEqual(loads("k = ;x").get("", "k"), "")
        self.assertEqual(loads("k=a;b #c").get("", "k"), "a;b")
        self.assertEqual(loads("k=C:\\dir").get("", "k"), "C:\\dir")
        self.assertEqual(loads('k=a"b').get("", "k"), 'a"b')
        self.assertEqual(loads('k="\\ud83d\\ude00\\u00E9\\n"').get("", "k"),
                         "\U0001F600\u00e9\n")
        self.assertEqual(loads("[a-b_1.c]").sections(), ["a-b_1.c"])
        self.assertEqual(loads("[a] ; hi\n").sections(), ["a"])

    def test_nbsp_is_not_whitespace(self):
        self.assertEqual(loads("k=\u00a0x\u00a0").get("", "k"), "\u00a0x\u00a0")

    def test_continuation(self):
        c = loads('k = a\n  b ; c\n    "c"\n  [x]=1\nj=\n  z\nm=""\n  q\n')
        self.assertEqual(c.get("", "k"), "a\nb\nc\n[x]=1")
        self.assertEqual(c.get("", "j"), "z")
        self.assertEqual(c.get("", "m"), "\nq")

    def test_backslash_join(self):
        c = loads("k = a \\\n   b\\\\\nj = 1 \\\n; not comment\nl=x\\")
        self.assertEqual(c.get("", "k"), "a b\\\\")
        self.assertEqual(c.get("", "j"), "1")
        self.assertEqual(c.get("", "l"), "x")
        c = loads("k=v # c \\\n  more\n")  # join applies to comments too
        self.assertEqual(c.get("", "k"), "v")
        self.assertEqual(c.keys(""), ["k"])

    def test_join_line_numbers(self):
        self.assertEqual(perr('a=1\nb = "x" \\\n  y'), (2, 9))
        self.assertEqual(perr("; c\n\n[a\n"), (3, 1))

    def test_merge_and_case(self):
        c = loads("[a]\nX=1\n[b]\n[a]\ny=2\n")
        self.assertEqual(c.sections(), ["a", "b"])
        self.assertEqual(c.keys("a"), ["X", "y"])
        self.assertTrue(c.has("a", "x"))
        self.assertFalse(c.has("b", "x"))
        self.assertEqual(c.keys("b"), [])
        with self.assertRaises(KeyError):
            c.keys("c")
        self.assertEqual(loads("[A]\n[a]").sections(), ["A", "a"])
        self.assertFalse(c.has("a", "K"))  # Kelvin sign is not 'k'
        self.assertFalse(loads("[a]\nk=1").has("a", "K"))


class GetTests(unittest.TestCase):
    def test_inherit_and_default(self):
        c = loads("[a]\nk=1\n[a.b.c]\nj=2\n")
        self.assertEqual(c.get("a.b.c", "K"), "1")
        self.assertIsNone(c.get("a.b.c", "zz", None))
        self.assertEqual(c.get("a.b.c", "zz", ""), "")
        with self.assertRaises(KeyError):
            c.get("a.b", "zz")
        c = loads("g=1\n[a]\n")
        with self.assertRaises(KeyError):
            c.get("a", "g")
        self.assertEqual(c.get("", "g"), "1")

    def test_raw(self):
        c = loads('k="a$$b"\nj=${k}')
        self.assertEqual(c.get("", "k", raw=True), "a$$b")
        self.assertEqual(c.get("", "k"), "a$b")
        self.assertEqual(c.get("", "j", raw=True), "${k}")

    def test_getint(self):
        for t, v in [("1_000", 1000), ("007", 7), ("-0xFf", -255),
                     ("+5", 5), ("0X1_0", 16), ("0", 0)]:
            self.assertEqual(loads("k=" + t).getint("", "k"), v, t)
        for t in ["1__0", "_1", "1_", " 1", "1 ", "0x", "0x_1", "1.0", "",
                  "--1", "0b1", "0x1__0", "\u0661"]:
            with self.assertRaises(ValueError, msg=t):
                loads(f'k="{t}"').getint("", "k", 5)
        self.assertEqual(loads("k=" + "9" * 5000).getint("", "k"), 10 ** 5000 - 1)
        self.assertEqual(loads("").getint("", "k", 5), 5)
        with self.assertRaises(KeyError):
            loads("").getint("", "k")

    def test_getbool(self):
        for t, v in [("Yes", True), ("OFF", False), ("1", True), ("tRue", True),
                     ("no", False), ("0", False), ("on", True), ("false", False)]:
            self.assertIs(loads("k=" + t).getbool("", "k"), v)
        for t in ["", "y", "2", " yes", "yes "]:
            with self.assertRaises(ValueError):
                loads(f'k="{t}"').getbool("", "k", True)

    def test_getlist(self):
        def gl(v):
            return loads("k=" + v).getlist("", "k")
        self.assertEqual(gl("a, b ,c"), ["a", "b", "c"])
        self.assertEqual(gl(""), [])
        self.assertEqual(gl("a,,b, ,"), ["a", "b"])
        self.assertEqual(gl('a, "", b'), ["a", "", "b"])
        self.assertEqual(gl('a "b c" d, e'), ["a b c d", "e"])
        self.assertEqual(gl('a, " b "'), ["a", " b "])
        c = loads('k=a\n  b, c\nj="a, b"\nq="\\"x, y\\", z"')
        self.assertEqual(c.getlist("", "k"), ["a\nb", "c"])
        self.assertEqual(c.getlist("", "j"), ["a", "b"])
        self.assertEqual(c.getlist("", "q"), ["x, y", "z"])
        for bad in ['"\\"a"', '"\\"a\\\\q"', '"\\"a, b"']:
            with self.assertRaises(ValueError, msg=bad):
                loads("k=" + bad).getlist("", "k", [])
        self.assertEqual(loads("").getlist("", "k", [1]), [1])

    def test_interpolation(self):
        c = loads("a=1\nb=${a}-${:a}-$$\n[s]\nx=${:a}\ny=${s:x}${:b}\n"
                  "[s.t]\nz=${x}!\nw=${s:y}\n")
        self.assertEqual(c.get("", "b"), "1-1-$")
        self.assertEqual(c.get("s", "y"), "11-1-$")
        self.assertEqual(c.get("s.t", "z"), "1!")
        self.assertEqual(c.get("s.t", "w"), "11-1-$")
        self.assertEqual(c.get("", "b", "${nope"), "1-1-$")
        self.assertEqual(c.get("", "zz", "${nope"), "${nope")

    def test_interpolation_errors(self):
        texts = ["k=$x", "k=${", "k=a$", "k=${zz}", "k=${s:k}", "k=${k}",
                 "k=${a}\na=${k}", "k=${:}"]
        for t in texts:
            with self.assertRaises(InterpolationError, msg=t):
                loads(t).get("", "k", "d")
        c = loads("[a]\nx=1\n[a.b]\nx=${x}")
        with self.assertRaises(InterpolationError):
            c.get("a.b", "x", "d")
        self.assertEqual(c.get("a", "x"), "1")
        self.assertFalse(issubclass(InterpolationError, ValueError))
        with self.assertRaises(InterpolationError):
            loads("k=$x").getint("", "k", 1)


class SetTests(unittest.TestCase):
    def test_replace(self):
        c = loads("[a]\nK = 1 \\\n  2\n# c\n[b]\nk=3\n")
        c.set("a", "k", "new")
        self.assertEqual(dumps(c), "[a]\nK = new\n# c\n[b]\nk=3\n")
        c.set("a", "k", "")
        self.assertEqual(dumps(c), "[a]\nK =\n# c\n[b]\nk=3\n")

    def test_insert(self):
        c = loads("g=1\n[a]\nx=1\n  cont\n; c\n[b]\n[a]\n")
        c.set("a", "y", "2")
        c.set("b", "z", "3")
        c.set("", "h", "4")
        self.assertEqual(
            dumps(c), "g=1\nh = 4\n[a]\nx=1\n  cont\ny = 2\n; c\n[b]\nz = 3\n[a]\n")

    def test_global_empty_top(self):
        c = loads("; hi\n[a]\n")
        c.set("", "k", "v")
        self.assertEqual(dumps(c), "k = v\n; hi\n[a]\n")

    def test_new_section(self):
        c = loads("")
        c.set("a.b", "k", "v")
        self.assertEqual(dumps(c), "[a.b]\nk = v\n")
        c.set("c", "k", "v")
        self.assertEqual(dumps(c), "[a.b]\nk = v\n\n[c]\nk = v\n")
        c = loads("[a]\nk=1\n\n")
        c.set("b", "k", "1")
        self.assertEqual(dumps(c), "[a]\nk=1\n\n[b]\nk = 1\n")
        c = loads("k=1")
        c.set("b", "k", "1")
        self.assertEqual(dumps(c), "k=1\n\n[b]\nk = 1\n")

    def test_dangling_backslash(self):
        c = loads("a=1\\")
        c.set("b", "k", "v")
        self.assertEqual(dumps(c), "a=1\\\n\n[b]\nk = v\n")
        self.assertEqual(c.get("", "a"), "1")
        c = loads("[a]\nx=1 \\")
        c.set("a", "y", "2")
        self.assertEqual(dumps(c), "[a]\nx=1 \\\n\ny = 2\n")
        self.assertEqual(c.get("a", "x"), "1")
        c = loads("a = x\n  \\")  # blank continuation fragment must survive
        c.set("", "b", "1")
        self.assertEqual(c.get("", "a"), "x\n")
        self.assertEqual(c.get("", "b"), "1")

    def test_deep_interpolation(self):
        text = "".join(f"k{i} = ${{k{i + 1}}}\n" for i in range(1500)) + "k1500 = end\n"
        with self.assertRaises(InterpolationError):
            loads(text).get("", "k0")

    def test_only_same_section(self):
        c = loads("[a]\nk=1\n[b]\n")
        c.set("b", "k", "2")
        self.assertEqual(dumps(c), "[a]\nk=1\n[b]\nk = 2\n")

    def test_roundtrip_values(self):
        vals = ["", " a", "a ", "a;b", "a#", 'q"q', "b\\s", "l1\nl2\t\r",
                "\x00\x7f\x1f", "$x ${y}", "$$", "caf\u00e9 \U0001F600", "\u00a0",
                "=", "[x]", "a, b", "\ud800", "\\", "\n"]
        for v in vals:
            c = loads("")
            c.set("s", "k", v)
            self.assertEqual(c.get("s", "k", raw=True), v.replace("$", "$$"), repr(v))
            self.assertEqual(c.get("s", "k"), v, repr(v))
            self.assertEqual(loads(dumps(c)).get("s", "k"), v, repr(v))

    def test_format(self):
        c = loads("")
        c.set("", "a", "x y")
        c.set("", "b", " x")
        c.set("", "c", "a\x01\x7f\\")
        self.assertEqual(
            dumps(c), 'a = x y\nb = " x"\nc = "a\\u0001\\u007f\\\\"\n')

    def test_validation(self):
        c = loads("")
        with self.assertRaises(TypeError):
            c.set("a", "k", 1)
        for s, k in [("a b", "k"), ("a..b", "k"), ("a", "-k"), ("a", "k k"),
                     ("a", ""), ("", "a=b")]:
            with self.assertRaises(ValueError):
                c.set(s, k, "v")
        self.assertEqual(dumps(c), "")

    def test_default_config(self):
        self.assertEqual(Config().sections(), [])


if __name__ == "__main__":
    unittest.main()
