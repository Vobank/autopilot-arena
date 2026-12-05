import unittest

from semver import Version, max_satisfying, satisfies


def sat(version, range_):
    return satisfies(version, range_)


class PartialTests(unittest.TestCase):
    def test_bare_number_and_partial_default(self):
        self.assertTrue(sat("1.2.0", "1.2"))
        self.assertTrue(sat("1.2.9", "1.2"))
        self.assertFalse(sat("1.3.0", "1.2"))
        self.assertFalse(sat("1.3.0-0", "1.2"))
        self.assertTrue(sat("1.9.9", "1"))
        self.assertFalse(sat("2.0.0-0", "1"))
        self.assertFalse(sat("0.9.9", "1"))

    def test_equals_operator_same_as_default(self):
        self.assertTrue(sat("1.2.5", "=1.2"))
        self.assertFalse(sat("1.3.0", "=1.2"))

    def test_wildcards(self):
        for range_ in ["*", "x", "X", "=*"]:
            with self.subTest(range=range_):
                self.assertTrue(sat("0.0.1", range_))
        self.assertTrue(sat("1.9.9", "1.x"))
        self.assertTrue(sat("1.0.1", "1.X.x"))
        self.assertFalse(sat("2.0.0", "1.x"))
        self.assertTrue(sat("1.2.9", "1.2.*"))
        self.assertTrue(sat("1.2.3", "=1.2.x"))
        self.assertFalse(sat("1.3.0", "1.2.*"))

    def test_operator_partials(self):
        self.assertTrue(sat("1.2.0", ">=1.2"))
        self.assertFalse(sat("1.1.9", ">=1.2"))
        self.assertFalse(sat("1.2.9", ">1.2"))
        self.assertTrue(sat("1.3.0", ">1.2"))
        self.assertFalse(sat("1.9.9", ">1"))
        self.assertTrue(sat("2.0.0", ">1"))
        self.assertTrue(sat("1.1.9", "<1.2"))
        self.assertFalse(sat("1.2.0", "<1.2"))
        self.assertFalse(sat("1.2.0-0", "<1.2"))
        self.assertTrue(sat("1.2.9", "<=1.2"))
        self.assertFalse(sat("1.3.0", "<=1.2"))
        self.assertTrue(sat("1.9.9", "<=1"))
        self.assertFalse(sat("2.0.0", "<=1"))
        self.assertTrue(sat("2.0.0-0", "<2.0.0-1"))

    def test_star_with_operators(self):
        self.assertFalse(sat("1.2.3", "<*"))
        self.assertFalse(sat("1.2.3", ">*"))
        self.assertTrue(sat("1.2.3", ">=*"))
        self.assertTrue(sat("1.2.3", "<=*"))
        self.assertTrue(sat("1.2.3", "<=x"))
        self.assertFalse(sat("1.2.3", "<x"))

    def test_number_after_wildcard_is_invalid(self):
        for range_ in ["1.x.3", "x.2", "*.1", "1.*.3"]:
            with self.subTest(range=range_):
                with self.assertRaises(ValueError):
                    sat("1.0.0", range_)

    def test_prerelease_on_partial_is_invalid(self):
        for range_ in ["1.2-beta", ">1.2-beta", "1.x-beta", "1.2.3.4"]:
            with self.subTest(range=range_):
                with self.assertRaises(ValueError):
                    sat("1.0.0", range_)


class ComparatorTests(unittest.TestCase):
    def test_full_comparators(self):
        self.assertTrue(sat("1.2.4", ">1.2.3"))
        self.assertFalse(sat("1.2.3", ">1.2.3"))
        self.assertTrue(sat("1.2.3", ">=1.2.3"))
        self.assertTrue(sat("1.2.2", "<1.2.3"))
        self.assertTrue(sat("1.2.3", "<=1.2.3"))
        self.assertTrue(sat("1.2.3", "=1.2.3"))
        self.assertFalse(sat("1.2.4", "=1.2.3"))

    def test_build_ignored_in_comparison(self):
        self.assertTrue(sat("1.2.3+x", "=1.2.3+y"))
        self.assertTrue(sat("1.2.3+x", "<=1.2.3"))

    def test_space_between_operator_and_version_is_invalid(self):
        with self.assertRaises(ValueError):
            sat("1.0.0", ">= 1.0.0")

    def test_bad_operators(self):
        for range_ in ["==1.0.0", "!=1.0.0", "=>1.0.0", "<>1.0.0", ">", "^", "~"]:
            with self.subTest(range=range_):
                with self.assertRaises(ValueError):
                    sat("1.0.0", range_)


