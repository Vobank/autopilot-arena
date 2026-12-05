import unittest

from semver import Version, satisfies


def sat(version, rng):
    return satisfies(version, rng)


class PlainAndPartialTests(unittest.TestCase):
    def test_partial_without_operator(self):
        self.assertTrue(sat("1.2.0", "1.2"))
        self.assertTrue(sat("1.2.9", "1.2"))
        self.assertFalse(sat("1.3.0", "1.2"))
        self.assertFalse(sat("1.1.9", "1.2"))
        self.assertTrue(sat("1.9.9", "1"))
        self.assertFalse(sat("2.0.0", "1"))
        self.assertFalse(sat("0.9.9", "1"))

    def test_exact_version(self):
        self.assertTrue(sat("1.2.3", "=1.2.3"))
        self.assertTrue(sat("1.2.3", "1.2.3"))
        self.assertFalse(sat("1.2.4", "1.2.3"))

    def test_build_metadata_does_not_affect_matching(self):
        self.assertTrue(sat("1.2.3+meta", "1.2.3"))
        self.assertTrue(sat("1.2.3", "=1.2.3+other"))

    def test_wildcards(self):
        for rng in ["*", "x", "X", "x.x", "*.*"]:
            with self.subTest(rng=rng):
                self.assertTrue(sat("1.2.3", rng))
        for rng in ["1.x", "1.X", "1.*", "1.*.*", "1.2.x"]:
            with self.subTest(rng=rng):
                self.assertTrue(sat("1.2.3", rng))
        self.assertTrue(sat("0.0.1", "*"))
        self.assertTrue(sat("1.5.0", "1.x"))
        self.assertFalse(sat("2.0.0", "1.x"))
        self.assertTrue(sat("1.2.9", "1.2.*"))
        self.assertFalse(sat("1.3.0", "1.2.*"))

    def test_comparison_operators_with_partials(self):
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

    def test_star_comparators(self):
        self.assertFalse(sat("1.0.0", "<*"))
        self.assertFalse(sat("1.0.0", ">*"))
        self.assertTrue(sat("1.0.0", ">=*"))
        self.assertTrue(sat("1.0.0", "<=*"))

    def test_full_comparators(self):
        self.assertTrue(sat("1.2.4", ">1.2.3"))
        self.assertFalse(sat("1.2.3", ">1.2.3"))
        self.assertTrue(sat("1.2.3", ">=1.2.3"))
        self.assertTrue(sat("1.2.2", "<1.2.3"))
        self.assertFalse(sat("1.2.3", "<1.2.3"))
        self.assertTrue(sat("1.2.3", "<=1.2.3"))

    def test_and_within_a_set(self):
        self.assertTrue(sat("1.4.9", ">=1.2.3 <1.5.0"))
        self.assertFalse(sat("1.5.0", ">=1.2.3 <1.5.0"))
        self.assertFalse(sat("1.2.2", ">=1.2.3 <1.5.0"))

    def test_or_between_sets(self):
        rng = "1.2.x || >=2.5.0 <3"
        self.assertTrue(sat("1.2.5", rng))
        self.assertTrue(sat("2.5.1", rng))
        self.assertFalse(sat("2.4.0", rng))
        self.assertFalse(sat("3.0.0", rng))

    def test_empty_range_or_set_means_any(self):
        self.assertTrue(sat("9.9.9", ""))
        self.assertTrue(sat("9.9.9", "   "))
        self.assertTrue(sat("9.9.9", "1.2.3 || "))
        self.assertTrue(sat("9.9.9", " || 1.2.3"))


