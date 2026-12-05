import unittest

from semver import max_satisfying, satisfies


class SatisfiesTests(unittest.TestCase):
    def assertSat(self, version, range_):
        self.assertTrue(satisfies(version, range_), f"{version} should satisfy {range_!r}")

    def assertNotSat(self, version, range_):
        self.assertFalse(satisfies(version, range_), f"{version} should not satisfy {range_!r}")

    def test_plain_comparators(self):
        self.assertSat("1.2.3", "=1.2.3")
        self.assertSat("1.2.3", "1.2.3")
        self.assertNotSat("1.2.4", "=1.2.3")
        self.assertSat("1.2.4", ">1.2.3")
        self.assertNotSat("1.2.3", ">1.2.3")
        self.assertSat("1.2.3", ">=1.2.3")
        self.assertSat("1.2.2", "<1.2.3")
        self.assertSat("1.2.3", "<=1.2.3")
        self.assertNotSat("1.2.4", "<=1.2.3")

    def test_build_metadata_ignored_in_range(self):
        self.assertSat("1.2.3+build", "=1.2.3")
        self.assertSat("1.2.3+build", "<=1.2.3")

    def test_and_within_set(self):
        self.assertSat("1.5.0", ">=1.2.3 <2.0.0")
        self.assertNotSat("2.0.0", ">=1.2.3 <2.0.0")
        self.assertNotSat("1.2.2", ">=1.2.3 <2.0.0")

    def test_or_between_sets(self):
        self.assertSat("1.5.0", "<1.0.0 || >=1.5.0 <2.0.0")
        self.assertSat("0.5.0", "<1.0.0 || >=1.5.0 <2.0.0")
        self.assertNotSat("1.2.0", "<1.0.0 || >=1.5.0 <2.0.0")

    def test_empty_range_and_set_mean_any(self):
        self.assertSat("0.0.1", "")
        self.assertSat("9.9.9", "   ")
        self.assertSat("1.0.0", " || 2.0.0")  # an empty set in the OR is "any"

    def test_lone_wildcards(self):
        for wildcard in ["*", "x", "X"]:
            with self.subTest(wildcard=wildcard):
                self.assertSat("0.0.1", wildcard)
                self.assertSat("99.0.0", wildcard)

    def test_partial_no_operator(self):
        self.assertSat("1.2.0", "1.2")
        self.assertSat("1.2.9", "1.2")
        self.assertNotSat("1.3.0", "1.2")
        self.assertNotSat("1.3.0-0", "1.2")
        self.assertNotSat("1.1.9", "1.2")
        self.assertSat("1.9.9", "1")
        self.assertNotSat("2.0.0", "1")
        self.assertNotSat("0.9.9", "1")

    def test_partial_with_wildcards(self):
        self.assertSat("1.5.0", "1.x")
        self.assertSat("1.5.0", "1.*")
        self.assertNotSat("2.0.0", "1.X")
        self.assertSat("1.2.7", "1.2.*")
        self.assertNotSat("1.3.0", "1.2.x")
        self.assertSat("3.1.4", "x.x.x")
        self.assertSat("3.1.4", "*.*")

    def test_partial_with_operators(self):
        self.assertSat("1.2.0", ">=1.2")
        self.assertNotSat("1.1.9", ">=1.2")
        self.assertNotSat("1.2.9", ">1.2")
        self.assertSat("1.3.0", ">1.2")
        self.assertSat("2.0.0", ">1")
        self.assertNotSat("1.9.9", ">1")
        self.assertSat("1.1.9", "<1.2")
        self.assertNotSat("1.2.0", "<1.2")
        self.assertSat("1.2.9", "<=1.2")
        self.assertNotSat("1.3.0", "<=1.2")
        self.assertSat("1.9.9", "<=1")
        self.assertNotSat("2.0.0", "<=1")
        self.assertSat("1.2.0", "=1.2")
        self.assertNotSat("1.3.0", "=1.2")

    def test_wildcard_with_operators(self):
        self.assertSat("0.0.1", ">=*")
        self.assertSat("0.0.1", "<=*")
        self.assertSat("0.0.1", "=*")
        self.assertNotSat("0.0.1", "<*")
        self.assertNotSat("0.0.1", ">*")
        self.assertNotSat("1.0.0", "<x")

    def test_caret(self):
        self.assertSat("1.2.3", "^1.2.3")
        self.assertSat("1.9.9", "^1.2.3")
        self.assertNotSat("2.0.0", "^1.2.3")
        self.assertNotSat("1.2.2", "^1.2.3")
        self.assertSat("0.2.9", "^0.2.3")
        self.assertNotSat("0.3.0", "^0.2.3")
        self.assertSat("0.0.3", "^0.0.3")
        self.assertNotSat("0.0.4", "^0.0.3")
        self.assertNotSat("0.0.4-0", "^0.0.3")

    def test_caret_with_prerelease_lower_bound(self):
        self.assertSat("1.2.3-beta.2", "^1.2.3-beta.2")
        self.assertSat("1.2.3", "^1.2.3-beta.2")
        self.assertNotSat("1.2.3-beta.1", "^1.2.3-beta.2")
        self.assertNotSat("2.0.0-0", "^1.2.3-beta.2")

    def test_tilde(self):
        self.assertSat("1.2.3", "~1.2.3")
        self.assertSat("1.2.9", "~1.2.3")
        self.assertNotSat("1.3.0", "~1.2.3")
        self.assertNotSat("1.2.2", "~1.2.3")
        self.assertSat("0.0.5", "~0.0.3")
        self.assertNotSat("0.1.0", "~0.0.3")

    def test_caret_and_tilde_need_full_version(self):
        for bad in ["^1", "^1.2", "^1.x", "^*", "~1", "~1.2", "~1.2.x", "~*", "^x"]:
            with self.subTest(range=bad):
                with self.assertRaises(ValueError):
                    satisfies("1.0.0", bad)

    def test_hyphen_range(self):
        self.assertSat("1.2.3", "1.2.3 - 2.3.4")
        self.assertSat("2.3.4", "1.2.3 - 2.3.4")
        self.assertNotSat("2.3.5", "1.2.3 - 2.3.4")
        self.assertNotSat("1.2.2", "1.2.3 - 2.3.4")

    def test_hyphen_partial_lower_fills_zeros(self):
        self.assertSat("1.2.0", "1.2 - 2.3.4")
        self.assertNotSat("1.1.9", "1.2 - 2.3.4")

    def test_hyphen_partial_upper_is_exclusive(self):
        self.assertSat("2.3.9", "1.2.3 - 2.3")
        self.assertNotSat("2.4.0", "1.2.3 - 2.3")
        self.assertNotSat("2.4.0-0", "1.2.3 - 2.3")
        self.assertSat("2.9.9", "1.2.3 - 2")
        self.assertNotSat("3.0.0", "1.2.3 - 2")

    def test_hyphen_needs_spaces_and_whole_set(self):
        for bad in ["1.2.3 -2.3.4", "1.2.3- 2.3.4", "1.2.3 - 2.3.4 - 3", "1.2.3 - ", "1.2.3 - >=2", "1.2.3 >=1.0 - 2"]:
            with self.subTest(range=bad):
                with self.assertRaises(ValueError):
                    satisfies("1.0.0", bad)

    def test_prerelease_version_excluded_without_prerelease_comparator(self):
        self.assertNotSat("1.2.4-beta", ">1.2.3")
        self.assertNotSat("1.2.4-beta", ">=1.2.3")
        self.assertNotSat("1.2.4-beta", "*")
        self.assertNotSat("1.2.4-beta", "1.x")
        self.assertNotSat("1.2.4-beta", "^1.2.3")

    def test_prerelease_version_matches_with_same_core_prerelease_comparator(self):
        self.assertSat("1.2.3-beta.2", ">1.2.3-beta.1")
        self.assertSat("1.2.3-beta.2", ">1.2.3-beta.1 <1.2.4")
        self.assertNotSat("1.2.3-beta.0", ">1.2.3-beta.1")

    def test_prerelease_from_other_core_does_not_help(self):
        self.assertNotSat("3.4.5-alpha.9", ">1.2.3-alpha.3")

    def test_prerelease_comparator_matching_core_allows_prereleases_in_its_set(self):
        self.assertSat("1.2.3-rc.1", ">=1.2.3-alpha <=1.2.3-rc.5")
        self.assertNotSat("1.2.3-rc.1", "1.2.3-alpha")  # bare comparator means "="

    def test_prerelease_rule_is_per_set(self):
        # The prerelease comparator is in the first set only.
        self.assertNotSat("1.2.4-beta", ">=1.2.3-rc.1 || >1.2.3")
        self.assertSat("1.2.3-rc.2", ">=1.2.3-rc.1 || >1.2.3")

    def test_prerelease_from_hyphen_bound_counts(self):
        self.assertSat("1.2.3-beta.2", "1.2.3-beta.1 - 2.0.0")

    def test_prerelease_from_caret_counts(self):
        self.assertSat("1.2.3-beta.5", "^1.2.3-beta.2")

    def test_generated_bounds_do_not_count_as_prerelease_comparators(self):
        self.assertNotSat("2.0.0-beta", "<2.0.0-0 >=1.0.0")
        self.assertNotSat("1.3.0-beta", "1.2")

    def test_accepts_version_objects(self):
        from semver import Version

        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))

    def test_invalid_version_raises(self):
        for bad in ["01.0.0", "1.0", "v1.0.0", " 1.0.0", "1.0.0-"]:
            with self.subTest(version=bad):
                with self.assertRaises(ValueError):
                    satisfies(bad, "*")

    def test_invalid_comparators_raise(self):
        bad_ranges = [
            "1.2-beta", ">=1.2-beta", "1.x.3", "1.2.x.4", "1.2.3.4", "1..2",
            ">= 1.2.3", "< 1.2.3", "==1.2.3", "=>1.2.3", "!1.2.3", "1.2.3 1.2.3-",
            "a", "1.2.3,1.2.4", "*.1", "x.2.3", "01.2.3", ">=", "1.2.3 || ^1.2",
            "~1", "^", "1.2.3+build+x", "1.2.3-01",
        ]
        for bad in bad_ranges:
            with self.subTest(range=bad):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", bad)

    def test_invalid_range_raises_even_when_version_valid(self):
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "1.2-beta")


