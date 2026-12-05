import unittest

from semver import Version, max_satisfying, satisfies


def yes(version, rng):
    return satisfies(version, rng)


class PartialAndWildcardTests(unittest.TestCase):
    def test_bare_version_is_its_minor_or_major_line(self):
        self.assertTrue(yes("1.2.0", "1.2"))
        self.assertTrue(yes("1.2.9", "1.2"))
        self.assertFalse(yes("1.3.0", "1.2"))
        self.assertFalse(yes("1.1.9", "1.2"))
        self.assertTrue(yes("1.9.9", "1"))
        self.assertFalse(yes("2.0.0", "1"))

    def test_wildcards(self):
        for rng in ["1.x", "1.X", "1.*", "1", "1.x.x"]:
            self.assertTrue(yes("1.5.0", rng), rng)
        self.assertTrue(yes("1.2.7", "1.2.*"))
        self.assertFalse(yes("1.3.0", "1.2.*"))
        for rng in ["*", "x", "X", "", "   ", "*.*.*"]:
            self.assertTrue(yes("0.0.1", rng), rng)
            self.assertTrue(yes("9.9.9", rng), rng)

    def test_partial_with_operators(self):
        self.assertTrue(yes("1.2.0", ">=1.2"))
        self.assertFalse(yes("1.1.9", ">=1.2"))
        self.assertFalse(yes("1.2.9", ">1.2"))
        self.assertTrue(yes("1.3.0", ">1.2"))
        self.assertFalse(yes("1.9.9", ">1"))
        self.assertTrue(yes("2.0.0", ">1"))
        self.assertTrue(yes("1.1.9", "<1.2"))
        self.assertFalse(yes("1.2.0", "<1.2"))
        self.assertTrue(yes("1.2.9", "<=1.2"))
        self.assertFalse(yes("1.3.0", "<=1.2"))
        self.assertTrue(yes("1.9.9", "<=1"))
        self.assertFalse(yes("2.0.0", "<=1"))

    def test_star_with_operators(self):
        self.assertFalse(yes("1.0.0", "<*"))
        self.assertFalse(yes("1.0.0", ">*"))
        self.assertTrue(yes("1.0.0", ">=*"))
        self.assertTrue(yes("1.0.0", "<=*"))

    def test_equals_operator(self):
        self.assertTrue(yes("1.2.3", "=1.2.3"))
        self.assertFalse(yes("1.2.4", "=1.2.3"))
        self.assertTrue(yes("1.2.0", "=1.2"))

    def test_comparators_are_anded_inside_a_set(self):
        self.assertTrue(yes("1.5.0", ">=1.2.0 <2.0.0"))
        self.assertFalse(yes("2.0.0", ">=1.2.0 <2.0.0"))
        self.assertFalse(yes("1.1.0", ">=1.2.0 <2.0.0"))


class OperatorTests(unittest.TestCase):
    def test_plain_comparators(self):
        self.assertTrue(yes("1.2.4", ">1.2.3"))
        self.assertFalse(yes("1.2.3", ">1.2.3"))
        self.assertTrue(yes("1.2.3", ">=1.2.3"))
        self.assertTrue(yes("1.2.2", "<1.2.3"))
        self.assertTrue(yes("1.2.3", "<=1.2.3"))

    def test_or_of_sets(self):
        rng = "<1.0.0 || >=2.0.0"
        self.assertTrue(yes("0.9.0", rng))
        self.assertFalse(yes("1.5.0", rng))
        self.assertTrue(yes("2.0.0", rng))

    def test_empty_set_in_or_means_any(self):
        self.assertTrue(yes("5.0.0", "1.0.0 ||  "))

    def test_whitespace_tolerated_between_comparators(self):
        self.assertTrue(yes("1.5.0", "  >=1.0.0    <2.0.0  "))


