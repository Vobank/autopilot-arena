import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def perr(text):
    with unittest.TestCase().assertRaises(ParseError) as cm:
        loads(text)
    return cm.exception.line, cm.exception.column


class ParseTests(unittest.TestCase):
    def test_basic(self):
        c = loads("g=1\n[a.b]\nKey = v ; c\nk2=;x\nk3 = ;x\n")
        self.assertEqual(c.sections(), ["a.b"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.get("a.b", "key"), "v")
        self.assertEqual(c.get("a.b", "k2"), ";x")
        self.assertEqual(c.get("a.b", "k3"), "")
        self.assertEqual(c.keys("a.b"), ["Key", "k2", "k3"])

    def test_crlf_bom_lone_cr(self):
        c = loads("\ufeffa=1\r\nb=2\rx\r\n")
        self.assertEqual(c.get("", "b"), "2\rx")
        self.assertEqual(dumps(c), "a=1\nb=2\rx\n")

    def test_roundtrip(self):
        for t in ["", "  ", "\n", "a = 1\n\n; c\n[s]\n  # x\nk=v\\\n  w\n",
                  "a=1", "a=1\\", "[s] ; c\nk = \"q\" ;c\n  more\n"]:
            self.assertEqual(dumps(loads(t)), t)

    def test_join_and_continuation(self):
        c = loads("a = x\\\n   y\nb =\n  one\n  two ; c\n")
        self.assertEqual(c.get("", "a"), "xy")
        self.assertEqual(c.get("", "b"), "one\ntwo")
        self.assertEqual(loads("a = 1 ; c\\\nd\n").get("", "a"), "1")
        self.assertEqual(loads("a = 1\\\\\n").get("", "a"), "1\\\\")

    def test_errors(self):
        self.assertEqual(perr("  a=1"), (1, 3))
        self.assertEqual(perr("a=1\n; c\n  b"), (3, 3))
        self.assertEqual(perr("[a b]"), (1, 2))
        self.assertEqual(perr("x=1\n[a"), (2, 1))
        self.assertEqual(perr("[a] x"), (1, 5))
        self.assertEqual(perr("[a];x"), (1, 4))
        self.assertEqual(perr("novalue"), (1, 1))
        self.assertEqual(perr("a b = 1"), (1, 1))
        self.assertEqual(perr("A=1\n\na=2"), (3, 1))
        self.assertEqual(perr("[s]\na=1\n[s]\nA=2"), (4, 1))
        self.assertEqual(perr('a = "x'), (1, 5))
        self.assertEqual(perr('a = "x";y'), (1, 8))
        self.assertEqual(perr('a = "x\\q"'), (1, 7))
        self.assertEqual(perr('a = "\\u12"'), (1, 6))
        self.assertEqual(perr('a = "\\ud800"'), (1, 6))
        self.assertEqual(perr('a = "\\udc00"'), (1, 6))
        self.assertEqual(perr("a=1\n[b]\n  c"), (3, 3))
        self.assertEqual(perr("a\\\n=\n  \\\n  x\n[b]\n  y"), (6, 3))
        self.assertEqual(perr(chr(92)), (1, 1))  # empty logical line
        self.assertEqual(str(ParseError("m", 2, 3)), "2:3: m")
        self.assertFalse(issubclass(InterpolationError, ValueError))

    def test_quoted(self):
        c = loads('a = "x\\n\\t\\"\\\\ \\u00E9 \\ud83d\\ude00" ;c\nb = "a" ;x\nc = C:\\dir\n')
        self.assertEqual(c.get("", "a"), 'x\n\t"\\ \u00e9 \U0001F600')
        self.assertEqual(c.get("", "c"), "C:\\dir")

    def test_sections_merge_and_nbsp(self):
        c = loads("[a]\nx=1\n[b]\n[a]\ny=2\n")
        self.assertEqual(c.sections(), ["a", "b"])
        self.assertEqual(c.keys("a"), ["x", "y"])
        self.assertEqual(loads("a =\u00a0v\u00a0\n").get("", "a"), "\u00a0v\u00a0")
        with self.assertRaises(KeyError):
            c.keys("zz")


class GetTests(unittest.TestCase):
    def test_inherit_default_raw(self):
        c = loads("[a]\nx=1\n[a.b.c]\ny=2\n")
        self.assertEqual(c.get("a.b.c", "X"), "1")
        self.assertTrue(c.has("a.b.c", "y"))
        self.assertFalse(c.has("a.b.c", "x"))
        self.assertEqual(c.get("q", "x", default=None), None)
        self.assertEqual(c.get("q", "x", "d"), "d")
        with self.assertRaises(KeyError):
            c.get("q", "x")
        self.assertEqual(loads("g=1\n").get("a", "g", "d"), "d")
        self.assertEqual(loads("a = $$\n").get("", "a", raw=True), "$$")

    def test_int(self):
        c = loads("a=1_000\nb=007\nc=-0x1F\nd=1__0\ne=\"1 \"\nf=0x_1\ng=+5\nh=\n")
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "c"), -31)
        self.assertEqual(c.getint("", "g"), 5)
        for k in "defh":
            with self.assertRaises(ValueError):
                c.getint("", k, 3)
        self.assertEqual(c.getint("", "zz", 3), 3)

    def test_bool(self):
        c = loads("a=Yes\nb=OFF\nc=\" on\"\n")
        self.assertIs(c.getbool("", "a"), True)
        self.assertIs(c.getbool("", "b"), False)
        with self.assertRaises(ValueError):
            c.getbool("", "c", True)

    def test_list(self):
        c = loads('a = a "b c" d, , "", x\nb =\nc = "a, b"\nd = "\\"x,y\\", z"\n')
        self.assertEqual(c.getlist("", "a"), ["a b c d", "", "x"])
        self.assertEqual(c.getlist("", "b"), [])
        self.assertEqual(c.getlist("", "c"), ["a", "b"])
        self.assertEqual(c.getlist("", "d"), ["x,y", "z"])

    def test_list_errors(self):
        c = loads('a = x, "b\nb = "\\\\q"\n')
        with self.assertRaises(ValueError):
            c.getlist("", "a")
        c = loads('b = x "\\q"\n')
        with self.assertRaises(ValueError):
            c.getlist("", "b")

    def test_interpolation(self):
        c = loads("g = G\n[a]\nx = 1\ny = ${x}-${:g}-$$\n[a.b]\nz = ${a:y}\n"
                  "w = ${x}\n[c]\nd = ${e}\ne = ${d}\nf = $\nh = ${nope}\nu = ${x\n")
        self.assertEqual(c.get("a", "y"), "1-G-$")
        self.assertEqual(c.get("a.b", "z"), "1-G-$")
        for k in "dfhu":
            with self.assertRaises(InterpolationError):
                c.get("c", k, "default")
        self.assertEqual(c.get("a.b", "w"), "1")
        self.assertEqual(c.getint("a", "x"), 1)

    def test_interpolation_inherited_cycle(self):
        c = loads("[a]\nx=1\n[a.b]\nx=${x}\n")
        with self.assertRaises(InterpolationError):
            c.get("a.b", "x")
        self.assertEqual(c.get("a", "x"), "1")


