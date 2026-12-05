import unittest

from semver import Version, max_satisfying, satisfies


class SatisfiesCases(unittest.TestCase):
    def check(self, version, range_text, expected):
        with self.subTest(version=version, range=range_text):
            self.assertEqual(satisfies(version, range_text), expected)

    def test_any_forms(self):
        for r in ["*", "x", "X", "", "   ", "*  ", "1.0.0 || ", ">=*", "<=*", "=*", "*.*.*"]:
            self.check("1.2.3", r, True)
        self.check("1.2.3-beta", "*", False)  # no comparator carries a prerelease

    def test_nothing_forms(self):
        for r in ["<*", ">*", "<x", ">X"]:
            self.check("1.2.3", r, False)
            self.check("0.0.0", r, False)

    def test_partial_without_operator(self):
        self.check("1.2.0", "1.2", True)
        self.check("1.2.9", "1.2", True)
        self.check("1.3.0-0", "1.2", False)
        self.check("1.3.0", "1.2", False)
        self.check("1.9.9", "1", True)
        self.check("2.0.0-0", "1", False)
        self.check("1.2.3", "1.2.*", True)
        self.check("1.2.3", "1.x", True)
        self.check("1.2.3", "1.x.x", True)

    def test_partial_with_operators(self):
        self.check("1.2.0", ">=1.2", True)
        self.check("1.1.9", ">=1.2", False)
        self.check("1.2.9", ">1.2", False)
        self.check("1.3.0", ">1.2", True)
        self.check("1.9.9", ">1", False)
        self.check("2.0.0", ">1", True)
        self.check("1.1.9", "<1.2", True)
        self.check("1.2.0", "<1.2", False)
        self.check("1.1.9", "<1.2", True)
        self.check("1.1.9-0", "<1.2", False)  # prerelease: no user comparator on 1.1.9
        self.check("1.2.0-0", "<1.2", False)  # 1.2.0-0 is exactly the generated bound
        self.check("1.2.9", "<=1.2", True)
        self.check("1.3.0", "<=1.2", False)
        self.check("1.9.9", "<=1", True)
        self.check("2.0.0", "<=1", False)
        self.check("1.5.0", "=1.5", True)
        self.check("1.5.1", "=1.5", True)
        self.check("1.6.0", "=1.5", False)

    def test_full_comparators(self):
        self.check("1.2.4", ">1.2.3", True)
        self.check("1.2.3", ">1.2.3", False)
        self.check("1.2.3", ">=1.2.3", True)
        self.check("1.2.2", "<1.2.3", True)
        self.check("1.2.3", "<=1.2.3", True)
        self.check("1.2.3", "=1.2.3", True)
        self.check("1.2.3+build", "=1.2.3", True)
        self.check("1.2.3", "=1.2.3+build", True)

    def test_operator_and_version_must_be_adjacent(self):
        for r in [">= 1.2.3", ">", "<=", "1.2.3 >", "=", "> 1"]:
            with self.subTest(range=r):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", r)

    def test_and_or_logic(self):
        self.check("1.5.0", ">=1.0.0 <2.0.0", True)
        self.check("2.0.0", ">=1.0.0 <2.0.0", False)
        self.check("1.5.0", "<1.0.0 || >=1.4", True)
        self.check("1.2.0", "<1.0.0 || >=1.4", False)
        self.check("0.9.0", "<1.0.0 || >=1.4", True)
        self.check("1.5.0", "  >=1.0.0    <2.0.0  ||  3  ", True)
        self.check("3.4.5", "1.0.0||3.x", True)

    def test_caret(self):
        self.check("1.2.3", "^1.2.3", True)
        self.check("1.9.9", "^1.2.3", True)
        self.check("2.0.0-0", "^1.2.3", False)
        self.check("2.0.0", "^1.2.3", False)
        self.check("1.2.2", "^1.2.3", False)
        self.check("0.2.3", "^0.2.3", True)
        self.check("0.2.9", "^0.2.3", True)
        self.check("0.3.0-0", "^0.2.3", False)
        self.check("0.3.0", "^0.2.3", False)
        self.check("0.0.3", "^0.0.3", True)
        self.check("0.0.4-0", "^0.0.3", False)
        self.check("0.0.4", "^0.0.3", False)

    def test_caret_prerelease_lower_bound(self):
        self.check("1.2.3-beta.2", "^1.2.3-beta.2", True)
        self.check("1.2.3", "^1.2.3-beta.2", True)
        self.check("1.2.3-beta.1", "^1.2.3-beta.2", False)
        self.check("1.5.0-rc.1", "^1.2.3-beta.2", False)  # prerelease of a different core

    def test_tilde(self):
        self.check("1.2.3", "~1.2.3", True)
        self.check("1.2.9", "~1.2.3", True)
        self.check("1.3.0-0", "~1.2.3", False)
        self.check("1.3.0", "~1.2.3", False)
        self.check("1.2.2", "~1.2.3", False)
        self.check("1.2.4-beta", "~1.2.3-beta", False)

    def test_hyphen(self):
        self.check("1.2.3", "1.2.3 - 2.3.4", True)
        self.check("2.3.4", "1.2.3 - 2.3.4", True)
        self.check("2.3.5", "1.2.3 - 2.3.4", False)
        self.check("1.2.0", "1.2 - 2.3.4", True)
        self.check("1.1.9", "1.2 - 2.3.4", False)
        self.check("2.3.9", "1.2.3 - 2.3", True)
        self.check("2.4.0-0", "1.2.3 - 2.3", False)
        self.check("1.2.3", "1.2.3 - 2", True)
        self.check("2.99.0", "1.2.3 - 2", True)
        self.check("3.0.0-0", "1.2.3 - 2", False)
        self.check("1.0.0", "* - 2.0.0", True)
        self.check("3.0.0", "1.2.3 - *", True)
        self.check("1.2.3", "1.2.3 - 2.3.4 || 9", True)

    def test_hyphen_must_stand_alone(self):
        for r in [">=1.2.3 - 2.0.0", "1.2.3 - 2.0.0 3.0.0", "1.2.3 -", "- 1.2.3 2.0.0",
                  "1.2.3 - >=2.0.0", "1.2.3 - 2 - 3"]:
            with self.subTest(range=r):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", r)

    def test_invalid_versions_in_range(self):
        for r in ["1.2-beta", "1.x.3", "v1.2.3", "01.2.3", "1.2.3 1.x.3", "^1.2", "~1",
                  "^1.x", "~1.2.x", "^*", "~*", "^>1.2.3", "1..2", "1.2.3.4", "a", "1.2.3-"]:
            with self.subTest(range=r):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", r)

    def test_invalid_version_argument(self):
        for v in ["1.2", "v1.2.3", "", None]:
            with self.subTest(version=v):
                with self.assertRaises(ValueError):
                    satisfies(v, "*")

    def test_non_string_range(self):
        with self.assertRaises(ValueError):
            satisfies("1.2.3", None)

    def test_prerelease_rule_examples(self):
        self.check("1.2.4-beta", ">1.2.3", False)
        self.check("1.2.3-beta.2", ">1.2.3-beta.1", True)
        self.check("3.4.5-alpha.9", ">1.2.3-alpha.3", False)

    def test_prerelease_needs_comparator_of_same_core(self):
        self.check("1.2.3-beta", "1.2.3", False)
        self.check("1.2.3-beta", "=1.2.3-beta", True)
        self.check("1.2.3-beta", "1.2.3-alpha || =1.2.3-beta", True)
        self.check("1.2.3-beta", ">=1.2.3-alpha <1.2.4-0", True)  # allowed by >=1.2.3-alpha
        self.check("1.2.3-beta", "1.2.x", False)
        self.check("1.2.3-beta", "1.2.3-beta - 2.0.0", True)
        self.check("1.2.3-beta", "1.0.0 - 1.2.3-beta", True)
        self.check("1.2.3-beta", "1.0.0 - 2.0.0", False)

    def test_generated_bounds_do_not_allow_prereleases(self):
        self.check("1.2.4-beta", "1.2.x", False)
        self.check("1.3.0-beta", "^1.2.3", False)
        self.check("2.0.0-beta", "^1.2.3", False)
        self.check("1.2.3-beta", "^1.2.3-alpha", True)  # user wrote a prerelease on the lower bound

    def test_empty_set_in_or_matches_anything(self):
        self.check("9.9.9", "1.0.0 || ", True)


