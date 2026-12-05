import unittest

from semver import Version, max_satisfying, satisfies


class SatisfiesTests(unittest.TestCase):
    def assertSat(self, version, rng):
        self.assertTrue(satisfies(version, rng), f"{version} should satisfy {rng!r}")

    def assertNotSat(self, version, rng):
        self.assertFalse(satisfies(version, rng), f"{version} should not satisfy {rng!r}")

    def assertInvalid(self, rng):
        with self.assertRaises(ValueError, msg=repr(rng)):
            satisfies("1.0.0", rng)

    # Plain comparators

    def test_plain_comparators(self):
        self.assertSat("1.2.3", ">=1.2.3")
        self.assertNotSat("1.2.2", ">=1.2.3")
        self.assertSat("1.2.4", ">1.2.3")
        self.assertNotSat("1.2.3", ">1.2.3")
        self.assertSat("1.2.3", "<=1.2.3")
        self.assertSat("1.2.2", "<1.2.3")
        self.assertSat("1.2.3", "=1.2.3")
        self.assertSat("1.2.3", "1.2.3")
        self.assertNotSat("1.2.4", "=1.2.3")

    def test_version_objects_accepted(self):
        self.assertTrue(satisfies(Version.parse("1.9.0"), "^1.0.0"))
        self.assertFalse(satisfies(Version.parse("2.0.0"), "^1.0.0"))

    def test_build_metadata_ignored(self):
        self.assertSat("1.2.3+build.9", "=1.2.3+other")
        self.assertSat("1.2.3+x", ">=1.2.3")

    def test_and_within_set(self):
        self.assertSat("1.5.0", ">=1.0.0 <2.0.0")
        self.assertNotSat("2.0.0", ">=1.0.0 <2.0.0")

    # Partial versions

    def test_partial_no_operator(self):
        self.assertSat("1.2.0", "1.2")
        self.assertSat("1.2.99", "1.2")
        self.assertNotSat("1.3.0", "1.2")
        self.assertNotSat("1.1.9", "1.2")
        self.assertSat("1.9.9", "1")
        self.assertNotSat("2.0.0", "1")
        self.assertNotSat("0.9.9", "1")

    def test_partial_with_equals(self):
        self.assertSat("1.2.5", "=1.2")
        self.assertNotSat("1.3.0", "=1.2")

    def test_partial_greater_and_less(self):
        self.assertSat("1.2.0", ">=1.2")
        self.assertNotSat("1.1.9", ">=1.2")
        self.assertNotSat("1.2.9", ">1.2")
        self.assertSat("1.3.0", ">1.2")
        self.assertNotSat("1.99.0", ">1")
        self.assertSat("2.0.0", ">1")
        self.assertNotSat("1.2.0", "<1.2")  # means <1.2.0-0
        self.assertNotSat("1.2.9", "<1.2")
        self.assertSat("1.1.9", "<1.2")
        self.assertSat("1.2.0", "<=1")  # means <2.0.0-0
        self.assertSat("1.9.9", "<=1")
        self.assertNotSat("2.0.0", "<=1")
        self.assertSat("1.2.9", "<=1.2")
        self.assertNotSat("1.3.0", "<=1.2")

    def test_wildcards(self):
        for rng in ["1.x", "1.X", "1.*", "1.x.x", "1.*.*"]:
            with self.subTest(rng=rng):
                self.assertSat("1.0.0", rng)
                self.assertSat("1.9.9", rng)
                self.assertNotSat("2.0.0", rng)
        self.assertSat("1.2.9", "1.2.*")
        self.assertNotSat("1.3.0", "1.2.*")

    def test_lone_wildcards_match_any(self):
        for rng in ["*", "x", "X", ""]:
            with self.subTest(rng=rng):
                self.assertSat("0.0.1", rng)
                self.assertSat("99.0.0", rng)

    def test_wildcard_comparators(self):
        self.assertNotSat("9.9.9", "<*")
        self.assertNotSat("9.9.9", ">*")
        self.assertSat("9.9.9", ">=*")
        self.assertSat("0.0.0", "<=*")
        self.assertSat("1.0.0", "1.x || *")

    # Caret and tilde

    def test_caret(self):
        self.assertSat("1.2.3", "^1.2.3")
        self.assertSat("1.9.0", "^1.2.3")
        self.assertNotSat("2.0.0", "^1.2.3")
        self.assertNotSat("1.2.2", "^1.2.3")
        self.assertSat("0.2.3", "^0.2.3")
        self.assertSat("0.2.9", "^0.2.3")
        self.assertNotSat("0.3.0", "^0.2.3")
        self.assertSat("0.0.3", "^0.0.3")
        self.assertNotSat("0.0.4", "^0.0.3")
        self.assertNotSat("0.0.2", "^0.0.3")

    def test_tilde(self):
        self.assertSat("1.2.3", "~1.2.3")
        self.assertSat("1.2.9", "~1.2.3")
        self.assertNotSat("1.3.0", "~1.2.3")
        self.assertNotSat("1.2.2", "~1.2.3")

    def test_caret_and_tilde_require_full_version(self):
        for rng in ["^1", "^1.2", "^1.x", "^*", "~1", "~1.2", "~1.x", "~*"]:
            with self.subTest(rng=rng):
                self.assertInvalid(rng)

    # Hyphen ranges

    def test_hyphen_full(self):
        self.assertSat("1.2.3", "1.2.3 - 2.3.4")
        self.assertSat("2.3.4", "1.2.3 - 2.3.4")
        self.assertNotSat("2.3.5", "1.2.3 - 2.3.4")
        self.assertNotSat("1.2.2", "1.2.3 - 2.3.4")

    def test_hyphen_partial_lower_fills_zeros(self):
        self.assertSat("1.2.0", "1.2 - 2.3.4")
        self.assertNotSat("1.1.9", "1.2 - 2.3.4")

    def test_hyphen_partial_upper_is_exclusive_of_next(self):
        self.assertSat("2.3.9", "1.2.3 - 2.3")
        self.assertNotSat("2.4.0", "1.2.3 - 2.3")
        self.assertSat("2.99.0", "1.2.3 - 2")
        self.assertNotSat("3.0.0", "1.2.3 - 2")

    def test_hyphen_must_be_whole_set(self):
        self.assertInvalid("1.2.3 - 2.3.4 <3")
        self.assertInvalid("1.2.3 - ")
        self.assertInvalid(">=1.2.3 - 2.3.4")
        self.assertInvalid("1.2.3 -")

    # Operator followed by whitespace is invalid

    def test_space_between_operator_and_version_is_invalid(self):
        self.assertInvalid(">= 1.2.3")
        self.assertInvalid(">=")

    # Sets and OR

    def test_or(self):
        self.assertSat("1.5.0", "<1.0.0 || >=1.5.0")
        self.assertSat("0.5.0", "<1.0.0 || >=1.5.0")
        self.assertNotSat("1.2.0", "<1.0.0 || >=1.5.0")
        self.assertSat("1.0.0", "1.0.0||2.0.0")

    def test_empty_set_means_any(self):
        self.assertSat("5.0.0", "1.0.0 || ")
        self.assertSat("5.0.0", "   ")

    def test_invalid_ranges(self):
        for rng in [
            "1.2-beta",
            "1.x.3",
            "*.2",
            "1.2.3.4",
            "v1.2.3",
            "1.2.x-beta",
            "1.2.3-beta+x+y",
            "=",
            ">",
            "!1.2.3",
            "1 | 2",
            "1.2.3 1.2.4 |",
            "1.2.3+",
            "<=",
            ">>1.2.3",
            "1.2.3-01",
        ]:
            with self.subTest(rng=rng):
                self.assertInvalid(rng)

    def test_invalid_version_string_raises(self):
        with self.assertRaises(ValueError):
            satisfies("1.2", ">=1.0.0")
        with self.assertRaises(ValueError):
            satisfies("v1.0.0", ">=1.0.0")

    def test_non_string_range_raises(self):
        with self.assertRaises(ValueError):
            satisfies("1.0.0", None)  # type: ignore[arg-type]

    # Prerelease rules

    def test_prerelease_excluded_without_prerelease_comparator(self):
        self.assertNotSat("1.2.4-beta", ">1.2.3")
        self.assertNotSat("1.2.3-beta", "*")
        self.assertNotSat("1.2.3-beta", "")
        self.assertNotSat("1.2.3-beta", "1.2.3")

    def test_prerelease_allowed_with_same_core_comparator(self):
        self.assertSat("1.2.3-beta.2", ">1.2.3-beta.1")
        self.assertSat("1.2.3-beta.2", ">=1.2.3-beta.1 <1.2.4")
        self.assertSat("1.2.3-beta", "1.2.3-beta")

    def test_prerelease_with_different_core_rejected(self):
        self.assertNotSat("3.4.5-alpha.9", ">1.2.3-alpha.3")

    def test_prerelease_caret(self):
        self.assertSat("1.2.3-beta.2", "^1.2.3-beta.2")
        self.assertSat("1.2.3-beta.3", "^1.2.3-beta.2")
        self.assertSat("1.9.0", "^1.2.3-beta.2")
        self.assertNotSat("1.2.3-beta.1", "^1.2.3-beta.2")
        self.assertNotSat("2.0.0-0", "^1.2.3-beta.2")
        self.assertNotSat("2.0.0-beta", "^1.2.3-beta.2")

    def test_prerelease_in_hyphen_bound(self):
        self.assertSat("1.2.3-rc.1", "1.2.3-rc.0 - 2.0.0")
        self.assertNotSat("1.2.4-rc.1", "1.2.3 - 2.0.0")

    def test_generated_bounds_do_not_enable_prereleases(self):
        # "<1.3.0-0" is generated from the partial "1.2", so it grants nothing.
        self.assertNotSat("1.2.3-beta", "1.2")
        self.assertNotSat("1.2.3-beta", "<1.3")

    def test_wildcard_comparators_do_not_enable_prereleases(self):
        self.assertNotSat("1.2.3-beta", "1.x")
        self.assertNotSat("1.2.3-beta", "1.2.x")