class SetTests(unittest.TestCase):
    def test_replace_existing(self):
        c = loads("[a]\nK = old\\\n  more\nz=1\n")
        c.set("a", "k", "new")
        self.assertEqual(dumps(c), "[a]\nK = new\nz=1\n")
        c.set("a", "K", "")
        self.assertEqual(dumps(c), "[a]\nK =\nz=1\n")

    def test_new_key_positions(self):
        c = loads("[a]\nx=1\n  c\n; note\n[b]\n[a]\n")
        c.set("a", "y", "2")
        c.set("b", "z", "3")
        c.set("", "g", "0")
        self.assertEqual(dumps(c), "g = 0\n[a]\nx=1\n  c\ny = 2\n; note\n[b]\nz = 3\n[a]\n")

    def test_new_section(self):
        c = loads("")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "[s]\nk = v\n")
        c = loads("a=1")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "a=1\n\n[s]\nk = v\n")
        c = loads("a=1\n\n")
        c.set("s", "k", "v")
        self.assertEqual(dumps(c), "a=1\n\n[s]\nk = v\n")

    def test_dangling_backslash(self):
        c = loads("a=1\\")
        c.set("", "b", "2")
        self.assertEqual(dumps(c), "a=1\nb = 2\n")
        self.assertEqual(c.get("", "a"), "1")

    def test_roundtrip_values(self):
        for v in ["", "plain", " lead", "trail\t", 'q"uote', "back\\slash", "a;b", "#h",
                  "line\nbreak", "\x00\x1f\x7f", "$x ${y}", "\r", "caf\u00e9", "a=b"]:
            c = loads("")
            c.set("s", "k", v)
            c.set("s", "k2", "tmp")
            c.set("s", "k2", v)
            c2 = loads(dumps(c))
            self.assertEqual(c2.get("s", "k"), v)
            self.assertEqual(c.get("s", "k2"), v)

    def test_dollar_and_encoding(self):
        c = loads("")
        c.set("", "k", "$x")
        self.assertEqual(dumps(c), "k = $$x\n")
        self.assertEqual(c.get("", "k"), "$x")
        c.set("", "q", "\x01\x7f\"")
        self.assertEqual(dumps(c), 'k = $$x\nq = "\\u0001\\u007f\\""\n')

    def test_validation(self):
        c = loads("")
        with self.assertRaises(TypeError):
            c.set("a", "k", 1)
        with self.assertRaises(ValueError):
            c.set("a b", "k", "v")
        with self.assertRaises(ValueError):
            c.set("a", "-k", "v")


