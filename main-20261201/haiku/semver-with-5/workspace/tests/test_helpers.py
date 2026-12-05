import unittest

import semver
from semver import max_satisfying, sort_versions


class ExportTests(unittest.TestCase):
    def test_exports_exactly_the_public_names(self):
        self.assertEqual(
            sorted(semver.__all__),
            ["Version", "max_satisfying", "satisfies", "sort_versions"],
        )
        for name in semver.__all__:
            self.assertTrue(hasattr(semver, name))


class MaxSatisfyingTests(unittest.TestCase):
    def test_highest_matching_version_returned_as_given(self):
        self.assertEqual(
            max_satisfying(["1.0.0", "1.2.0", "2.0.0-rc.1", "1.5.0+build.7"], "^1.0.0"),
            "1.5.0+build.7",
        )

    def test_skips_invalid_strings(self):
        self.assertEqual(max_satisfying(["bad", "1.0.0", "v9.9.9", "1.1.0"], "*"), "1.1.0")

    def test_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["1.0.0", "2.0.0"], ">=3"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertIsNone(max_satisfying(["x", "y"], "*"))

    def test_prerelease_excluded_unless_asked_for(self):
        self.assertEqual(max_satisfying(["1.0.0", "1.1.0-beta"], "*"), "1.0.0")
        self.assertEqual(max_satisfying(["1.0.0", "1.1.0-beta"], ">=1.1.0-alpha"), "1.1.0-beta")

    def test_invalid_range_raises(self):
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "^1.2")

    def test_accepts_version_objects_and_returns_them_as_given(self):
        from semver import Version

        high = Version.parse("1.0.0")
        self.assertIs(max_satisfying([high, "0.5.0"], "*"), high)

    def test_bare_string_is_rejected_not_iterated(self):
        with self.assertRaises(ValueError):
            max_satisfying("1.0.0", "*")
        with self.assertRaises(ValueError):
            sort_versions("1.0.0")


class SortVersionsTests(unittest.TestCase):
    def test_sorts_ascending_by_precedence(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0", "2.0.0-alpha", "1.10.0"]),
            ["0.9.0", "1.0.0-rc.1", "1.0.0", "1.10.0", "2.0.0-alpha"],
        )

    def test_equal_precedence_keeps_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0", "1.0.0+b2", "1.0.0+b1"]),
            ["0.9.0", "1.0.0-rc.1", "1.0.0", "1.0.0+b2", "1.0.0+b1"],
        )
        self.assertEqual(sort_versions(["1.0.0+b", "1.0.0+a"]), ["1.0.0+b", "1.0.0+a"])

    def test_returns_strings_unchanged(self):
        self.assertEqual(sort_versions(["1.0.0+build.1"]), ["1.0.0+build.1"])

    def test_empty_list(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_string_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "1.0"])


if __name__ == "__main__":
    unittest.main()
