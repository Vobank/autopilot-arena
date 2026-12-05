import unittest

from semver import Version, max_satisfying, satisfies


class SatisfiesCases(unittest.TestCase):
    def check(self, version, range_, expected):
        with self.subTest(version=version, range=range_):
            self.assertEqual(satisfies(version, range_), expected)

    def test_any(self):
        for range_ in ["*", "x", "X", "", "   ", "* || 1.0.0", ">=*", "<=*", "=*", "1.2.3 || "]:
            self.check("9.9.9", range_, True)
        self.check("0.0.0", "*", True)

    def test_nothing(self):
        self.check("1.0.0", "<*", False)
        self.check("1.0.0", ">*", False)

    def test_partial_default(self):
        self.check("1.2.0", "1.2", True)
        self.check("1.2.9", "1.2", True)
        self.check("1.3.0", "1.2", False)
        self.check("1.2.3", "1.2.x", True)
        self.check("1.2.3", "1.2.*", True)
        self.check("1.9.9", "1", True)
        self.check("2.0.0", "1", False)
        self.check("1.0.0", "1.x", True)
        self.check("0.9.9", "1.x", False)

    def test_partial_with_operators(self):
        self.check("1.2.0", ">=1.2", True)
        self.check("1.1.9", ">=1.2", False)
        self.check("1.2.0", ">1.2", False)
        self.check("1.3.0", ">1.2", True)
        self.check("1.9.9", ">1", False)
        self.check("2.0.0", ">1", True)
        self.check("1.1.9", "<1.2", True)
        self.check("1.2.0", "<1.2", False)
        self.check("1.2.9", "<=1.2", True)
        self.check("1.3.0", "<=1.2", False)
        self.check("1.9.9", "<=1", True)
        self.check("2.0.0", "<=1", False)
        self.check("0.9.9", "<1", True)
        self.check("1.0.0", "<1", False)
        self.check("9.9.9", ">=*", True)

    def test_exact(self):
        self.check("1.2.3", "=1.2.3", True)
        self.check("1.2.4", "1.2.3", False)
        self.check("1.2.3+build", "1.2.3", True)
        self.check("1.2.3-beta", "=1.2.3-beta", True)

    def test_plain_comparators_and_sets(self):
        self.check("1.2.4", ">1.2.3 <2", True)
        self.check("2.0.0", ">1.2.3 <2", False)
        self.check("1.2.3", ">1.2.3", False)
        self.check("1.2.3", ">=1.2.3 <=1.2.3", True)
        self.check("1.2.3", ">1.0.0 || <1.0.0", True)
        self.check("0.9.0", ">1.0.0 || <1.0.0", True)
        self.check("1.0.0", ">1.0.0 || <1.0.0", False)

    def test_caret(self):
        self.check("1.2.3", "^1.2.3", True)
        self.check("1.9.9", "^1.2.3", True)
        self.check("2.0.0", "^1.2.3", False)
        self.check("1.2.2", "^1.2.3", False)
        self.check("0.2.9", "^0.2.3", True)
        self.check("0.3.0", "^0.2.3", False)
        self.check("0.0.3", "^0.0.3", True)
        self.check("0.0.4", "^0.0.3", False)
        self.check("1.2.3-beta.3", "^1.2.3-beta.2", True)
        self.check("1.2.3-beta.1", "^1.2.3-beta.2", False)

    def test_caret_and_tilde_need_full_version(self):
        for range_ in ["^1", "^1.2", "^1.x", "^*", "^", "~1", "~1.2", "~1.x"]:
            with self.subTest(range=range_):
                with self.assertRaises(ValueError):
                    satisfies("1.0.0", range_)

    def test_tilde(self):
        self.check("1.2.3", "~1.2.3", True)
        self.check("1.2.9", "~1.2.3", True)
        self.check("1.3.0", "~1.2.3", False)
        self.check("1.2.2", "~1.2.3", False)

    def test_hyphen(self):
        self.check("1.2.3", "1.2.3 - 2.3.4", True)
        self.check("2.3.4", "1.2 - 2.3.4", True)
        self.check("2.3.5", "1.2 - 2.3.4", False)
        self.check("1.1.9", "1.2 - 2.3.4", False)
        self.check("2.3.9", "1.2.3 - 2.3", True)
        self.check("2.4.0", "1.2.3 - 2.3", False)
        self.check("2.9.9", "1.2.3 - 2", True)
        self.check("3.0.0", "1.2.3 - 2", False)
        self.check("1.2.3", "1.2.3 - *", True)
        self.check("0.1.0", "* - 2", True)

    def test_hyphen_must_be_whole_set(self):
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "1.0.0 - 2.0.0 <3.0.0")
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "1.0.0 -")

    def test_or_and_whitespace(self):
        self.check("1.5.0", "  >=1.0.0    <2.0.0   ||   >=3  ", True)
        self.check("2.5.0", "1.x || 3.x", False)
        self.check("3.5.0", "1.x || 3.x", True)

    def test_prerelease_rule(self):
        self.check("1.2.4-beta", ">1.2.3", False)
        self.check("1.2.3-beta.2", ">1.2.3-beta.1", True)
        self.check("3.4.5-alpha.9", ">1.2.3-alpha.3", False)
        self.check("1.2.3-beta.2", "1.2.3-beta.1 - 1.2.3-beta.3", True)
        self.check("1.2.3-beta.2", "^1.2.3-beta.1", True)
        self.check("1.2.3-beta.2", "~1.2.3-beta.1", True)
        self.check("1.2.4-beta.2", "^1.2.3-beta.1", False)
        self.check("1.2.4-beta.2", "^1.2.3", False)
        self.check("1.2.3-beta", "<1.2.3-beta.2", True)
        self.check("1.2.3-beta", "1.2.3", False)
        self.check("1.2.4-beta", "1.2.3-beta - 1.2.5", False)
        self.check("1.2.3-beta", "1.2.x", False)

    def test_prerelease_rule_with_each_operator(self):
        # the user-written prerelease may carry any operator, not only >
        self.check("1.2.3-beta.2", "<=1.2.3-beta.2", True)
        self.check("1.2.3-beta.2", ">=1.2.3-beta.2", True)
        self.check("1.2.3-beta.2", "=1.2.3-beta.2", True)
        self.check("1.2.3-beta.3", "=1.2.3-beta.2", False)
        self.check("1.2.3-beta.1", ">=1.2.3-beta.2", False)
        self.check("1.2.3-beta.2", "<1.2.3-beta.1 >=1.2.3-beta.0", False)
        self.check("1.2.3-beta.2", "<1.2.4 >1.2.3-beta.1", True)
        # the allowance is per set: a prerelease written in one OR-set does not open another
        self.check("1.2.3-beta.2", "^1.2.3 || >=1.2.2 <1.2.4", False)
        self.check("1.2.3-beta.2", "^1.2.3 || >=1.2.3-beta.1 <1.2.3", True)

    def test_prerelease_rule_ignores_generated_bounds(self):
        # the generated "-0" bounds do not count as user-written prereleases
        self.check("1.3.0-beta", "1.2.x", False)
        self.check("2.0.0-beta", "^1.2.3", False)

    def test_prerelease_rule_per_set(self):
        # the prerelease allowance belongs to its own set of an OR-range
        self.check("1.2.3-beta.2", ">1.2.3-beta.1 || >=9.0.0", True)
        self.check("1.2.3-beta.2", ">=9.0.0 || >1.2.3-beta.1", True)
        self.check("1.2.3-beta.2", "<1.2.3-beta.1 || >=1.2.3", False)

    def test_wildcard_comparators_follow_prerelease_rule(self):
        # "*" is a comparator with no prerelease, so it does not admit prereleases
        for range_ in ["*", "x", "X", ">=*", "<=*", "=*", "*.*.*", "x.x"]:
            self.check("1.0.0-beta", range_, False)
            self.check("1.0.0", range_, True)
        # an empty range or set means any version, prereleases included
        self.check("1.0.0-beta", "", True)
        self.check("1.0.0-beta", "   ", True)
        self.check("1.0.0-beta", "1.0.0 || ", True)

    def test_wildcard_first_partial_versions(self):
        self.check("1.2.3", "x.x", True)
        self.check("1.2.3", "*.*.*", True)
        self.check("1.2.3", "X.X.X", True)
        self.check("1.2.3", ">=x.x", True)
        self.check("1.2.3", "<=*.*", True)
        self.check("1.2.3", "<x.x", False)
        self.check("1.2.3", ">x.x", False)
        self.check("1.2.3", "x.x - 2", True)

    def test_only_ascii_whitespace_separates(self):
        with self.assertRaises(ValueError):
            satisfies("1.2.3", "1.2.3 ")
        with self.assertRaises(ValueError):
            satisfies("1.2.3", "1.2.3　>=1")

    def test_accepts_version_objects(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))
        self.assertFalse(satisfies(Version.parse("2.0.0"), "^1.0.0"))

    def test_invalid_version_raises(self):
        for version in ["1.2", "v1.2.3", "1.2.3 ", "x", None]:
            with self.subTest(version=version):
                with self.assertRaises(ValueError):
                    satisfies(version, "*")

    def test_invalid_ranges_raise(self):
        bad = [
            "1.2-beta", ">=1.2-beta", "1.x.3", "*.1", "x.2", "1.2.3.4", ">= 1.2.3",
            "1.2.3 >", "01.2.3", ">1.2.3-01", "=v1.2.3", "1.2.3 || >>1", "1.a", "1..2",
            "<=1.2.3-", "1.2.3+", "1.2.3 - - 2",
        ]
        for range_ in bad:
            with self.subTest(range=range_):
                with self.assertRaises(ValueError):
                    satisfies("1.0.0", range_)

    def test_invalid_range_raises_even_without_candidates(self):
        with self.assertRaises(ValueError):
            max_satisfying([], "1.x.3")


