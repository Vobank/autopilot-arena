import unittest

from semver import Version, max_satisfying, satisfies


class SatisfiesTests(unittest.TestCase):
    def check(self, range, yes=(), no=()):
        for v in yes:
            with self.subTest(version=v, range=range):
                self.assertTrue(satisfies(v, range))
        for v in no:
            with self.subTest(version=v, range=range):
                self.assertFalse(satisfies(v, range))

    def invalid_range(self, *ranges):
        for r in ranges:
            with self.subTest(range=r), self.assertRaises(ValueError):
                satisfies("1.2.3", r)

    def test_empty_and_wildcards_match_any(self):
        for r in ["", "   ", "*", "x", "X", "<=*", ">=*", "=*"]:
            self.check(r, yes=["0.0.0", "1.2.3", "10.0.0"])

    def test_nothing_matches(self):
        for r in ["<*", ">*"]:
            self.check(r, no=["0.0.0", "1.2.3"])

    def test_plain_comparators(self):
        self.check(">1.2.3", yes=["1.2.4", "2.0.0"], no=["1.2.3", "1.2.2"])
        self.check(">=1.2.3", yes=["1.2.3"], no=["1.2.2"])
        self.check("<1.2.3", yes=["1.2.2"], no=["1.2.3"])
        self.check("<=1.2.3", yes=["1.2.3"], no=["1.2.4"])
        self.check("=1.2.3", yes=["1.2.3", "1.2.3+build"], no=["1.2.4"])
        self.check("1.2.3", yes=["1.2.3"], no=["1.2.4"])

    def test_and_sets(self):
        self.check(">=1.2.0 <1.3.0", yes=["1.2.0", "1.2.9"], no=["1.3.0", "1.1.9"])
        self.check(">=1.2.0   <1.3.0", yes=["1.2.5"], no=["1.3.0"])

    def test_or(self):
        self.check("1.2.3 || >=2.0.0", yes=["1.2.3", "2.0.0", "3.1.0"], no=["1.2.4", "1.9.0"])
        self.check("1.x || 3.0.0", yes=["1.9.9", "3.0.0"], no=["2.0.0"])
        # An empty set in the OR list means any version.
        self.check("1.x ||", yes=["2.0.0"])

    def test_partial_no_operator(self):
        self.check("1.2", yes=["1.2.0", "1.2.9"], no=["1.1.9", "1.3.0", "1.3.0-0"])
        self.check("1", yes=["1.0.0", "1.9.9"], no=["0.9.9", "2.0.0-0"])

    def test_partial_with_operators(self):
        self.check(">=1.2", yes=["1.2.0", "5.0.0"], no=["1.1.9"])
        self.check(">1.2", yes=["1.3.0"], no=["1.2.9", "1.2.99"])
        self.check(">1", yes=["2.0.0"], no=["1.9.9"])
        self.check("<1.2", yes=["1.1.9"], no=["1.2.0"])
        self.check("<=1.2", yes=["1.2.9"], no=["1.3.0-0", "1.3.0"])
        self.check("<=1", yes=["1.9.9"], no=["2.0.0-0", "2.0.0"])

    def test_wildcards(self):
        self.check("1.x", yes=["1.0.0", "1.9.9"], no=["0.9.9", "2.0.0"])
        self.check("1.2.*", yes=["1.2.0", "1.2.7"], no=["1.3.0", "1.1.9"])
        self.check("1.X.X", yes=["1.5.0"], no=["2.0.0"])
        self.check("1.2.x", yes=["1.2.0"], no=["1.3.0"])

    def test_caret(self):
        self.check("^1.2.3", yes=["1.2.3", "1.9.0"], no=["1.2.2", "2.0.0", "2.0.0-0"])
        self.check("^0.2.3", yes=["0.2.3", "0.2.9"], no=["0.3.0", "0.2.2"])
        self.check("^0.0.3", yes=["0.0.3"], no=["0.0.4", "0.0.2"])
        self.check("^1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3", "1.9.0"], no=["1.2.3-beta.1", "2.0.0"])

    def test_tilde(self):
        self.check("~1.2.3", yes=["1.2.3", "1.2.9"], no=["1.3.0", "1.2.2"])
        self.check("~1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3"], no=["1.3.0-0"])

    def test_hyphen(self):
        self.check("1.2.3 - 2.3.4", yes=["1.2.3", "2.3.4"], no=["2.3.5", "1.2.2"])
        self.check("1.2 - 2.3.4", yes=["1.2.0", "2.3.4"], no=["1.1.9", "2.3.5"])
        self.check("1.2.3 - 2.3", yes=["2.3.9"], no=["2.4.0", "2.4.0-0"])
        self.check("1.2.3 - 2", yes=["2.9.9"], no=["3.0.0-0", "3.0.0"])
        self.check("* - 2", yes=["0.0.1", "2.9.9"], no=["3.0.0"])

    def test_invalid_ranges(self):
        self.invalid_range(
            ">=>1.2.3",
            "<",
            "=",
            "^",
            "~",
            "1.2-beta",
            "1.x.3",
            "1.2.3.4",
            "v1.2.3",
            "01.2.3",
            "^1.x",
            "~1.2",
            "^*",
            "~1",
            "1.2.3 -",
            "- 1.2.3",
            ">=1.2.3 - 2.0.0",
            "1.2.3 - 2.0.0 - 3.0.0",
            "1.2.3 -2.0.0",
            "x.1",
            "1.2.3 ~ 2",
            "^ 1.2.3",
            "1.2.3-",
            "> 1.2.3",
            "1.2.3-beta.01",
        )

    def test_invalid_version_raises(self):
        with self.assertRaises(ValueError):
            satisfies("1.2", "*")
        with self.assertRaises(ValueError):
            satisfies("not-a-version", "*")

    def test_prerelease_rule(self):
        self.check(">1.2.3", yes=["1.2.4", "2.0.0"], no=["1.2.4-beta"])
        self.check(">1.2.3-beta.1", yes=["1.2.3-beta.2", "1.2.3"], no=["1.2.3-alpha"])
        self.check(">1.2.3-beta.1", yes=["1.2.3-beta.2"])
        self.check(">1.2.3-beta.1", no=["3.4.5-alpha.9"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"])
        self.check("^1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3-beta.3"], no=["1.2.3-beta.1", "1.2.4-beta.1"])

    def test_prerelease_needs_a_prerelease_comparator(self):
        # Wildcards, empty sets and partials name no prerelease on the core.
        self.check("*", no=["1.2.3-beta"])
        self.check("", no=["1.2.3-beta"])
        self.check("1.x", no=["1.2.3-beta"])
        self.check("1.2.x", no=["1.2.3-beta"])
        self.check(">=1.2.3-beta.1 <1.3.0", yes=["1.2.3-beta.2"])
        # A "-0" written by the user is a real prerelease comparator.
        self.check("<=1.2.3 >=1.2.3-0", yes=["1.2.3-0"])

    def test_accepts_version_objects(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))
        self.assertFalse(satisfies(Version.parse("2.0.0"), "^1.0.0"))


class MaxSatisfyingTests(unittest.TestCase):
    def test_returns_highest_as_given(self):
        self.assertEqual(
            max_satisfying(["1.2.0", "1.2.10", "1.3.0", "1.2.9+b"], "~1.2.0"),
            "1.2.10",
        )

    def test_skips_invalid_strings(self):
        self.assertEqual(max_satisfying(["junk", "1.0.0", "v9.0.0", "2.0.0-"], "*"), "1.0.0")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["1.0.0", "bad"], ">2"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_prereleases_follow_rule(self):
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.2"], ">1.2.0"), "1.2.2")
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.2"], ">1.2.4-alpha"), "1.2.4-beta")

    def test_invalid_range_raises(self):
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "1.2-beta")

    def test_build_ties_return_first(self):
        self.assertEqual(max_satisfying(["1.0.0+a", "1.0.0+b"], "*"), "1.0.0+a")


if __name__ == "__main__":
    unittest.main()