class MaxSatisfyingTests(unittest.TestCase):
    VERSIONS = ["1.2.3", "1.10.0", "2.0.0", "1.2.4-beta", "junk", "1.5.0", "0.1.0"]

    def test_returns_highest_match_as_given(self):
        self.assertEqual(max_satisfying(self.VERSIONS, "^1.2.3"), "1.10.0")
        self.assertEqual(max_satisfying(self.VERSIONS, ">=2"), "2.0.0")

    def test_no_match_returns_none(self):
        self.assertIsNone(max_satisfying(self.VERSIONS, ">3"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_invalid_versions_skipped(self):
        self.assertEqual(max_satisfying(["x", "v9.9.9", "1.0.0"], "*"), "1.0.0")

    def test_build_preserved_in_output(self):
        self.assertEqual(max_satisfying(["1.0.0+a", "0.5.0"], "1"), "1.0.0+a")

    def test_prerelease_rules_apply(self):
        self.assertIsNone(max_satisfying(["1.2.4-beta"], ">1.2.3"))
        self.assertEqual(max_satisfying(["1.2.4-beta", "1.2.3"], ">1.2.3 || 1.2.3"), "1.2.3")

    def test_invalid_range_raises(self):
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "1.2-beta")


if __name__ == "__main__":
    unittest.main()
