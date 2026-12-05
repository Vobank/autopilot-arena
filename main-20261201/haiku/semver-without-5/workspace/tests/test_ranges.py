import unittest

from semver import Version, max_satisfying, satisfies


def matches(version, range_text):
    return satisfies(version, range_text)


class SatisfiesCases(unittest.TestCase):
    def assertMatch(self, range_text, versions, expected):
        for version in versions:
            with self.subTest(range=range_text, version=version):
                self.assertEqual(matches(version, range_text), expected)

    def test_exact_and_explicit_equals(self):
        self.assertMatch("1.2.3", ["1.2.3", "1.2.3+build"], True)
        self.assertMatch("=1.2.3", ["1.2.3"], True)
        self.assertMatch("1.2.3", ["1.2.4", "1.2.2"], False)

    def test_comparison_operators(self):
        self.assertMatch(">1.2.3", ["1.2.4", "2.0.0"], True)
        self.assertMatch(">1.2.3", ["1.2.3", "1.2.2"], False)
        self.assertMatch(">=1.2.3", ["1.2.3"], True)
        self.assertMatch("<1.2.3", ["1.2.2"], True)
        self.assertMatch("<1.2.3", ["1.2.3"], False)
        self.assertMatch("<=1.2.3", ["1.2.3"], True)
        self.assertMatch("<=1.2.3", ["1.2.4"], False)

    def test_partial_without_operator(self):
        self.assertMatch("1.2", ["1.2.0", "1.2.9"], True)
        self.assertMatch("1.2", ["1.1.9", "1.3.0", "1.3.0-0"], False)
        self.assertMatch("1", ["1.0.0", "1.9.9"], True)
        self.assertMatch("1", ["0.9.9", "2.0.0-0", "2.0.0"], False)

    def test_wildcards(self):
        self.assertMatch("1.x", ["1.0.0", "1.9.9"], True)
        self.assertMatch("1.X", ["2.0.0"], False)
        self.assertMatch("1.2.*", ["1.2.0", "1.2.9"], True)
        self.assertMatch("1.2.x", ["1.3.0"], False)
        self.assertMatch("*", ["0.0.1", "99.0.0"], True)
        self.assertMatch("x", ["1.0.0"], True)
        self.assertMatch("X", ["1.0.0"], True)

    def test_partial_with_operators(self):
        self.assertMatch(">=1.2", ["1.2.0", "5.0.0"], True)
        self.assertMatch(">=1.2", ["1.1.9"], False)
        self.assertMatch(">1.2", ["1.3.0", "1.9.9"], True)
        self.assertMatch(">1.2", ["1.2.9"], False)
        self.assertMatch(">1", ["2.0.0"], True)
        self.assertMatch(">1", ["1.9.9"], False)
        self.assertMatch("<1.2", ["1.1.9"], True)
        self.assertMatch("<1.2", ["1.2.0", "1.2.0-0"], False)
        self.assertMatch("<=1.2", ["1.2.9"], True)
        self.assertMatch("<=1.2", ["1.3.0", "1.3.0-0"], False)
        self.assertMatch("<=1", ["1.9.9"], True)
        self.assertMatch("<=1", ["2.0.0-0", "2.0.0"], False)

    def test_wildcards_with_operators(self):
        self.assertMatch("<*", ["0.0.0", "1.0.0", "0.0.0-0"], False)
        self.assertMatch(">*", ["0.0.0", "1.0.0", "99.0.0"], False)
        self.assertMatch(">=*", ["0.0.1", "1.0.0"], True)
        self.assertMatch("<=*", ["0.0.1", "1.0.0"], True)
        self.assertMatch("=*", ["3.4.5"], True)
        self.assertMatch(">=x", ["3.4.5"], True)
        self.assertMatch("<x", ["3.4.5"], False)

    def test_caret(self):
        self.assertMatch("^1.2.3", ["1.2.3", "1.9.0"], True)
        self.assertMatch("^1.2.3", ["1.2.2", "2.0.0", "2.0.0-0"], False)
        self.assertMatch("^0.2.3", ["0.2.3", "0.2.9"], True)
        self.assertMatch("^0.2.3", ["0.2.2", "0.3.0", "0.3.0-0"], False)
        self.assertMatch("^0.0.3", ["0.0.3"], True)
        self.assertMatch("^0.0.3", ["0.0.2", "0.0.4", "0.0.4-0"], False)

    def test_caret_keeps_prerelease_on_lower_bound(self):
        self.assertMatch("^1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.3", "1.2.3", "1.9.0"], True)
        self.assertMatch("^1.2.3-beta.2", ["1.2.3-beta.1", "2.0.0"], False)

    def test_tilde(self):
        self.assertMatch("~1.2.3", ["1.2.3", "1.2.9"], True)
        self.assertMatch("~1.2.3", ["1.2.2", "1.3.0", "1.3.0-0"], False)
        self.assertMatch("~0.2.3", ["0.2.9"], True)
        self.assertMatch("~0.2.3", ["0.3.0"], False)

    def test_hyphen_ranges(self):
        self.assertMatch("1.2.3 - 2.3.4", ["1.2.3", "2.3.4"], True)
        self.assertMatch("1.2.3 - 2.3.4", ["1.2.2", "2.3.5"], False)
        self.assertMatch("1.2 - 2.3.4", ["1.2.0", "2.3.4"], True)
        self.assertMatch("1.2 - 2.3.4", ["1.1.9", "2.3.5"], False)
        self.assertMatch("1.2.3 - 2.3", ["2.3.9"], True)
        self.assertMatch("1.2.3 - 2.3", ["2.4.0", "2.4.0-0"], False)
        self.assertMatch("1.2.3 - 2", ["2.9.9"], True)
        self.assertMatch("1.2.3 - 2", ["3.0.0", "3.0.0-0"], False)

    def test_hyphen_range_must_be_whole_set(self):
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "1.0.0 - 2.0.0 <3.0.0")

    def test_and_sets(self):
        self.assertMatch(">=1.2.0 <1.5.0", ["1.2.0", "1.4.9"], True)
        self.assertMatch(">=1.2.0 <1.5.0", ["1.5.0", "1.1.9"], False)
        self.assertMatch(">=1.2.0\t<1.5.0", ["1.4.0"], True)

    def test_or_sets(self):
        self.assertMatch("1.x || >=2.5", ["1.9.0", "2.5.0", "3.0.0"], True)
        self.assertMatch("1.x || >=2.5", ["2.4.0"], False)
        self.assertMatch("^1.0.0 || ^3.0.0", ["3.1.0"], True)

    def test_empty_range_and_set_mean_any_version(self):
        self.assertMatch("", ["0.0.1", "10.0.0"], True)
        self.assertMatch("   ", ["0.0.1"], True)
        self.assertMatch("1.0.0 || ", ["5.0.0"], True)

    def test_version_objects_are_accepted(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))


