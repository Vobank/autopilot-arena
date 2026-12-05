import unittest

from inilite import Config, InterpolationError, ParseError, dumps, loads


def perr(text):
    try:
        loads(text)
    except ParseError as e:
        return (e.line, e.column)
    raise AssertionError("no ParseError for %r" % text)


class ParseTests(unittest.TestCase):
    def test_basic_and_global(self):
        c = loads("g = 1\n[a.b]\nK = v ; c\n[a.b]\nx=2\n")
        self.assertEqual(c.sections(), ["a.b"])
        self.assertEqual(c.keys(""), ["g"])
        self.assertEqual(c.keys("a.b"), ["K", "x"])
        self.assertEqual(c.get("a.b", "k"), "v")
        self.assertTrue(c.has("a.b", "X"))
        self.assertFalse(c.has("a", "x"))
        with self.assertRaises(KeyError):
            c.keys("zz")

    def test_empty(self):
        for t in ("", "  \n\t\n", "; c\n"):
            c = loads(t)
            self.assertEqual(c.sections(), [])
            self.assertEqual(dumps(c), t)
        with self.assertRaises(KeyError):
            loads("").keys("")

    def test_bom_crlf(self):
        c = loads("\ufeffa=1\r\n[s]\r\nb=2\r\n")
        self.assertEqual(dumps(c), "a=1\n[s]\nb=2\n")
        self.assertEqual(c.get("", "a"), "1")

    def test_other_linebreaks_not_breaks(self):
        c = loads("a=x\ry\u2028z")
        self.assertEqual(c.get("", "a"), "x\ry\u2028z")

    def test_unquoted(self):
        c = loads("a=;x\nb = ;x\nc = v#no\nd = v #yes\ne = C:\\dir\nf = x \"q\"\n")
        self.assertEqual(c.get("", "a"), ";x")
        self.assertEqual(c.get("", "b"), "")
        self.assertEqual(c.get("", "c"), "v#no")
        self.assertEqual(c.get("", "d"), "v")
        self.assertEqual(c.get("", "e"), "C:\\dir")
        self.assertEqual(c.get("", "f"), 'x "q"')

    def test_nbsp_is_not_whitespace(self):
        self.assertEqual(loads("a =\u00a0v\u00a0\n").get("", "a"), "\u00a0v\u00a0")

    def test_quoted(self):
        c = loads('a = "x\\ty\\u0041\\uD83D\\ude00\\"\\\\" ; c\nb = ""\n')
        self.assertEqual(c.get("", "a"), 'x\tyA\U0001F600"\\')
        self.assertEqual(c.get("", "b"), "")
        self.assertEqual(loads('a = "a" ;x').get("", "a"), "a")

    def test_quoted_errors(self):
        self.assertEqual(perr('a = "x\\q"'), (1, 7))
        self.assertEqual(perr('a = "\\u12"'), (1, 6))
        self.assertEqual(perr('a = "\\ud800"'), (1, 6))
        self.assertEqual(perr('a = "\\udc00"'), (1, 6))
        self.assertEqual(perr('a = "\\ud800\\u0041"'), (1, 6))
        self.assertEqual(perr('a = "abc'), (1, 5))
        self.assertEqual(perr('a = "a";x'), (1, 8))
        self.assertEqual(perr('a = "a" b'), (1, 9))

    def test_header_errors(self):
        self.assertEqual(perr("[a b]"), (1, 2))
        self.assertEqual(perr("[]"), (1, 2))
        self.assertEqual(perr("[a."), (1, 1))
        self.assertEqual(perr("\n[a]  x"), (2, 6))
        self.assertEqual(perr(" [a]"), (1, 2))
        loads("[a.b-c_1]  ; ok\n")

    def test_key_errors(self):
        self.assertEqual(perr("novalue"), (1, 1))
        self.assertEqual(perr("a b = 1"), (1, 1))
        self.assertEqual(perr("= 1"), (1, 1))
        self.assertEqual(perr(".a = 1"), (1, 1))
        self.assertEqual(perr("a=1\n[s]\nb=1\nB=2"), (4, 1))
        self.assertEqual(perr("a=1\n[s]\nx=1\n[s]\nX=1"), (5, 1))
        loads("a=1\n[s]\na=1\n")

    def test_indentation(self):
        c = loads("a =\n  one\n\ttwo ; c\nb = x\n  [not a header]\n  k = v\n")
        self.assertEqual(c.get("", "a"), "one\ntwo")
        self.assertEqual(c.get("", "b"), "x\n[not a header]\nk = v")
        self.assertEqual(perr("  x"), (1, 3))
        self.assertEqual(perr("a=1\n\n  x"), (3, 3))
        self.assertEqual(perr("a=1\n; c\n  x"), (3, 3))
        self.assertEqual(perr("[s]\n\t x"), (2, 3))
        self.assertEqual(perr('a=1\n  "x" y'), (2, 7))

    def test_backslash_join(self):
        c = loads("a = x\\\n   y\nb = z\\\\\nc = w \\\n; c\n")
        self.assertEqual(c.get("", "a"), "xy")
        self.assertEqual(c.get("", "b"), "z\\\\")
        self.assertEqual(c.get("", "c"), "w")
        self.assertEqual(loads("a = x\\").get("", "a"), "x")
        # join makes a comment part of a value line; columns are logical
        self.assertEqual(perr("a=1\nb = \\\n  \"x"), (2, 5))

    def test_line_numbers_after_join(self):
        self.assertEqual(perr("a=1\\\n\\\nb=2\nnovalue"), (4, 1))


