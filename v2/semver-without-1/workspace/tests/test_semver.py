import unittest

from semver import Version, max_satisfying, satisfies, sort_versions


class ParseTests(unittest.TestCase):
    def test_valid(self):
        v = Version.parse("1.2.3-alpha.1.0-x+001.b")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "0-x"))
        self.assertEqual(v.build, ("001", "b"))
        self.assertEqual(str(v), "1.2.3-alpha.1.0-x+001.b")
        self.assertEqual(Version.parse("0.0.0").prerelease, ())

    def test_invalid(self):
        for s in ["", "1", "1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03",
                  "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n", "1.2.3-", "1.2.3+",
                  "1.2.3-01", "1.2.3-a..b", "1.2.3-a.", "1.2.3+a..b",
                  "1.2.3-é", "-1.2.3", "1.2.3-a+b+c", "١.٢.٣"]:
            with self.assertRaises(ValueError, msg=s):
                Version.parse(s)

    def test_prerelease_ident_forms(self):
        self.assertEqual(Version.parse("1.0.0-0").prerelease, (0,))
        self.assertEqual(Version.parse("1.0.0-0a").prerelease, ("0a",))
        self.assertEqual(Version.parse("1.0.0+01").build, ("01",))


class OrderTests(unittest.TestCase):
    def test_spec_example_order(self):
        order = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta",
                 "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11",
                 "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "2.0.0"]
        vs = [Version.parse(s) for s in order]
        for i, a in enumerate(vs):
            for j, b in enumerate(vs):
                self.assertEqual(a < b, i < j)
                self.assertEqual(a <= b, i <= j)
                self.assertEqual(a > b, i > j)
                self.assertEqual(a >= b, i >= j)
                self.assertEqual(a == b, i == j)
                self.assertEqual(a != b, i != j)

    def test_numeric_not_lexical(self):
        self.assertLess(Version.parse("2.0.0"), Version.parse("10.0.0"))

    def test_build_ignored(self):
        a, b = Version.parse("1.0.0+a"), Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b}), 1)

    def test_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.1"


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng!r}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng!r}")

    def test_any(self):
        for r in ["", "   ", "*", "x", "X", ">=*", "<=*", "||", "1.0.0 || "]:
            self.check(r, yes=["0.0.0", "9.9.9"])
        self.check("", no=["1.0.0-beta"])

    def test_nothing(self):
        self.check("<*", no=["0.0.0", "1.0.0"])
        self.check(">*", no=["0.0.0", "1.0.0"])

    def test_plain_and_partial(self):
        self.check("1.2.3", yes=["1.2.3", "1.2.3+b"], no=["1.2.4", "1.2.2"])
        self.check("=1.2.3", yes=["1.2.3"], no=["1.2.4"])
        self.check("1.2", yes=["1.2.0", "1.2.9"], no=["1.3.0", "1.1.9", "1.3.0-0"])
        self.check("1", yes=["1.0.0", "1.9.9"], no=["2.0.0", "0.9.9"])
        self.check("1.x", yes=["1.5.0"], no=["2.0.0"])
        self.check("1.2.*", yes=["1.2.7"], no=["1.3.0"])
        self.check("x.x.x", yes=["3.0.0"])
        self.check("=1", yes=["1.4.0"], no=["2.0.0"])

    def test_operators(self):
        self.check(">=1.2", yes=["1.2.0", "2.0.0"], no=["1.1.9"])
        self.check(">1.2", yes=["1.3.0"], no=["1.2.9"])
        self.check(">1", yes=["2.0.0"], no=["1.9.9"])
        self.check("<1.2", yes=["1.1.9"], no=["1.2.0"])
        self.check("<=1.2", yes=["1.2.9"], no=["1.3.0"])
        self.check("<=1", yes=["1.9.9"], no=["2.0.0"])
        self.check(">1.2.3", yes=["1.2.4"], no=["1.2.3"])
        self.check("<=1.2.3", yes=["1.2.3"], no=["1.2.4"])
        self.check(">=1.x", yes=["1.0.0"], no=["0.9.0"])

    def test_and_or(self):
        self.check(">=1.2.3 <2.0.0", yes=["1.5.0"], no=["2.0.0", "1.2.2"])
        self.check("  >=1   <2  ", yes=["1.5.0"])
        self.check("<1 || >=3", yes=["0.5.0", "3.0.0"], no=["2.0.0"])

    def test_caret_tilde(self):
        self.check("^1.2.3", yes=["1.2.3", "1.9.0"], no=["2.0.0", "1.2.2"])
        self.check("^0.2.3", yes=["0.2.9"], no=["0.3.0", "0.2.2"])
        self.check("^0.0.3", yes=["0.0.3"], no=["0.0.4"])
        self.check("~1.2.3", yes=["1.2.9"], no=["1.3.0"])
        self.check("^1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3-beta.3", "1.5.0"],
                   no=["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0"])

    def test_hyphen(self):
        self.check("1.2.3 - 2.3.4", yes=["1.2.3", "2.3.4"], no=["2.3.5", "1.2.2"])
        self.check("1.2 - 2.3.4", yes=["1.2.0"], no=["1.1.9"])
        self.check("1.2.3 - 2.3", yes=["2.3.9"], no=["2.4.0"])
        self.check("1.2.3 - 2", yes=["2.9.9"], no=["3.0.0"])
        self.check("1.0.0 - 2.0.0 || 5.0.0", yes=["5.0.0", "1.5.0"])

    def test_prerelease_rule(self):
        self.check(">1.2.3", no=["1.2.4-beta"], yes=["1.2.4"])
        self.check(">1.2.3-beta.1", yes=["1.2.3-beta.2", "1.2.3"],
                   no=["1.2.4-beta.2", "1.2.3-beta.1"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"])
        self.check("^1.2.3-beta.2 || >=4", no=["4.0.0-rc.1"])
        self.check("1.2.3-beta - 2", yes=["1.2.3-rc.1"], no=["1.5.0-rc.1"])
        self.check("1.2.3-beta", yes=["1.2.3-beta"], no=["1.2.3-alpha"])
        self.check("*", no=["1.0.0-a"])
        # gating is per set
        self.check(">1.2.3-a <1.2.4 || >=2", yes=["1.2.3-b"], no=["2.0.0-b"])
        # generated -0 bound does not enable prereleases
        self.check("1.2", no=["1.2.5-beta"])

    def test_version_objects(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            satisfies("nope", "*")
        for r in ["1.2-beta", "1.x.3", "x.2", "^1.2", "~1", "^*", ">= 1.2.3",
                  "v1.2.3", "1.2.3.4", ">>1", "1.2.3 - ", "- 1.2.3",
                  "1 - 2 - 3", ">=1 - 2", "1 - 2 <3", "1.2.x-beta", "01.2.3",
                  "1.2.3-", "foo", "=<1", "<=", "1.2.3 -2.0.0", "^1.2.3 -"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)

    def test_invalid_range_checked_even_if_no_candidates(self):
        with self.assertRaises(ValueError):
            max_satisfying([], "1.x.3")


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "bad", "1.2.3", "1.10.0", "2.0.0", "1.11.0-beta"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.10.0")
        self.assertEqual(max_satisfying(vs, ">=3"), None)
        self.assertEqual(max_satisfying([], "*"), None)
        self.assertEqual(max_satisfying(["1.0.0+x", "0.1.0"], "1"), "1.0.0+x")
        self.assertEqual(max_satisfying(["1.1.0-beta", "1.0.0"], ">=1.1.0-alpha"),
                         "1.1.0-beta")

    def test_sort(self):
        vs = ["1.0.0+b", "1.0.0-rc.1", "0.9.0", "1.0.0+a", "1.0.0"]
        self.assertEqual(sort_versions(vs),
                         ["0.9.0", "1.0.0-rc.1", "1.0.0+b", "1.0.0+a", "1.0.0"])
        self.assertEqual(vs[0], "1.0.0+b")  # input untouched
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])
        self.assertEqual(sort_versions([]), [])


if __name__ == "__main__":
    unittest.main()