class PrereleaseCases(unittest.TestCase):
    def test_prerelease_needs_anchor_with_same_core(self):
        self.assertFalse(satisfies("1.2.4-beta", ">1.2.3"))
        self.assertTrue(satisfies("1.2.3-beta.2", ">1.2.3-beta.1"))
        self.assertFalse(satisfies("3.4.5-alpha.9", ">1.2.3-alpha.3"))

    def test_prerelease_not_admitted_without_user_prerelease(self):
        self.assertFalse(satisfies("1.2.3-beta", "1.2.3"))
        self.assertFalse(satisfies("1.2.3-beta", "*"))
        self.assertFalse(satisfies("1.2.3-beta", ""))
        self.assertFalse(satisfies("2.0.0-beta", "1.x"))
        self.assertFalse(satisfies("1.2.5-beta", "1.2"))

    def test_generated_zero_bounds_do_not_admit_prereleases(self):
        self.assertFalse(satisfies("1.3.0-beta", "1.2"))
        self.assertFalse(satisfies("2.0.0-beta", "^1.2.3"))

    def test_exact_prerelease_admits_itself(self):
        self.assertTrue(satisfies("1.2.3-beta", "=1.2.3-beta"))
        self.assertTrue(satisfies("1.2.3-beta", "1.2.3-beta"))

    def test_caret_and_tilde_anchor(self):
        self.assertTrue(satisfies("1.2.3-beta", "^1.2.3-alpha"))
        self.assertFalse(satisfies("1.2.4-beta", "^1.2.3-alpha"))
        self.assertTrue(satisfies("1.2.3-beta.2", "~1.2.3-beta.1"))

    def test_hyphen_bound_anchors(self):
        self.assertTrue(satisfies("1.2.3-rc.1", "1.2.3-rc.0 - 2"))

    def test_anchor_in_one_or_set_does_not_leak_to_another(self):
        self.assertTrue(satisfies("1.2.3-beta", "1.2.3-beta || 2"))
        self.assertFalse(satisfies("1.2.3-beta", ">=1.2.3-beta <1.2.2 || >=1.0.0"))


class InvalidRangeCases(unittest.TestCase):
    def test_invalid_ranges_raise(self):
        invalid = [
            "a",
            "v1.2.3",
            "1.2-beta",
            "1.x.3",
            "1.2.3.4",
            "1..2",
            "1.2.3+",
            "^1.2",
            "^1.x",
            "^",
            "~1",
            "~1.x",
            "~",
            "> 1.2.3",
            ">= 1",
            "1.2.3 -",
            "- 1.2.3",
            "1.2.3 - 2 - 3",
            "1.2.3 - >=2",
            ">=1.2.3 - 2",
            "1.2.3 || |",
            "1.2.3 ||| 2",
            "1.2.3 -beta",
            "1.2.3 & 2",
            "*.1",
            "1.2.3-",
            "=^1.2.3",
        ]
        for range_text in invalid:
            with self.subTest(range=range_text):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", range_text)

    def test_invalid_version_raises(self):
        for version in ["1.2", "x.y.z", "", "v1.0.0", 3]:
            with self.subTest(version=version):
                with self.assertRaises(ValueError):
                    satisfies(version, "*")


class MaxSatisfyingTests(unittest.TestCase):
    def test_returns_highest_matching_string(self):
        found = ["1.2.3", "1.2.4", "1.3.0", "2.0.0", "1.9.0-beta"]
        self.assertEqual(max_satisfying(found, "^1.2.3"), "1.3.0")

    def test_returns_string_exactly_as_given(self):
        self.assertEqual(max_satisfying(["v1", "1.5.0+meta"], "1"), "1.5.0+meta")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["1.0.0", "2.0.0"], "^3.0.0"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_invalid_version_strings_are_skipped(self):
        self.assertEqual(max_satisfying(["junk", "1.0.0", "1.x", "01.0.0"], "*"), "1.0.0")

    def test_equal_precedence_returns_first(self):
        self.assertEqual(max_satisfying(["1.0.0+b", "1.0.0+a"], "1.0.0"), "1.0.0+b")

    def test_prerelease_rules_apply(self):
        self.assertEqual(max_satisfying(["1.2.3-beta", "1.2.2"], ">=1.2.0"), "1.2.2")
        self.assertEqual(max_satisfying(["1.2.3-beta", "1.2.2"], ">=1.2.3-alpha"), "1.2.3-beta")

    def test_invalid_range_raises(self):
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "1.2-beta")


if __name__ == "__main__":
    unittest.main()