class CaretTildeTests(unittest.TestCase):
    def test_caret(self):
        self.assertTrue(sat("1.2.3", "^1.2.3"))
        self.assertTrue(sat("1.9.0", "^1.2.3"))
        self.assertFalse(sat("2.0.0", "^1.2.3"))
        self.assertFalse(sat("1.2.2", "^1.2.3"))
        self.assertTrue(sat("0.2.9", "^0.2.3"))
        self.assertFalse(sat("0.3.0", "^0.2.3"))
        self.assertTrue(sat("0.0.3", "^0.0.3"))
        self.assertFalse(sat("0.0.4", "^0.0.3"))

    def test_caret_keeps_prerelease_on_lower_bound(self):
        self.assertTrue(sat("1.2.3-beta.2", "^1.2.3-beta.2"))
        self.assertTrue(sat("1.2.3-beta.3", "^1.2.3-beta.2"))
        self.assertFalse(sat("1.2.3-beta.1", "^1.2.3-beta.2"))
        self.assertFalse(sat("1.2.4-beta", "^1.2.3-beta.2"))

    def test_tilde(self):
        self.assertTrue(sat("1.2.3", "~1.2.3"))
        self.assertTrue(sat("1.2.9", "~1.2.3"))
        self.assertFalse(sat("1.3.0", "~1.2.3"))
        self.assertFalse(sat("1.2.2", "~1.2.3"))

    def test_caret_and_tilde_need_full_versions(self):
        for rng in ["^1.2", "^1", "^1.x", "^*", "^", "~1.2", "~1", "~1.x", "~*"]:
            with self.subTest(rng=rng):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", rng)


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
        self.assertFalse(sat("2.4.0", "1.2.3 - 2.3"))
        self.assertTrue(sat("2.9.9", "1.2.3 - 2"))
        self.assertFalse(sat("3.0.0", "1.2.3 - 2"))

    def test_hyphen_must_be_whole_set_with_spaces(self):
        for rng in ["1.2.3 -", "- 1.2.3", "1.2.3 - 2 - 3", "1.2.3 - 2 >1", "1.2.3-2.3", "1.2.3 -2.3"]:
            with self.subTest(rng=rng):
                if rng == "1.2.3-2.3":
                    # no spaces: a single prerelease version, valid
                    self.assertTrue(sat("1.2.3-2.3", rng))
                    continue
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", rng)


class PrereleaseRuleTests(unittest.TestCase):
    def test_prerelease_needs_user_prerelease_on_same_core(self):
        self.assertFalse(sat("1.2.4-beta", ">1.2.3"))
        self.assertTrue(sat("1.2.3-beta.2", ">1.2.3-beta.1"))
        self.assertFalse(sat("3.4.5-alpha.9", ">1.2.3-alpha.3"))

    def test_generated_bounds_do_not_allow_prereleases(self):
        self.assertFalse(sat("1.2.3-beta", "<1.2"))
        self.assertFalse(sat("1.2.3-beta", "1.2"))
        self.assertFalse(sat("2.0.0-beta", "1"))

    def test_caret_and_hyphen_user_prereleases_allow_prereleases(self):
        self.assertTrue(sat("1.2.3-beta", "^1.2.3-alpha"))
        self.assertTrue(sat("1.2.3-beta", "1.2.3-alpha - 1.2.3-zeta"))
        self.assertFalse(sat("1.2.4-beta", "1.2.3-alpha - 1.2.5"))

    def test_exact_prerelease(self):
        self.assertTrue(sat("1.2.3-beta", "1.2.3-beta"))
        self.assertFalse(sat("1.2.3-alpha", "1.2.3-beta"))

    def test_rule_applies_per_set(self):
        # the prerelease comparator sits in the first set; the second set cannot use it
        self.assertFalse(sat("1.2.4-beta", ">1.2.3-alpha || <1.2.5"))

    def test_star_accepts_prereleases(self):
        self.assertTrue(sat("1.0.0-beta", "*"))
        self.assertTrue(sat("1.0.0-beta", ""))


class InvalidRangeTests(unittest.TestCase):
    def test_invalid_ranges_raise(self):
        for rng in [
            "1.2-beta",
            "1.x.3",
            ">= 1.2",
            "> 1.2.3",
            "=",
            ">",
            "v1.2.3",
            ">=1.2.3.4",
            ">1.2.3-",
            "1..2",
            "1.2.3 <>",
            "^*",
            "1 ~ 2",
        ]:
            with self.subTest(rng=rng):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", rng)

    def test_invalid_version_raises(self):
        for v in ["1.2", "x.y.z", "", "01.0.0", "1.0.0-01"]:
            with self.subTest(v=v):
                with self.assertRaises(ValueError):
                    satisfies(v, "*")

    def test_version_object_accepted(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))


if __name__ == "__main__":
    unittest.main()