class EdgeTests(unittest.TestCase):
    def test_even_backslashes_and_comment_join(self):
        c = loads("k = a\\\\\n  b\n")
        self.assertEqual(c.get("", "k"), "a\\\\\nb")
        c = loads("a = x ;c\\\nb=1\n")
        self.assertEqual(c.keys(""), ["a"])

    def test_deep_chain_resolves_and_deep_cycle_raises(self):
        n = 5000
        text = "\n".join(f"k{i} = ${{k{i + 1}}}" for i in range(n))
        self.assertEqual(loads(text + f"\nk{n} = end\n").get("", "k0"), "end")
        with self.assertRaises(InterpolationError):
            loads(text + f"\nk{n} = ${{k0}}\n").get("", "k0")

    def test_set_global_top_and_header_only_section(self):
        c = loads("; top\n[s]\n")
        c.set("", "g", "1")
        c.set("s", "k", "2")
        self.assertEqual(dumps(c), "g = 1\n; top\n[s]\nk = 2\n")
        self.assertEqual(c.keys(""), ["g"])

    def test_int_edge_cases(self):
        c = loads("a = 0X1_F\nb = 1_\nc = _1\nd = 0x\ne = 1.0\nf = -0\ng = ١\n")
        self.assertEqual(c.getint("", "a"), 31)
        self.assertEqual(c.getint("", "f"), 0)
        for k in "bcdeg":
            with self.assertRaises(ValueError):
                c.getint("", k)

    def test_list_multiline_and_quoted_empty(self):
        c = loads("a = x,\n  y ,\n  z\nb = \"\\\"\\\", p\"\n")
        self.assertEqual(c.getlist("", "a"), ["x", "y", "z"])
        self.assertEqual(c.getlist("", "b"), ["", "p"])

    def test_bool_all_words(self):
        for word, expected in [("yes", True), ("No", False), ("ON", True), ("oFf", False),
                               ("True", True), ("FALSE", False), ("1", True), ("0", False)]:
            self.assertIs(loads(f"k = {word}\n").getbool("", "k"), expected)
        for bad in ["2", "y", "truee", "t rue"]:
            with self.assertRaises(ValueError):
                loads(f"k = {bad}\n").getbool("", "k", True)

    def test_interpolation_diamond_and_escapes(self):
        c = loads("a = ${b}${b}\nb = ${c}-${c}\nc = z\nd = $$${c}\ne = x$\nf = ${\n")
        self.assertEqual(c.get("", "a"), "z-zz-z")
        self.assertEqual(c.get("", "d"), "$z")
        for k in "ef":
            with self.assertRaises(InterpolationError):
                c.get("", k, "default")
        self.assertEqual(c.get("", "e", raw=True), "x$")

    def test_whitespace_is_only_space_and_tab(self):
        self.assertEqual(perr("a = 1"), (1, 1))
        self.assertEqual(perr(" a = 1"), (1, 1))
        c = loads("a\t=\t1\t;c\n[s]\t# c\n")
        self.assertEqual(c.get("", "a"), "1")
        self.assertEqual(c.sections(), ["s"])
        self.assertEqual(loads("a = 1 b = 2\n").get("", "a"), "1 b = 2")

    def test_error_columns_on_continuations_and_joins(self):
        # continuation line: column is within that logical line
        self.assertEqual(perr('k =\n  "a\\q"\n'), (2, 5))
        # backslash join: line is the first physical line, column indexes the joined text
        self.assertEqual(perr('k = "a" \\\n x\n'), (1, 9))

    def test_keys_and_sections_listing(self):
        c = loads("z=1\n[b]\nB=1\n[a]\n[b]\nA=2\n")
        self.assertEqual(c.sections(), ["b", "a"])
        self.assertEqual(c.keys("b"), ["B", "A"])
        self.assertEqual(c.keys("a"), [])
        self.assertEqual(c.keys(""), ["z"])
        self.assertEqual(loads("[x]\n").sections(), ["x"])
        with self.assertRaises(KeyError):
            loads("[x]\n").keys("")

    def test_global_inheritance_excluded(self):
        c = loads("g=1\n")
        self.assertEqual(c.get("a", "g", "d"), "d")
        self.assertEqual(c.get("", "g"), "1")


if __name__ == "__main__":
    unittest.main()
