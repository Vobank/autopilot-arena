import unittest

from semver import Version, max_satisfying, satisfies


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng!r}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng!r}")

    def test_any(self):
        for r in ["", "   ", "*", "x", "X", ">=*", "<=*", "1.0.0 || ", " || "]:
            self.check(r, yes=["0.0.0", "9.9.9"])
        self.check("*", no=["1.0.0-beta"])

    def test_never(self):
        for r in ["<*", ">*"]:
            self.check(r, no=["0.0.0", "1.2.3"])

    def test_exact_and_ops(self):
        self.check("1.2.3", yes=["1.2.3", "1.2.3+b"], no=["1.2.4", "1.2.2"])
        self.check("=1.2.3", yes=["1.2.3"], no=["1.2.4"])
        self.check(">1.2.3", yes=["1.2.4", "2.0.0"], no=["1.2.3"])
        self.check(">=1.2.3", yes=["1.2.3"], no=["1.2.2"])
        self.check("<1.2.3", yes=["1.2.2"], no=["1.2.3"])
        self.check("<=1.2.3", yes=["1.2.3"], no=["1.2.4"])

    def test_partials(self):
        self.check("1.2", yes=["1.2.0", "1.2.9"], no=["1.3.0", "1.1.9"])
        self.check("1", yes=["1.0.0", "1.9.9"], no=["2.0.0", "0.9.9"])
        self.check("1.x", yes=["1.5.0"], no=["2.0.0"])
        self.check("1.2.*", yes=["1.2.7"], no=["1.3.0"])
        self.check("=1.X.x", yes=["1.0.0"], no=["2.0.0"])
        self.check(">=1.2", yes=["1.2.0"], no=["1.1.9"])
        self.check(">1.2", yes=["1.3.0"], no=["1.2.9"])
        self.check(">1", yes=["2.0.0"], no=["1.9.9"])
        self.check("<1.2", yes=["1.1.9"], no=["1.2.0"])
        self.check("<=1.2", yes=["1.2.9"], no=["1.3.0"])
        self.check("<=1", yes=["1.9.9"], no=["2.0.0"])
        self.check("<1.x", yes=["0.9.0"], no=["1.0.0"])

    def test_caret_tilde(self):
        self.check("^1.2.3", yes=["1.2.3", "1.9.0"], no=["1.2.2", "2.0.0"])
        self.check("^0.2.3", yes=["0.2.9"], no=["0.3.0", "0.2.2"])
        self.check("^0.0.3", yes=["0.0.3"], no=["0.0.4", "0.0.2"])
        self.check("~1.2.3", yes=["1.2.9"], no=["1.3.0", "1.2.2"])
        self.check("^1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3-beta.10",
                                         "1.2.3", "1.5.0"],
                   no=["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0-0"])
        self.check("~1.2.3-b", yes=["1.2.3-b", "1.2.5"], no=["1.3.0-b"])

    def test_caret_tilde_need_full(self):
        for r in ["^1", "^1.2", "^1.x", "^*", "~1.2", "~", "^", "^v1.2.3"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.2.3", r)

    def test_hyphen(self):
        self.check("1.2.3 - 2.3.4", yes=["1.2.3", "2.3.4", "2.0.0"],
                   no=["1.2.2", "2.3.5"])
        self.check("1.2 - 2.3.4", yes=["1.2.0"], no=["1.1.9"])
        self.check("1.2.3 - 2.3", yes=["2.3.9"], no=["2.4.0"])
        self.check("1.2.3 - 2", yes=["2.9.9"], no=["3.0.0"])
        self.check("1.2.3 - 2 || 5", yes=["5.1.0", "2.0.0"], no=["4.0.0"])

    def test_hyphen_invalid(self):
        for r in ["1.2.3 -", "- 1.2.3", "1.2.3 - 2.0.0 3.0.0", "1 - 2 - 3",
                  "1.2.3-@ - 3", ">=1 - 3", "3 1 - 2"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.2.3", r)

    def test_and_or(self):
        self.check(">=1.2.3 <2.0.0", yes=["1.5.0"], no=["2.0.0", "1.0.0"])
        self.check("  >=1.2.3 \t <2.0.0  ", yes=["1.5.0"])
        self.check("<1.0.0 || >=2.0.0", yes=["0.5.0", "2.0.0"], no=["1.5.0"])

    def test_prereleases(self):
        self.check(">1.2.3", no=["1.2.4-beta", "1.2.3-beta"], yes=["1.2.4"])
        self.check(">1.2.3-beta.1", yes=["1.2.3-beta.2", "1.2.3"],
                   no=["1.2.4-beta", "1.2.3-beta.1"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"], yes=["3.4.5"])
        self.check("<2.0.0", no=["1.0.0-rc"])
        self.check("1.2.3-beta", yes=["1.2.3-beta"], no=["1.2.3-alpha"])
        self.check("1.2.3-beta || >2.0.0", no=["2.1.0-x"])
        # the opt-in is per comparator set
        self.check(">=1.0.0-a <2.0.0 || >=3.0.0", yes=["1.0.0-b"],
                   no=["3.0.0-a"])
        self.check("1.0.0 - 2.0.0-rc.1", yes=["2.0.0-rc.1"],
                   no=["2.0.0-rc.2", "1.5.0-x"])
        self.check("<2.0.0-0 >=1.0.0", no=["1.5.0-x"])

    def test_invalid_ranges(self):
        bad = ["1.2-beta", "1.2.x-beta", "1.x.3", "x.2", "*.1.1", "a",
               ">= 1.2", "> 1.2.3", "=", "<", ">>1.2.3", "1.2.3.4",
               "01.2.3", "1.2.3 || foo", "v1.2.3", "~>1.2.3", "!1.2.3",
               "1.2.3+build.x.", "1.2+b", "1|2", "1 ||| 2", "=<1.0.0"]
        for r in bad:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)

    def test_invalid_version_arg(self):
        with self.assertRaises(ValueError):
            satisfies("1.0", "*")
        with self.assertRaises(ValueError):
            satisfies("v1.0.0", "*")

    def test_version_object_arg(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))

    def test_range_errors_even_when_version_prerelease(self):
        with self.assertRaises(ValueError):
            satisfies("1.0.0-a", "1.x.3")


class MaxSatisfyingTests(unittest.TestCase):
    def test_basic(self):
        vs = ["1.0.0", "1.5.0", "2.0.0", "1.9.0-beta", "junk", "1.2"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.5.0")
        self.assertEqual(max_satisfying(vs, "*"), "2.0.0")
        self.assertIsNone(max_satisfying(vs, ">5"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_returns_original_string(self):
        self.assertEqual(max_satisfying(["1.0.0+meta", "0.1.0"], "1"),
                         "1.0.0+meta")

    def test_prerelease_opt_in(self):
        vs = ["1.0.0", "1.1.0-rc.1"]
        self.assertEqual(max_satisfying(vs, ">=1.0.0"), "1.0.0")
        self.assertEqual(max_satisfying(vs, ">=1.1.0-0"), "1.1.0-rc.1")

    def test_invalid_range(self):
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "bad")
        with self.assertRaises(ValueError):
            max_satisfying([], "bad")


if __name__ == "__main__":
    unittest.main()
