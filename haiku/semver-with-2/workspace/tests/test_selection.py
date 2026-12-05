import unittest

from semver import max_satisfying, sort_versions


class MaxSatisfyingTests(unittest.TestCase):
    def test_returns_highest_matching_as_given(self):
        versions = ["1.0.0", "1.2.0", "1.2.5", "2.0.0-rc.1", "1.3.0", "bogus"]
        self.assertEqual(max_satisfying(versions, ">=1.2 <2"), "1.3.0")

    def test_returns_original_text_including_build(self):
        self.assertEqual(max_satisfying(["1.2.3+b.1"], "1.2.3"), "1.2.3+b.1")

    def test_equal_precedence_first_wins(self):
        self.assertEqual(max_satisfying(["1.2.3+a", "1.2.3+b"], "1.2.3"), "1.2.3+a")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["1.0.0", "2.0.0"], "3.x"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_skips_invalid_version_strings(self):
        self.assertEqual(max_satisfying(["x", "01.0.0", "", "1.0.0"], "*"), "1.0.0")

    def test_prerelease_rule_applies(self):
        self.assertIsNone(max_satisfying(["1.2.4-beta"], ">1.2.3"))
        self.assertEqual(
            max_satisfying(["1.2.3-beta.1", "1.2.3-beta.2"], ">1.2.3-beta.1"),
            "1.2.3-beta.2",
        )

    def test_invalid_range_raises_even_without_candidates(self):
        with self.assertRaises(ValueError):
            max_satisfying([], "1.2-beta")
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "^1.2")

    def test_prerelease_is_below_release(self):
        self.assertEqual(max_satisfying(["1.0.0-rc.1", "1.0.0"], "*"), "1.0.0")


class SortVersionsTests(unittest.TestCase):
    def test_sorts_ascending_by_precedence(self):
        self.assertEqual(
            sort_versions(["2.0.0", "1.0.0", "1.0.0-rc.1", "1.0.0-alpha", "0.9.9"]),
            ["0.9.9", "1.0.0-alpha", "1.0.0-rc.1", "1.0.0", "2.0.0"],
        )

    def test_equal_precedence_keeps_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0", "1.0.0+a"]),
            ["1.0.0+b", "1.0.0", "1.0.0+a"],
        )

    def test_empty_list(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_string_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "1.0"])


if __name__ == "__main__":
    unittest.main()
