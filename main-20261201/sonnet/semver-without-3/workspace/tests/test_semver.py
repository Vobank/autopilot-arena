import unittest

from semver import Version, satisfies, max_satisfying, sort_versions

V = Version.parse


class ParseTests(unittest.TestCase):
    def test_valid(self):
        v = V("1.2.3-alpha.1.x-y+001.b")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y"))
        self.assertEqual(v.build, ("001", "b"))
        self.assertEqual(str(v), "1.2.3-alpha.1.x-y+001.b")
        self.assertEqual(V("0.0.0").prerelease, ())

    def test_invalid(self):
        for s in ["", "1", "1.2", "01.2.3", "1.02.3", "1.2.3-", "1.2.3+", "v1.2.3",
                  " 1.2.3", "1.2.3 ", "1.2.3\n", "1.2.3-01", "1.2.3-a..b", "1.2.3-a_b",
                  "1.2.3+a..b", "1.2.3-a+", "١.2.3", "1.2.3.4"]:
            with self.assertRaises(ValueError, msg=s):
                V(s)

    def test_prerelease_numeric_vs_leading_zero_alnum(self):
        self.assertEqual(V("1.0.0-0").prerelease, (0,))
        self.assertEqual(V("1.0.0-0a").prerelease, ("0a",))


class OrderTests(unittest.TestCase):
    def test_spec_chain(self):
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                 "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "2.0.0"]
        vs = [V(s) for s in chain]
        for i, a in enumerate(vs):
            for j, b in enumerate(vs):
                self.assertEqual(a < b, i < j)
                self.assertEqual(a <= b, i <= j)
                self.assertEqual(a > b, i > j)
                self.assertEqual(a >= b, i >= j)
                self.assertEqual(a == b, i == j)

    def test_numeric_not_lexical(self):
        self.assertLess(V("1.9.0"), V("1.10.0"))

    def test_build_ignored(self):
        self.assertEqual(V("1.0.0+a"), V("1.0.0+b"))
        self.assertEqual(hash(V("1.0.0+a")), hash(V("1.0.0")))
        self.assertEqual(len({V("1.0.0+a"), V("1.0.0+b")}), 1)

    def test_other_type(self):
        self.assertNotEqual(V("1.0.0"), "1.0.0")


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng!r}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng!r}")

    def test_any(self):
        for r in ["", "   ", "*", "x", "X", ">=*", "<=*", "1.0.0 || "]:
            self.check(r, yes=["0.0.0", "9.9.9"], no=["1.0.0-a"] if r != "1.0.0 || " else [])
        self.check("<*", no=["0.0.0", "1.0.0"])
        self.check(">*", no=["0.0.0", "1.0.0"])

    def test_partials(self):
        self.check("1.2", yes=["1.2.0", "1.2.9"], no=["1.3.0", "1.1.9", "1.3.0-0"])
        self.check("=1.2", yes=["1.2.5"], no=["1.3.0"])
        self.check("1", yes=["1.0.0", "1.9.9"], no=["2.0.0", "0.9.9"])
        self.check("1.x", yes=["1.5.0"], no=["2.0.0"])
        self.check("1.2.*", yes=["1.2.7"], no=["1.3.0"])
        self.check(">=1.2", yes=["1.2.0", "2.0.0"], no=["1.1.9"])
        self.check(">1.2", yes=["1.3.0"], no=["1.2.9"])
        self.check(">1", yes=["2.0.0"], no=["1.9.9"])
        self.check("<1.2", yes=["1.1.9"], no=["1.2.0"])
        self.check("<=1.2", yes=["1.2.9"], no=["1.3.0"])
        self.check("<=1", yes=["1.9.9"], no=["2.0.0"])
        self.check("1.2.3", yes=["1.2.3", "1.2.3+b"], no=["1.2.4"])
        self.check(">1.2.3 <=1.2.5", yes=["1.2.4", "1.2.5"], no=["1.2.3", "1.2.6"])

    def test_invalid(self):
        for r in ["1.2-beta", "1.x.3", ">= 1.2.3", "^1.2", "~1", "^x", "~1.2.x", "foo", "1.2.3.4",
                  "01.2.3", "1.2.3 - ", "- 1.2.3", "1.2.3 - 2 - 3", "1.2.3 -2.0.0", "<>1.2.3",
                  "1.2.3 || foo", "==1.2.3", ">=>1", "1.x-beta", "1.2.3-01", "^1.2.3 - 2"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)
        with self.assertRaises(ValueError):
            satisfies("bad", "*")
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "bad")

    def test_caret_tilde(self):
        self.check("^1.2.3", yes=["1.2.3", "1.9.9"], no=["1.2.2", "2.0.0", "2.0.0-0"])
        self.check("^0.2.3", yes=["0.2.9"], no=["0.3.0", "0.2.2"])
        self.check("^0.0.3", yes=["0.0.3"], no=["0.0.4", "0.0.2"])
        self.check("~1.2.3", yes=["1.2.9"], no=["1.3.0", "1.2.2"])
        self.check("^1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3-beta.3", "1.4.0"],
                   no=["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0"])
        self.check("~1.2.3-beta.2", yes=["1.2.3-beta.4", "1.2.5"], no=["1.3.0"])

    def test_hyphen(self):
        self.check("1.2.3 - 2.3.4", yes=["1.2.3", "2.3.4"], no=["2.3.5", "1.2.2"])
        self.check("1.2 - 2.3.4", yes=["1.2.0"], no=["1.1.9"])
        self.check("1.2.3 - 2.3", yes=["2.3.9"], no=["2.4.0"])
        self.check("1.2.3 - 2", yes=["2.9.9"], no=["3.0.0"])
        self.check("1.2.3-beta.1 - 2", yes=["1.2.3-beta.2", "1.5.0"], no=["1.2.3-beta.0"])
        self.check("1.2.3 - 2.0.0 || 5.0.0", yes=["5.0.0", "1.5.0"], no=["4.0.0"])

    def test_or(self):
        self.check("^1.0.0 || ^3.0.0", yes=["1.5.0", "3.1.0"], no=["2.0.0"])

    def test_prerelease_rule(self):
        self.check(">1.2.3", no=["1.2.4-beta", "1.2.3-beta"])
        self.check(">1.2.3-beta.1", yes=["1.2.3-beta.2", "1.2.3"], no=["1.2.4-beta"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"])
        self.check("^1.2.3", no=["1.5.0-beta"])
        self.check(">=1.2.3-a <1.3.0", yes=["1.2.3-b"], no=["1.2.4-b"])
        self.check("1.2.3-beta", yes=["1.2.3-beta"], no=["1.2.3-gamma"])
        self.check(">=1.2.3-a || >=1.0.0", yes=["1.2.3-b"])
        # user-written prerelease in a different set does not help
        self.check(">=1.0.0 || =1.2.3-a", no=["1.2.3-b"])
        self.check("*", no=["1.0.0-a"])

    def test_string_or_version(self):
        self.assertTrue(satisfies(V("1.2.3"), "^1.0.0"))


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "bad", "1.5.0", "2.0.0", "1.2.0"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.5.0")
        self.assertIsNone(max_satisfying(vs, ">=3"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertEqual(max_satisfying(["1.0.0+b", "1.0.0+a"], "1"), "1.0.0+b")
        with self.assertRaises(ValueError):
            max_satisfying(vs, "nope")

    def test_sort(self):
        self.assertEqual(sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0"]),
                         ["0.9.0", "1.0.0-rc.1", "1.0.0"])
        self.assertEqual(sort_versions(["1.0.0+b", "0.1.0", "1.0.0+a"]),
                         ["0.1.0", "1.0.0+b", "1.0.0+a"])
        self.assertEqual(sort_versions([]), [])
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])


if __name__ == "__main__":
    unittest.main()