class CaretTildeTests(unittest.TestCase):
    def test_caret(self):
        self.assertTrue(sat("1.2.3", "^1.2.3"))
        self.assertTrue(sat("1.9.9", "^1.2.3"))
        self.assertFalse(sat("2.0.0-0", "^1.2.3"))
        self.assertFalse(sat("2.0.0", "^1.2.3"))
        self.assertFalse(sat("1.2.2", "^1.2.3"))

        self.assertTrue(sat("0.2.9", "^0.2.3"))
        self.assertFalse(sat("0.3.0", "^0.2.3"))
        self.assertTrue(sat("0.0.3", "^0.0.3"))
        self.assertFalse(sat("0.0.4", "^0.0.3"))
        self.assertFalse(sat("0.0.4-0", "^0.0.3"))

    def test_caret_prerelease(self):
        self.assertTrue(sat("1.2.3-beta.2", "^1.2.3-beta.2"))
        self.assertTrue(sat("1.2.3", "^1.2.3-beta.2"))
        self.assertFalse(sat("1.2.3-beta.1", "^1.2.3-beta.2"))
        self.assertFalse(sat("2.0.0-0", "^1.2.3-beta.2"))

    def test_caret_requires_full_version(self):
        for range_ in ["^1", "^1.2", "^1.x", "^*", "^>=1.2.3", "^"]:
            with self.subTest(range=range_):
                with self.assertRaises(ValueError):
                    sat("1.0.0", range_)

    def test_tilde(self):
        self.assertTrue(sat("1.2.3", "~1.2.3"))
        self.assertTrue(sat("1.2.9", "~1.2.3"))
        self.assertFalse(sat("1.3.0", "~1.2.3"))
        self.assertFalse(sat("1.2.2", "~1.2.3"))
        self.assertFalse(sat("1.3.0-0", "~1.2.3"))

    def test_tilde_requires_full_version(self):
        for range_ in ["~1", "~1.2", "~1.2.x", "~"]:
            with self.subTest(range=range_):
                with self.assertRaises(ValueError):
                    sat("1.0.0", range_)


class HyphenTests(unittest.TestCase):
    def test_full_bounds(self):
        self.assertTrue(sat("1.2.3", "1.2.3 - 2.3.4"))
        self.assertTrue(sat("2.3.4", "1.2.3 - 2.3.4"))
        self.assertFalse(sat("2.3.5", "1.2.3 - 2.3.4"))
        self.assertFalse(sat("1.2.2", "1.2.3 - 2.3.4"))

    def test_partial_low_fills_zeros(self):
        self.assertTrue(sat("1.2.0", "1.2 - 2.3.4"))
        self.assertFalse(sat("1.1.9", "1.2 - 2.3.4"))

    def test_partial_high_is_exclusive_of_next(self):
        self.assertTrue(sat("2.3.9", "1.2.3 - 2.3"))
        self.assertFalse(sat("2.4.0-0", "1.2.3 - 2.3"))
        self.assertFalse(sat("2.4.0", "1.2.3 - 2.3"))
        self.assertTrue(sat("2.9.9", "1.2.3 - 2"))
        self.assertFalse(sat("3.0.0-0", "1.2.3 - 2"))

    def test_wildcard_bounds(self):
        self.assertTrue(sat("0.0.1", "* - 2.0.0"))
        self.assertFalse(sat("2.0.1", "* - 2.0.0"))
        self.assertTrue(sat("5.0.0", "1.x - *"))
        self.assertFalse(sat("0.9.0", "1.x - *"))

    def test_hyphen_needs_spaces_and_own_set(self):
        for range_ in ["1.2.3 -2.3.4", "1.2.3- 2.3.4", "1.2.3 - 2.3.4 1.0.0",
                       ">=1.0.0 - 2.0.0", "- 2.0.0", "1.0.0 -"]:
            with self.subTest(range=range_):
                with self.assertRaises(ValueError):
                    sat("1.0.0", range_)