class MaxSatisfyingTests(unittest.TestCase):
    def test_returns_highest_match_as_given(self):
        self.assertEqual(
            max_satisfying(["1.2.0", "1.9.1", "2.0.0", "1.2.1+build"], "^1.2.0"),
            "1.9.1",
        )

    def test_returns_string_unchanged(self):
        self.assertEqual(max_satisfying(["1.0.0+meta", "0.5.0"], "*"), "1.0.0+meta")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["0.1.0", "3.0.0"], "^1.0.0"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_skips_invalid_version_strings(self):
        self.assertEqual(max_satisfying(["01.0.0", "1.0", "1.5.0", "garbage"], "1.x"), "1.5.0")

    def test_prerelease_rule_applies(self):
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.3"], ">1.2.3"), None)
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.3-beta.2"], ">1.2.3-beta.1"), "1.2.3-beta.2")

    def test_prerelease_is_lower_than_release(self):
        self.assertEqual(max_satisfying(["1.0.0", "1.1.0-rc.1"], ">=1.0.0-rc.1"), "1.0.0")

    def test_first_of_equal_precedence_wins(self):
        self.assertEqual(max_satisfying(["1.0.0+b", "1.0.0+a"], "*"), "1.0.0+b")

    def test_invalid_range_raises(self):
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "^1.2")

    def test_empty_range_matches_any_release(self):
        self.assertEqual(max_satisfying(["1.0.0", "2.0.0-beta", "1.5.0"], ""), "1.5.0")


if __name__ == "__main__":
    unittest.main()