class GetTests(unittest.TestCase):
    def test_inherit_and_default(self):
        c = loads("g=1\n[a]\nx=A\n[a.b.c]\ny=Y\n")
        self.assertEqual(c.get("a.b.c", "x"), "A")
        self.assertEqual(c.get("a.b.c", "X"), "A")
        self.assertEqual(c.get("q.r", "x", None), None)
        self.assertEqual(c.get("a", "g", "d"), "d")
        with self.assertRaises(KeyError):
            c.get("a", "g")
        self.assertEqual(c.get("", "g"), "1")

    def test_getint(self):
        c = loads("a=1_000\nb=007\nc=-0x_f\nd=0XfF\ne=-0x1_F\nf= 1\"\ng=1__0\nh=\"1 \"\n"
                  "i=+5\nj=1_\nk=\u0661\nl=0x\n")
        self.assertEqual(c.getint("", "a"), 1000)
        self.assertEqual(c.getint("", "b"), 7)
        self.assertEqual(c.getint("", "d"), 255)
        self.assertEqual(c.getint("", "e"), -31)
        self.assertEqual(c.getint("", "i"), 5)
        for k in "cfghjkl":
            with self.assertRaises(ValueError, msg=k):
                c.getint("", k, 5)
        self.assertEqual(c.getint("", "zz", 5), 5)
        with self.assertRaises(KeyError):
            c.getint("", "zz")

    def test_getbool(self):
        c = loads("a=Yes\nb=OFF\nc=1\nd=2\ne=\"true \"\n")
        self.assertIs(c.getbool("", "a"), True)
        self.assertIs(c.getbool("", "b"), False)
        self.assertIs(c.getbool("", "c"), True)
        for k in "de":
            with self.assertRaises(ValueError):
                c.getbool("", k, True)

    def test_getlist(self):
        c = loads('a = a "b c" d, x ,, "", "q,r"\nb =\nc = "a, b"\nd = x "y\n')
        self.assertEqual(c.getlist("", "a"), ["a b c d", "x", "", "q,r"])
        self.assertEqual(c.getlist("", "b"), [])
        self.assertEqual(c.getlist("", "c"), ["a", "b"])
        with self.assertRaises(ValueError):
            c.getlist("", "d", [])
        multi = loads("a = x,\n  y\n")
        self.assertEqual(multi.getlist("", "a"), ["x", "y"])
        bad = loads('a = x, y\\z\n')
        self.assertEqual(bad.getlist("", "a"), ["x", "y\\z"])

    def test_interpolation(self):
        c = loads("n = w\n[a]\nx = 1\ny = $${x} ${x}-${:n}-${a:x}\n"
                  "[a.b]\nz = ${y}!\nw=${x}\n[c]\np = ${q}\nq = ${p}\n"
                  "r = $\ns = ${x\nt = ${nope}\n[a.b]\nu=${a.b:x}\n")
        self.assertEqual(c.get("a", "y"), "${x} 1-w-1")
        self.assertEqual(c.get("a.b", "z"), "${x} 1-w-1!")
        self.assertEqual(c.get("a.b", "u", raw=True), "${a.b:x}")
        self.assertEqual(c.get("a.b", "u"), "1")
        self.assertEqual(c.get("a.b", "y", raw=True), "$${x} ${x}-${:n}-${a:x}")
        for k in "pqrst":
            with self.assertRaises(InterpolationError):
                c.get("c", k, "default")
        with self.assertRaises(InterpolationError):
            c.getint("c", "p", 1)
        self.assertFalse(issubclass(InterpolationError, ValueError))

    def test_inherited_cycle(self):
        c = loads("[a]\nx=1\n[a.b]\nx=${x}\n")
        with self.assertRaises(InterpolationError):
            c.get("a.b", "x")
        self.assertEqual(c.get("a", "x"), "1")

    def test_default_not_interpolated(self):
        self.assertEqual(loads("").get("", "k", "${x}"), "${x}")


