import unittest

from semver import max_satisfying, sort_versions


class MaxSatisfyingTests(unittest.TestCase):
    def test_picks_highest_matching_and_returns_text_as_given(self):
        self.assertEqual(
            max_satisfying(["1.2.0", "1.9.1", "2.0.0", "1.10.0"], "^1.2.0"), "1.10.0"
        )

    def test_returns_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(["1.0.0", "1.1.0"], ">=2"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_skips_invalid_strings(self):
        self.assertEqual(max_satisfying(["v9.0.0", "1.0", "1.0.1", " 2.0.0"], "*"), "1.0.1")

    def test_prerelease_rule_applies(self):
        self.assertEqual(
            max_satisfying(["1.2.4-beta", "1.2.3"], ">1.2.3"), None
        )
        self.assertEqual(
            max_satisfying(["1.2.3-beta.1", "1.2.3-beta.2"], ">1.2.3-beta.1"), "1.2.3-beta.2"
        )

    def test_equal_precedence_returns_first_seen(self):
        self.assertEqual(max_satisfying(["1.0.0+b", "1.0.0+a"], "1.0.0"), "1.0.0+b")

    def test_invalid_range_raises_even_without_versions(self):
        with self.assertRaises(ValueError):
            max_satisfying([], "1.2-beta")
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "^1.2")

    def test_bare_string_is_rejected_not_iterated(self):
        for bad in ["1.2.3", b"1.2.3", None, 5]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    max_satisfying(bad, "*")
                with self.assertRaises(ValueError):
                    sort_versions(bad)

    def test_accepts_any_iterable(self):
        self.assertEqual(max_satisfying((v for v in ["1.0.0", "1.5.0"]), "<2"), "1.5.0")


class SortVersionsTests(unittest.TestCase):
    def test_sorts_by_precedence(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "1.0.0-beta.11", "1.0.0-beta.2", "0.9.9"]),
            ["0.9.9", "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0"],
        )

    def test_build_metadata_keeps_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0", "1.0.0+a"]),
            ["1.0.0+b", "1.0.0", "1.0.0+a"],
        )

    def test_empty(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_raises(self):
        for bad in [["1.0"], ["1.0.0", "01.0.0"], [None]]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    sort_versions(bad)


if __name__ == "__main__":
    unittest.main()
