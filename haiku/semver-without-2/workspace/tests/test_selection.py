import unittest

from semver import max_satisfying, sort_versions


class MaxSatisfyingTests(unittest.TestCase):
    VERSIONS = ["1.0.0", "1.2.0", "1.2.3", "1.3.0", "2.0.0", "2.0.1-beta"]

    def test_highest_match_returned_as_given(self):
        self.assertEqual(max_satisfying(self.VERSIONS, "^1.2.0"), "1.3.0")
        self.assertEqual(max_satisfying(self.VERSIONS, "1.2"), "1.2.3")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(self.VERSIONS, ">=3"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_invalid_versions_skipped(self):
        self.assertEqual(max_satisfying(["junk", "1.0.0", "v9.9.9", "1.0"], "*"), "1.0.0")

    def test_prerelease_rules_apply(self):
        self.assertEqual(max_satisfying(["2.0.1-beta", "2.0.0"], ">=2.0.0-beta"), "2.0.0")
        self.assertEqual(max_satisfying(["2.0.1-beta", "2.0.0"], ">=2.0.0-alpha <2.0.1-beta"), "2.0.0")
        self.assertEqual(max_satisfying(["2.0.1-beta", "2.0.0"], ">=2.0.0-alpha <=2.0.1-beta"), "2.0.1-beta")

    def test_build_ties_return_first(self):
        self.assertEqual(max_satisfying(["1.0.0+b", "1.0.0+a"], "1"), "1.0.0+b")

    def test_invalid_range_raises_even_without_versions(self):
        with self.assertRaises(ValueError):
            max_satisfying([], "1.2-beta")

    def test_accepts_any_iterable(self):
        self.assertEqual(max_satisfying(iter(["1.0.0", "1.1.0"]), "1"), "1.1.0")


class SortVersionsTests(unittest.TestCase):
    def test_sorts_by_precedence(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "2.0.0", "1.0.0-beta", "1.0.0-alpha.10", "1.0.0-alpha.9"]),
            ["1.0.0-alpha.9", "1.0.0-alpha.10", "1.0.0-beta", "1.0.0-rc.1", "1.0.0", "2.0.0"],
        )

    def test_stable_for_equal_precedence(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "2.0.0", "1.0.0+a", "1.0.0"]),
            ["1.0.0+b", "1.0.0+a", "1.0.0", "2.0.0"],
        )

    def test_empty(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "1.0"])


if __name__ == "__main__":
    unittest.main()
