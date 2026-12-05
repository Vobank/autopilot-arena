import unittest

from semver import satisfies


def ok(version, range_text):
    return satisfies(version, range_text)


class PartialAndWildcardTests(unittest.TestCase):
    def test_bare_partial_means_its_series(self):
        self.assertTrue(ok("1.2.0", "1.2"))
        self.assertTrue(ok("1.2.9", "1.2"))
        self.assertFalse(ok("1.3.0", "1.2"))
        self.assertFalse(ok("1.1.9", "1.2"))
        self.assertTrue(ok("1.9.9", "1"))
        self.assertFalse(ok("2.0.0", "1"))

    def test_equals_operator_matches_like_no_operator(self):
        self.assertTrue(ok("1.2.5", "=1.2"))
        self.assertFalse(ok("1.3.0", "=1.2"))

    def test_greater_partial(self):
        self.assertTrue(ok("1.2.9", ">=1.2"))
        self.assertFalse(ok("1.1.9", ">=1.2"))
        self.assertFalse(ok("1.2.9", ">1.2"))
        self.assertTrue(ok("1.3.0", ">1.2"))
        self.assertFalse(ok("1.9.9", ">1"))
        self.assertTrue(ok("2.0.0", ">1"))

    def test_less_partial(self):
        self.assertFalse(ok("1.2.0", "<1.2"))
        self.assertTrue(ok("1.1.9", "<1.2"))
        self.assertTrue(ok("1.2.9", "<=1.2"))
        self.assertFalse(ok("1.3.0", "<=1.2"))
        self.assertTrue(ok("1.9.9", "<=1"))
        self.assertFalse(ok("2.0.0", "<=1"))

    def test_wildcards(self):
        for text in ("1.x", "1.X", "1.*"):
            with self.subTest(text=text):
                self.assertTrue(ok("1.0.0", text))
                self.assertFalse(ok("2.0.0", text))
        self.assertTrue(ok("1.2.7", "1.2.*"))
        self.assertFalse(ok("1.3.0", "1.2.*"))

    def test_lone_wildcards_match_any_release(self):
        for text in ("*", "x", "X", "", "   ", "x.x", ">=*", "<=*", "=*"):
            with self.subTest(text=text):
                self.assertTrue(ok("0.0.1", text))
                self.assertTrue(ok("99.9.9", text))

    def test_strict_and_nothing_wildcards_match_nothing(self):
        for text in ("<*", ">*"):
            with self.subTest(text=text):
                self.assertFalse(ok("0.0.1", text))
                self.assertFalse(ok("99.9.9", text))

    def test_invalid_comparators_raise(self):
        for text in ("1.x.3", "1.2-beta", "1.2+build", "01", "1.2.3.4", "> 1.2", ">=", "=<1.2", "1..2", "a"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    satisfies("1.0.0", text)


class ExplicitComparatorTests(unittest.TestCase):
    def test_full_comparators(self):
        self.assertTrue(ok("1.2.3", "1.2.3"))
        self.assertFalse(ok("1.2.4", "1.2.3"))
        self.assertTrue(ok("1.2.4", ">1.2.3"))
        self.assertTrue(ok("1.2.3", ">=1.2.3"))
        self.assertTrue(ok("1.2.2", "<1.2.3"))
        self.assertTrue(ok("1.2.3", "<=1.2.3"))

    def test_and_sets(self):
        self.assertTrue(ok("1.5.0", ">=1.2.0 <2.0.0"))
        self.assertFalse(ok("2.0.0", ">=1.2.0 <2.0.0"))
        self.assertFalse(ok("1.1.0", ">=1.2.0 <2.0.0"))

    def test_or_of_sets(self):
        self.assertTrue(ok("1.2.3", "1.2.3 || >=2.0.0 <3"))
        self.assertTrue(ok("2.5.0", "1.2.3 || >=2.0.0 <3"))
        self.assertFalse(ok("3.0.0", "1.2.3 || >=2.0.0 <3"))
        self.assertFalse(ok("1.5.0", "1.2.3 || >=2.0.0 <3"))

    def test_empty_range_or_set_means_any(self):
        self.assertTrue(ok("4.5.6", "||"))
        self.assertTrue(ok("4.5.6", ""))
        self.assertTrue(ok("4.5.6", "   "))
        self.assertTrue(ok("1.0.0", "1.0.0 || "))
        self.assertTrue(ok("9.0.0", "1.0.0 || "))

    def test_invalid_range_raises(self):
        for text in (">=1.2 ~", "^1.2", "1.2.3 - ", "1.0.0 - 2.0.0 - 3.0.0"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    satisfies("1.0.0", text)


class CaretTildeTests(unittest.TestCase):
    def test_caret_major(self):
        self.assertTrue(ok("1.2.3", "^1.2.3"))
        self.assertTrue(ok("1.9.9", "^1.2.3"))
        self.assertFalse(ok("2.0.0", "^1.2.3"))
        self.assertFalse(ok("1.2.2", "^1.2.3"))

    def test_caret_minor_for_zero_major(self):
        self.assertTrue(ok("0.2.9", "^0.2.3"))
        self.assertFalse(ok("0.3.0", "^0.2.3"))

    def test_caret_patch_for_zero_minor(self):
        self.assertTrue(ok("0.0.3", "^0.0.3"))
        self.assertFalse(ok("0.0.4", "^0.0.3"))

    def test_caret_prerelease_on_lower_bound(self):
        self.assertTrue(ok("1.2.3-beta.2", "^1.2.3-beta.2"))
        self.assertTrue(ok("1.2.3-beta.3", "^1.2.3-beta.2"))
        self.assertTrue(ok("1.2.3", "^1.2.3-beta.2"))
        self.assertFalse(ok("1.2.3-beta.1", "^1.2.3-beta.2"))
        self.assertFalse(ok("2.0.0", "^1.2.3-beta.2"))

    def test_tilde(self):
        self.assertTrue(ok("1.2.3", "~1.2.3"))
        self.assertTrue(ok("1.2.9", "~1.2.3"))
        self.assertFalse(ok("1.3.0", "~1.2.3"))
        self.assertFalse(ok("1.2.2", "~1.2.3"))

    def test_caret_and_tilde_need_full_versions(self):
        for text in ("^1.2", "^1", "~1.2", "^1.x.3", "^*", "~", "^", "^1.2.3-"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", text)


class HyphenTests(unittest.TestCase):
    def test_partial_lower_fills_zeros(self):
        self.assertTrue(ok("1.2.0", "1.2 - 2.3.4"))
        self.assertTrue(ok("2.3.4", "1.2 - 2.3.4"))
        self.assertFalse(ok("2.3.5", "1.2 - 2.3.4"))
        self.assertFalse(ok("1.1.9", "1.2 - 2.3.4"))

    def test_partial_upper_is_exclusive_of_next(self):
        self.assertTrue(ok("1.2.3", "1.2.3 - 2.3"))
        self.assertTrue(ok("2.3.9", "1.2.3 - 2.3"))
        self.assertFalse(ok("2.4.0", "1.2.3 - 2.3"))
        self.assertFalse(ok("1.2.2", "1.2.3 - 2.3"))

    def test_major_only_upper(self):
        self.assertTrue(ok("2.9.9", "1.2.3 - 2"))
        self.assertFalse(ok("3.0.0", "1.2.3 - 2"))

    def test_hyphen_needs_spaces_and_must_stand_alone(self):
        for text in ("1.2.3 -2.0.0", "1.2.3- 2.0.0", "1.2.3 - 2.0.0 <3.0.0", "<1.2 - 2.0.0"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", text)


class PrereleaseRuleTests(unittest.TestCase):
    def test_prerelease_needs_user_prerelease_on_same_core(self):
        self.assertFalse(ok("1.2.4-beta", ">1.2.3"))
        self.assertTrue(ok("1.2.3-beta.2", ">1.2.3-beta.1"))
        self.assertFalse(ok("3.4.5-alpha.9", ">1.2.3-alpha.3"))

    def test_release_is_not_affected(self):
        self.assertTrue(ok("1.2.4", ">1.2.3"))

    def test_prerelease_matches_exact_prerelease_comparator(self):
        self.assertTrue(ok("1.2.3-rc.1", "=1.2.3-rc.1"))

    def test_generated_zero_bounds_do_not_admit_prereleases(self):
        self.assertFalse(ok("1.2.0-alpha", "<1.2"))
        self.assertFalse(ok("1.2.0-alpha", "1.2"))

    def test_prerelease_needs_a_user_comparator_in_the_same_set(self):
        self.assertFalse(ok("1.2.3-beta.2", ">=1.2.0 || <1.2.3"))
        self.assertTrue(ok("1.2.3-beta.2", ">=1.2.3-beta.1 <1.2.4"))
        self.assertFalse(ok("1.2.3-beta.2", ">=1.2.0-beta.1 <1.2.4"))  # prerelease names another core

    def test_star_and_any_do_not_match_prereleases(self):
        self.assertFalse(ok("1.0.0-beta", "*"))
        self.assertFalse(ok("1.0.0-beta", ""))

    def test_prerelease_on_hyphen_and_tilde_bounds_admits_prereleases(self):
        self.assertTrue(ok("1.2.3-beta.2", "1.2.3-beta.1 - 2.0.0"))
        self.assertTrue(ok("1.2.3-beta.2", "~1.2.3-beta.1"))
        self.assertFalse(ok("1.2.4-beta", "~1.2.3-beta.1"))

    def test_unicode_space_is_not_a_separator(self):
        with self.assertRaises(ValueError):
            satisfies("1.2.3", "1.2.3 - 2.0.0")

    def test_build_metadata_in_comparator_is_ignored(self):
        self.assertTrue(ok("1.2.3", "=1.2.3+build.7"))

    def test_accepts_version_objects(self):
        from semver import Version

        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))

    def test_invalid_version_string_raises(self):
        with self.assertRaises(ValueError):
            satisfies("1.2", "^1.0.0")


if __name__ == "__main__":
    unittest.main()