class MaxSatisfyingTests(unittest.TestCase):
    def test_returns_highest_as_given(self):
        self.assertEqual(max_satisfying(["1.2.0", "1.2.9", "1.3.0", "2.0.0"], "1.2.x"), "1.2.9")
        self.assertEqual(max_satisfying(["1.0.0", "1.0.0+b"], "1.x"), "1.0.0")

    def test_skips_invalid_strings(self):
        self.assertEqual(max_satisfying(["junk", "1.0.1", "v9.9.9", "01.0.0"], "*"), "1.0.1")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["1.0.0", "2.0.0"], "3.x"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertIsNone(max_satisfying(["junk"], "*"))

    def test_prerelease_rule_applies(self):
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.2"], ">1.2.1"), "1.2.2")
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.2"], ">1.2.1-alpha"), "1.2.2")
        self.assertEqual(max_satisfying(["1.2.3-beta.2", "1.2.2"], ">1.2.3-beta.1"), "1.2.3-beta.2")

    def test_accepts_version_objects_and_returns_them_as_given(self):
        a, b = Version.parse("1.2.0"), Version.parse("1.2.1")
        self.assertIs(max_satisfying([a, b, "1.2.2-x"], "1.2.x"), b)
        self.assertIsNone(max_satisfying([a], ">2"))

    def test_precedence_not_string_order(self):
        self.assertEqual(max_satisfying(["1.10.0", "1.9.0"], "1.x"), "1.10.0")
        self.assertEqual(max_satisfying(["1.0.0-rc.1", "1.0.0-beta.11"], ">=1.0.0-beta"), "1.0.0-rc.1")
        self.assertIsNone(max_satisfying(["1.0.0-rc.1", "1.0.0-beta.11"], "*"))


if __name__ == "__main__":
    unittest.main()
