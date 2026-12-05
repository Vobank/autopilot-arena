import unittest

from semver import Version, max_satisfying, satisfies


def sat(version, range_):
    return satisfies(version, range_)


class PlainComparatorTests(unittest.TestCase):
    def test_comparators(self):
        self.assertTrue(sat("1.2.3", ">=1.2.3"))
        self.assertFalse(sat("1.2.2", ">=1.2.3"))
        self.assertTrue(sat("1.2.4", ">1.2.3"))
        self.assertFalse(sat("1.2.3", ">1.2.3"))
        self.assertTrue(sat("1.2.3", "<=1.2.3"))
        self.assertFalse(sat("1.2.3", "<1.2.3"))
        self.assertTrue(sat("1.2.3", "=1.2.3"))
        self.assertTrue(sat("1.2.3", "1.2.3"))
        self.assertFalse(sat("1.2.4", "=1.2.3"))

    def test_build_ignored_in_equality(self):
        self.assertTrue(sat("1.2.3+meta", "=1.2.3"))
        self.assertTrue(sat(Version.parse("1.2.3"), "1.2.3+x"))

    def test_version_object_accepted(self):
        self.assertFalse(sat(Version.parse("2.0.0"), "^1.0.0"))

    def test_invalid_version_string_raises(self):
        with self.assertRaises(ValueError):
            sat("v1.2.3", ">=1.0.0")
        with self.assertRaises(ValueError):
            sat(" 1.2.3", ">=1.0.0")

    def test_invalid_range_raises(self):
        for text in ["1.2-beta", "1.x.3", ">=", "~>1.2.3", "^=1.2.3", "1.2.3 - 2.0.0 3.0.0",
                     "-1.0.0", ">= 1.0.0", "1.0.0 -", "a", "01.0.0", "^1", "~1"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    sat("1.0.0", text)

    def test_range_must_be_string(self):
        with self.assertRaises(ValueError):
            satisfies("1.0.0", None)


class PartialVersionTests(unittest.TestCase):
    def test_bare_version_means_its_series(self):
        self.assertTrue(sat("1.2.0", "1.2"))
        self.assertTrue(sat("1.2.9", "1.2"))
        self.assertFalse(sat("1.3.0", "1.2"))
        self.assertTrue(sat("1.0.0", "1"))
        self.assertTrue(sat("1.99.99", "1"))
        self.assertFalse(sat("2.0.0", "1"))

    def test_wildcards(self):
        self.assertTrue(sat("1.5.0", "1.x"))
        self.assertTrue(sat("1.2.9", "1.2.*"))
        self.assertFalse(sat("1.3.0", "1.2.X"))
        self.assertTrue(sat("1.2.5", "1.2.x"))
        self.assertTrue(sat("1.2.5", "1.X.X"))

    def test_any(self):
        for text in ["*", "x", "X", "", "   ", ">=*", "<=*", "=*", "x.x.x", "*.*"]:
            with self.subTest(text=text):
                self.assertTrue(sat("0.0.1", text))
                self.assertTrue(sat("99.0.0", text))

    def test_matches_nothing(self):
        self.assertFalse(sat("1.0.0", "<*"))
        self.assertFalse(sat("1.0.0", ">*"))
        self.assertFalse(sat("1.0.0", "<x"))

    def test_relational_partials(self):
        self.assertTrue(sat("1.2.0", ">=1.2"))
        self.assertFalse(sat("1.1.9", ">=1.2"))
        self.assertFalse(sat("1.2.9", ">1.2"))
        self.assertTrue(sat("1.3.0", ">1.2"))
        self.assertTrue(sat("2.0.0", ">1"))
        self.assertFalse(sat("1.9.9", ">1"))
        self.assertTrue(sat("1.1.9", "<1.2"))
        self.assertFalse(sat("1.2.0", "<1.2"))
        self.assertTrue(sat("1.2.9", "<=1.2"))
        self.assertFalse(sat("1.3.0", "<=1.2"))
        self.assertTrue(sat("1.9.9", "<=1"))
        self.assertFalse(sat("2.0.0", "<=1"))
        self.assertFalse(sat("2.0.0", "<1"))

    def test_less_than_partial_excludes_its_own_prereleases(self):
        # "<1.2" means "<1.2.0-0": 1.2.0-0 itself is not below the bound.
        self.assertFalse(sat("1.2.0-0", "<1.2"))
        self.assertTrue(sat("1.1.0", "<1.2"))


class CaretTildeTests(unittest.TestCase):
    def test_caret_major(self):
        self.assertTrue(sat("1.2.3", "^1.2.3"))
        self.assertTrue(sat("1.9.0", "^1.2.3"))
        self.assertFalse(sat("2.0.0", "^1.2.3"))
        self.assertFalse(sat("1.2.2", "^1.2.3"))

    def test_caret_minor_zero(self):
        self.assertTrue(sat("0.2.9", "^0.2.3"))
        self.assertFalse(sat("0.3.0", "^0.2.3"))

    def test_caret_patch_zero(self):
        self.assertTrue(sat("0.0.3", "^0.0.3"))
        self.assertFalse(sat("0.0.4", "^0.0.3"))

    def test_caret_requires_full_version(self):
        for text in ["^1", "^1.2", "^1.x", "^*", "^"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    sat("1.0.0", text)

    def test_tilde(self):
        self.assertTrue(sat("1.2.3", "~1.2.3"))
        self.assertTrue(sat("1.2.9", "~1.2.3"))
        self.assertFalse(sat("1.3.0", "~1.2.3"))
        self.assertFalse(sat("1.2.2", "~1.2.3"))

    def test_tilde_requires_full_version(self):
        for text in ["~1", "~1.2", "~1.2.x"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    sat("1.0.0", text)

    def test_prerelease_kept_on_lower_bound(self):
        self.assertTrue(sat("1.2.3-beta.2", "^1.2.3-beta.2"))
        self.assertTrue(sat("1.2.3", "^1.2.3-beta.2"))
        self.assertFalse(sat("1.2.3-beta.1", "^1.2.3-beta.2"))
        self.assertFalse(sat("2.0.0", "^1.2.3-beta.2"))


class HyphenTests(unittest.TestCase):
    def test_full_bounds(self):
        self.assertTrue(sat("1.2.3", "1.2.3 - 2.3.4"))
        self.assertTrue(sat("2.3.4", "1.2.3 - 2.3.4"))
        self.assertFalse(sat("2.3.5", "1.2.3 - 2.3.4"))
        self.assertFalse(sat("1.2.2", "1.2.3 - 2.3.4"))

    def test_partial_lower_fills_zeros(self):
        self.assertTrue(sat("1.2.0", "1.2 - 2.3.4"))
        self.assertFalse(sat("1.1.9", "1.2 - 2.3.4"))

    def test_partial_upper_is_exclusive_of_next(self):
        self.assertTrue(sat("2.3.9", "1.2.3 - 2.3"))
        self.assertFalse(sat("2.4.0", "1.2.3 - 2.3"))
        self.assertTrue(sat("2.99.0", "1.2.3 - 2"))
        self.assertFalse(sat("3.0.0", "1.2.3 - 2"))

    def test_no_spaces_is_a_prerelease_not_a_hyphen_range(self):
        # "1.0.0-2.0.0" is one full version (prerelease "2.0.0"), not "A - B".
        self.assertFalse(sat("1.0.0", "1.0.0-2.0.0"))
        self.assertTrue(sat("1.0.0-2.0.0", "1.0.0-2.0.0"))

    def test_hyphen_must_stand_alone(self):
        with self.assertRaises(ValueError):
            sat("1.0.0", "1.0.0 - 2.0.0 >=0.5.0")
        with self.assertRaises(ValueError):
            sat("1.0.0", "1.0.0 - 2.0.0 - 3.0.0")

    def test_hyphen_with_wildcard_upper(self):
        self.assertTrue(sat("1.5.0", "1.0 - 1.x"))
        self.assertFalse(sat("2.0.0", "1.0 - 1.x"))


class OrAndTests(unittest.TestCase):
    def test_or(self):
        self.assertTrue(sat("1.5.0", "1.x || 3.x"))
        self.assertTrue(sat("3.1.0", "1.x || 3.x"))
        self.assertFalse(sat("2.1.0", "1.x || 3.x"))

    def test_and(self):
        self.assertTrue(sat("1.5.0", ">=1.2.0 <2.0.0"))
        self.assertFalse(sat("2.0.0", ">=1.2.0 <2.0.0"))
        self.assertFalse(sat("1.1.0", ">=1.2.0 <2.0.0"))

    def test_whitespace_is_flexible(self):
        self.assertTrue(sat("1.5.0", "  >=1.2.0\t<2.0.0  ||  ^3.0.0 "))

    def test_empty_set_means_any(self):
        self.assertTrue(sat("5.0.0", "1.0.0 || "))
        self.assertTrue(sat("5.0.0", "   "))
        self.assertTrue(sat("5.0.0", ""))

    def test_empty_part_in_or(self):
        self.assertTrue(sat("9.0.0", "||"))


class PrereleaseRuleTests(unittest.TestCase):
    def test_prerelease_not_matching_plain_release_range(self):
        self.assertFalse(sat("1.2.4-beta", ">1.2.3"))

    def test_same_triple_prerelease_comparator_allows(self):
        self.assertTrue(sat("1.2.3-beta.2", ">1.2.3-beta.1"))
        self.assertFalse(sat("1.2.3-beta.0", ">1.2.3-beta.1"))

    def test_different_triple_not_allowed(self):
        self.assertFalse(sat("3.4.5-alpha.9", ">1.2.3-alpha.3"))

    def test_generated_zero_bounds_do_not_count_as_anchors(self):
        # Inside "1.2" (= >=1.2.0 <1.3.0-0) but with no user-written prerelease.
        self.assertFalse(sat("1.2.5-beta", "1.2"))

    def test_caret_with_prerelease_anchors(self):
        self.assertTrue(sat("1.2.3-beta.3", "^1.2.3-beta.2"))
        self.assertFalse(sat("1.2.4-beta.3", "^1.2.3-beta.2"))

    def test_prerelease_in_upper_comparator_anchors(self):
        self.assertTrue(sat("1.2.3-beta", "<1.2.3-rc"))

    def test_prerelease_anchor_from_other_set_does_not_leak(self):
        self.assertFalse(sat("1.2.3-beta.2", ">=1.2.3-beta.1 <1.2.0 || >1.2.0"))

    def test_star_does_not_match_prerelease(self):
        self.assertFalse(sat("1.0.0-beta", "*"))
        self.assertTrue(sat("1.0.0", "*"))

    def test_prerelease_with_hyphen_anchor(self):
        self.assertTrue(sat("1.2.3-beta.2", "1.2.3-beta.1 - 1.2.3-beta.3"))


class MaxSatisfyingTests(unittest.TestCase):
    VERSIONS = ["1.0.0", "1.2.0", "1.2.3", "1.2.4-beta", "1.9.0", "2.0.0", "bad", "1.2.3+build"]

    def test_highest_match(self):
        self.assertEqual(max_satisfying(self.VERSIONS, "^1.2.0"), "1.9.0")

    def test_returns_string_as_given(self):
        self.assertEqual(max_satisfying(["1.2.3+x", "1.2.3"], "1.2.3"), "1.2.3+x")

    def test_skips_invalid_strings(self):
        self.assertEqual(max_satisfying(["bad", "x.y.z", "1.0.0"], "*"), "1.0.0")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["1.0.0"], ">2.0.0"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertIsNone(max_satisfying(["bad"], "*"))

    def test_prerelease_rule_applies(self):
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.3"], ">1.2.3"), None)
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.3"], ">=1.2.3"), "1.2.3")

    def test_invalid_range_raises(self):
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "^1")


if __name__ == "__main__":
    unittest.main()