class CaretTildeTests(unittest.TestCase):
    def test_caret(self):
        self.assertTrue(yes("1.9.9", "^1.2.3"))
        self.assertFalse(yes("2.0.0", "^1.2.3"))
        self.assertFalse(yes("1.2.2", "^1.2.3"))
        self.assertTrue(yes("0.2.9", "^0.2.3"))
        self.assertFalse(yes("0.3.0", "^0.2.3"))
        self.assertTrue(yes("0.0.3", "^0.0.3"))
        self.assertFalse(yes("0.0.4", "^0.0.3"))

    def test_caret_keeps_prerelease_on_lower_bound(self):
        self.assertTrue(yes("1.2.3-beta.2", "^1.2.3-beta.2"))
        self.assertTrue(yes("1.2.3-beta.5", "^1.2.3-beta.2"))
        self.assertFalse(yes("1.2.3-beta.1", "^1.2.3-beta.2"))
        self.assertFalse(yes("2.0.0-0", "^1.2.3-beta.2"))

    def test_tilde(self):
        self.assertTrue(yes("1.2.9", "~1.2.3"))
        self.assertFalse(yes("1.3.0", "~1.2.3"))
        self.assertFalse(yes("1.2.2", "~1.2.3"))

    def test_caret_and_tilde_need_full_version(self):
        for rng in ["^1", "^1.2", "~1", "~1.2", "^1.x", "^*"]:
            with self.subTest(rng=rng), self.assertRaises(ValueError):
                satisfies("1.0.0", rng)


class HyphenTests(unittest.TestCase):
    def test_full_bounds_are_inclusive(self):
        self.assertTrue(yes("1.2.3", "1.2.3 - 2.3.4"))
        self.assertTrue(yes("2.3.4", "1.2.3 - 2.3.4"))
        self.assertFalse(yes("2.3.5", "1.2.3 - 2.3.4"))

    def test_partial_low_fills_zeros(self):
        self.assertTrue(yes("1.2.0", "1.2 - 2.3.4"))
        self.assertFalse(yes("1.1.9", "1.2 - 2.3.4"))

    def test_partial_high_is_exclusive_of_next(self):
        self.assertTrue(yes("2.3.9", "1.2.3 - 2.3"))
        self.assertFalse(yes("2.4.0", "1.2.3 - 2.3"))
        self.assertTrue(yes("2.9.9", "1.2.3 - 2"))
        self.assertFalse(yes("3.0.0", "1.2.3 - 2"))

    def test_hyphen_needs_spaces_and_is_a_whole_set(self):
        # "1.2.3-2.3.4" is one valid version (prerelease 2.3.4), not a range.
        self.assertFalse(satisfies("1.0.0", "1.2.3-2.3.4"))
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "1.2.3 -2.3.4")
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "1.2.3- 2.3.4")
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "1.2.3 - 2.3.4 <5.0.0")


class ValidationTests(unittest.TestCase):
    def test_invalid_ranges_raise(self):
        bad = ["1.2-beta", ">=1.2-beta", "1.x.3", "1.*.3", "1.2.3.4", "=>1.2.3", "><1.2.3",
               "1.2.3 ~", "!1.2.3", "v1.2.3", ">= 1.2.3", "1.2.3 -", "a.b.c",
               "01.2.3", ">1.2.3-01"]
        for rng in bad:
            with self.subTest(rng=rng), self.assertRaises(ValueError):
                satisfies("1.0.0", rng)

    def test_invalid_version_raises(self):
        for text in ["1.2", "v1.2.3", "1.2.3 ", "", "1.2.3-"]:
            with self.subTest(version=text), self.assertRaises(ValueError):
                satisfies(text, "*")

    def test_version_object_accepted(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))

    def test_wrong_type_version_raises(self):
        with self.assertRaises(TypeError):
            satisfies(1, "*")