class SetTests(unittest.TestCase):
    def test_replace(self):
        c = loads("; top\n[s]\nA = old \\\n  more\n  cont\nb=1\n")
        c.set("s", "a", "new")
        self.assertEqual(dumps(c), "; top\n[s]\nA = new\nb=1\n")
        c.set("s", "b", "")
        self.assertEqual(dumps(c), "; top\n[s]\nA = new\nb =\n")
        self.assertEqual(c.get("s", "b"), "")

    def test_new_key_placement(self):
        c = loads("[s]\na=1\n  c\n; end\n[t]\n")
        c.set("s", "n", "2")
        c.set("t", "m", "3")
        self.assertEqual(dumps(c), "[s]\na=1\n  c\nn = 2\n; end\n[t]\nm = 3\n")

    def test_global_keys(self):
        c = loads("[s]\na=1\n")
        c.set("", "g", "1")
        self.assertEqual(dumps(c), "g = 1\n[s]\na=1\n")
        c.set("", "h", "2")
        self.assertEqual(dumps(c), "g = 1\nh = 2\n[s]\na=1\n")
        self.assertEqual(c.sections(), ["s"])

    def test_new_section(self):
        c = loads("")
        c.set("a.b", "k", "v")
        self.assertEqual(dumps(c), "[a.b]\nk = v\n")
        c.set("c", "k", "v")
        self.assertEqual(dumps(c), "[a.b]\nk = v\n\n[c]\nk = v\n")
        d = loads("a=1\n\n")
        d.set("s", "k", "v")
        self.assertEqual(dumps(d), "a=1\n\n[s]\nk = v\n")
        e = loads("a=1")
        e.set("s", "k", "v")
        self.assertEqual(dumps(e), "a=1\n\n[s]\nk = v\n")

    def test_set_only_in_own_section(self):
        c = loads("[a]\nx=1\n[a.b]\n")
        c.set("a.b", "x", "2")
        self.assertEqual(dumps(c), "[a]\nx=1\n[a.b]\nx = 2\n")

    def test_roundtrip_values(self):
        tricky = ["", " a", "a ", 'q"q', "b\\s", "a;b", "a#b", "$x ${y}", "l1\nl2",
                  "\t", "\x00\x7f\x1f", "C:\\dir", "é☃\U0001F600", "a,b", "[x]", "=", "\u00a0"]
        for v in tricky:
            c = loads("[s]\nk=old\n")
            c.set("s", "k", v)
            c.set("s", "new", v)
            c = loads(dumps(c))
            self.assertEqual(c.get("s", "k"), v, repr(v))
            self.assertEqual(c.get("s", "new"), v, repr(v))
        c = loads("")
        c.set("", "k", "a\x1fb")
        self.assertEqual(dumps(c), 'k = "a\\u001fb"\n')
        c.set("", "j", "$")
        self.assertIn("j = $$\n", dumps(c))

    def test_validation(self):
        c = loads("")
        with self.assertRaises(TypeError):
            c.set("s", "k", 1)
        for sec, key in [("a b", "k"), ("a..b", "k"), ("s", "bad key"), ("s", ""), ("s", "-k")]:
            with self.assertRaises(ValueError):
                c.set(sec, key, "v")
        self.assertEqual(dumps(c), "")

    def test_trailing_backslash_not_joined(self):
        c = loads("a = 1\\")
        c.set("", "b", "2")
        self.assertEqual(dumps(c), "a = 1\nb = 2\n")
        self.assertEqual(c.get("", "a"), "1")


class DumpsTests(unittest.TestCase):
    def test_roundtrip(self):
        t = ("; c\n\n[a]\nx  =  1 ; z\n  cont\ny = \"q\" # n\nz = a\\\n   b\n\n"
             "[b.c]\n\t# tab comment\nk=v")
        self.assertEqual(dumps(loads(t)), t)


if __name__ == "__main__":
    unittest.main()


class RegressionTests(unittest.TestCase):
    def test_surrogate_pair_needs_backslash(self):
        with self.assertRaises(ParseError):
            loads('k = "\\ud83dxude00"')

    def test_set_after_joined_comment_tail(self):
        c = loads("k = a\\\n; x\\")
        c.set("", "new", "v")
        self.assertEqual(c.get("", "k"), "a; x")
        self.assertEqual(c.get("", "new"), "v")

    def test_long_chain_and_cycle(self):
        n = 3000
        c = loads("k0 = 1\n" + "".join("k%d = ${k%d}\n" % (i, i - 1) for i in range(1, n)))
        self.assertEqual(c.get("", "k%d" % (n - 1)), "1")
        cyc = loads("".join("k%d = ${k%d}\n" % (i, (i + 1) % n) for i in range(n)))
        with self.assertRaises(InterpolationError):
            cyc.get("", "k0")

    def test_expansion_bomb(self):
        t = "a0 = xx\n" + "".join("a%d = ${a%d}${a%d}\n" % (i, i - 1, i - 1) for i in range(1, 40))
        with self.assertRaises(InterpolationError):
            loads(t).get("", "a39")