class SetAndRangeTests(unittest.TestCase):
    def test_and_within_set(self):
        self.assertTrue(sat("1.5.0", ">=1.0.0 <2.0.0"))
        self.assertFalse(sat("2.0.0", ">=1.0.0 <2.0.0"))

    def test_or_between_sets(self):
        self.assertTrue(sat("1.5.0", "<1.0.0 || >=1.5.0"))
        self.assertTrue(sat("0.5.0", "<1.0.0 || >=1.5.0"))
        self.assertFalse(sat("1.2.0", "<1.0.0 || >=1.5.0"))

    def test_empty_range_and_sets_match_any(self):
        self.assertTrue(sat("3.1.4", ""))
        self.assertTrue(sat("3.1.4", "   "))
        self.assertTrue(sat("3.1.4", "|| 1.0.0"))
        self.assertTrue(sat("3.1.4", "1.0.0 ||"))
        self.assertFalse(sat("3.1.4-beta", ""))

    def test_whitespace_and_tabs(self):
        self.assertTrue(sat("1.5.0", "  >=1.0.0\t<2.0.0  "))
        self.assertTrue(sat("1.5.0", ">=1.0.0 || <0.1.0"))

    def test_empty_set_in_or_matches_any(self):
        self.assertTrue(sat("1.0.0", "0.0.1 ||   "))

    def test_invalid_range_and_version(self):
        with self.assertRaises(ValueError):
            sat("1.0.0", "1.0.0 ||| 2.0.0")
        with self.assertRaises(ValueError):
            sat("1.0.0.0", "1.0.0")
        with self.assertRaises(ValueError):
            sat("v1.0.0", "1.0.0")
        with self.assertRaises(ValueError):
            sat("1.0.0", None)

    def test_accepts_version_objects(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))

    def test_leading_zero_in_range_is_invalid(self):
        with self.assertRaises(ValueError):
            sat("1.0.0", "01.0.0")


class PrereleaseRuleTests(unittest.TestCase):
    def test_prerelease_needs_user_prerelease_on_same_core(self):
        self.assertFalse(sat("1.2.4-beta", ">1.2.3"))
        self.assertTrue(sat("1.2.3-beta.2", ">1.2.3-beta.1"))
        self.assertFalse(sat("3.4.5-alpha.9", ">1.2.3-alpha.3"))

    def test_generated_zero_bounds_do_not_admit_prereleases(self):
        self.assertFalse(sat("1.3.0-0", "1.2"))
        self.assertFalse(sat("1.3.0-0", "1.2.x"))
        self.assertFalse(sat("2.0.0-beta", "^1.2.3"))
        self.assertFalse(sat("1.2.4-beta", "1.2.3 - 1.2.5"))

    def test_user_prerelease_admits_matching_prerelease(self):
        self.assertTrue(sat("1.3.0-0", "<=1.3.0-0"))
        self.assertTrue(sat("1.2.3-beta.5", "~1.2.3-beta.1"))
        self.assertTrue(sat("1.2.3-beta.5", "1.2.3-beta.1 - 1.2"))
        self.assertTrue(sat("1.2.3-beta.5", "1.2.3-beta.1 - 1.2.3-beta.9"))

    def test_prerelease_with_any_set_is_rejected(self):
        self.assertFalse(sat("1.0.0-alpha", "*"))
        self.assertFalse(sat("1.0.0-alpha", ""))

    def test_or_sets_judged_separately(self):
        # The prerelease in one set must not admit a prerelease through another set.
        self.assertFalse(sat("1.2.3-beta", ">=1.0.0 || =1.2.3-alpha"))
        self.assertTrue(sat("1.2.3-alpha", ">=1.0.0 || =1.2.3-alpha"))


class MaxSatisfyingTests(unittest.TestCase):
    VERSIONS = ["1.0.0", "1.2.0", "1.2.3", "1.2.4-beta", "1.3.0", "2.0.0", "0.9.9"]

    def test_highest_match(self):
        self.assertEqual(max_satisfying(self.VERSIONS, "^1.2.0"), "1.3.0")
        self.assertEqual(max_satisfying(self.VERSIONS, "~1.2.0"), "1.2.3")

    def test_returned_exactly_as_given(self):
        self.assertEqual(max_satisfying(["1.0.0+build.5", "0.1.0"], "*"), "1.0.0+build.5")

    def test_skips_invalid_strings(self):
        self.assertEqual(max_satisfying(["junk", "1.0.0", "v9.9.9", "1.5"], "*"), "1.0.0")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(self.VERSIONS, ">=3.0.0"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertIsNone(max_satisfying(["bogus"], "*"))

    def test_prerelease_rule_applies(self):
        self.assertEqual(max_satisfying(["1.2.4-beta"], ">1.2.3"), None)
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.3"], ">1.2.3-a"), "1.2.3")
        self.assertEqual(max_satisfying(["1.2.3-beta.2", "1.2.3-beta.1"], ">1.2.3-beta.1"),
                         "1.2.3-beta.2")

    def test_invalid_range_raises(self):
        with self.assertRaises(ValueError):
            max_satisfying(self.VERSIONS, "1.x.3")
        with self.assertRaises(ValueError):
            max_satisfying([], "1.x.3")

    def test_first_of_equal_precedence_wins(self):
        self.assertEqual(max_satisfying(["1.0.0+a", "1.0.0+b", "0.5.0"], "*"), "1.0.0+a")


if __name__ == "__main__":
    unittest.main()