class PrereleaseTests(unittest.TestCase):
    def test_prerelease_excluded_without_prerelease_comparator(self):
        self.assertFalse(yes("1.2.4-beta", ">1.2.3"))
        self.assertFalse(yes("1.2.4-beta", ">=1.2.3"))
        self.assertFalse(yes("1.0.0-beta", "*"))
        self.assertFalse(yes("1.0.0-beta", ""))

    def test_prerelease_allowed_on_same_core_with_prerelease(self):
        self.assertTrue(yes("1.2.3-beta.2", ">1.2.3-beta.1"))
        self.assertFalse(yes("3.4.5-alpha.9", ">1.2.3-alpha.3"))

    def test_plain_comparator_with_prerelease_opens_that_core(self):
        self.assertTrue(yes("1.2.3-rc.1", ">=1.2.3-rc.0 <1.2.3"))
        self.assertTrue(yes("1.2.3-rc.1", "=1.2.3-rc.1"))

    def test_generated_zero_bounds_do_not_open_prereleases(self):
        self.assertFalse(yes("1.3.0-0", "1.2"))
        self.assertFalse(yes("1.2.5-beta", "1.2"))
        self.assertFalse(yes("1.9.0-beta", "1"))

    def test_prerelease_of_range_bound_core_matches_on_hyphen(self):
        self.assertTrue(yes("1.2.3-beta", "1.2.3-alpha - 1.2.4"))
        self.assertFalse(yes("1.2.4-beta", "1.2.3-alpha - 1.2.5"))

    def test_caret_prerelease_opens_core(self):
        self.assertTrue(yes("1.2.3-beta.3", "^1.2.3-beta.2"))
        self.assertFalse(yes("1.2.4-beta.3", "^1.2.3-beta.2"))

    def test_release_satisfies_without_prerelease_rule(self):
        self.assertTrue(yes("1.2.4", ">1.2.3"))


class MaxSatisfyingTests(unittest.TestCase):
    def test_returns_highest_match_as_given(self):
        versions = ["1.0.0", "1.2.0", "1.10.0", "2.0.0", "1.9.9+build"]
        self.assertEqual(max_satisfying(versions, "^1.0.0"), "1.10.0")
        self.assertEqual(max_satisfying(versions, "1.x"), "1.10.0")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["1.0.0", "2.0.0"], ">3"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_skips_invalid_version_strings(self):
        versions = ["junk", "1.2.3", "v9.9.9", "1.2.4", "01.0.0"]
        self.assertEqual(max_satisfying(versions, "*"), "1.2.4")

    def test_prerelease_rule_applies(self):
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.3"], ">1.2.3"), None)
        # 1.2.4-beta is above >1.2.3-alpha, but its core has no prerelease comparator.
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.3"], ">1.2.3-alpha"), "1.2.3")
        self.assertEqual(max_satisfying(["1.2.3-beta", "1.2.4-beta"], ">1.2.3-alpha"), "1.2.3-beta")

    def test_invalid_range_raises(self):
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "1.2-beta")

    def test_equal_precedence_first_one_wins(self):
        self.assertEqual(max_satisfying(["1.0.0+a", "1.0.0+b"], "*"), "1.0.0+a")


if __name__ == "__main__":
    unittest.main()


class WhitespaceAndLimitTests(unittest.TestCase):
    def test_only_ascii_whitespace_separates_comparators(self):
        self.assertTrue(satisfies("1.5.0", ">=1.0.0\t<2.0.0"))
        self.assertTrue(satisfies("1.5.0", ">=1.0.0\r\n<2.0.0"))
        for rng in [">=1.0.0 <2.0.0", ">=1.0.0\x1c<2.0.0", "1.2.3 - 2.0.0"]:
            with self.subTest(rng=rng), self.assertRaises(ValueError):
                satisfies("1.5.0", rng)

    def test_numbers_beyond_digit_limit_raise_clearly(self):
        huge = "9" * 5000
        for rng in [f">={huge}", f"{huge}.0.0", f"1.{huge}"]:
            with self.subTest(rng=rng[:12]), self.assertRaisesRegex(ValueError, "too large"):
                satisfies("1.0.0", rng)
        with self.assertRaisesRegex(ValueError, "too large"):
            Version.parse(huge + ".0.0")