class MaxSatisfyingTests(unittest.TestCase):
    VERSIONS = ["1.0.0", "1.2.0", "1.2.5", "1.3.0-beta", "1.3.0", "2.0.0", "junk", "1.2.0+b1", "v9.9.9"]

    def test_highest_match_returned_as_given(self):
        self.assertEqual(max_satisfying(self.VERSIONS, "~1.2.0"), "1.2.5")
        self.assertEqual(max_satisfying(self.VERSIONS, "^1.2.0"), "1.3.0")
        self.assertEqual(max_satisfying(self.VERSIONS, "*"), "2.0.0")
        self.assertEqual(max_satisfying(self.VERSIONS, "1.3"), "1.3.0")

    def test_prerelease_only_when_range_asks_for_it(self):
        self.assertEqual(max_satisfying(["1.3.0-beta.1", "1.2.0"], ">=1.3.0-alpha"), "1.3.0-beta.1")
        self.assertEqual(max_satisfying(["1.3.0-beta.1", "1.2.0"], ">=1.2.0"), "1.2.0")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["1.0.0", "junk"], ">=2"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_invalid_strings_are_skipped(self):
        self.assertEqual(max_satisfying(["x", "1.0.0", "1.0"], "*"), "1.0.0")

    def test_equal_precedence_keeps_first(self):
        self.assertEqual(max_satisfying(["1.0.0+a", "1.0.0+b"], "*"), "1.0.0+a")

    def test_invalid_range_raises(self):
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "1.x.3")


if __name__ == "__main__":
    unittest.main()
