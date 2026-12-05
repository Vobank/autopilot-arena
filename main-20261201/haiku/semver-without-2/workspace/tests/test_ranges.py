import unittest

from semver import Version, max_satisfying, satisfies


class SatisfiesTests(unittest.TestCase):
    def check(self, cases):
        for version, range_, expected in cases:
            with self.subTest(version=version, range=range_):
                self.assertEqual(satisfies(version, range_), expected)

    def test_full_comparators(self):
        self.check([
            ("1.2.3", "1.2.3", True),
            ("1.2.4", "1.2.3", False),
            ("1.2.3", "=1.2.3", True),
            ("1.2.4", ">1.2.3", True),
            ("1.2.3", ">1.2.3", False),
            ("1.2.3", ">=1.2.3", True),
            ("1.2.2", "<1.2.3", True),
            ("1.2.3", "<=1.2.3", True),
            ("1.2.3", "<1.2.3", False),
            ("1.2.3+build.9", "1.2.3", True),
            ("1.2.3", "1.2.3+other", True),
        ])

    def test_empty_and_any(self):
        self.check([
            ("1.0.0", "", True),
            ("1.0.0", "   ", True),
            ("1.0.0", "*", True),
            ("1.0.0", "x", True),
            ("1.0.0", "X", True),
            ("1.0.0", ">=*", True),
            ("1.0.0", "<=*", True),
            ("1.0.0", "=*", True),
            ("1.0.0", "<*", False),
            ("1.0.0", ">*", False),
            ("1.0.0", "1.0.0 ||", True),
        ])

    def test_partial_versions(self):
        self.check([
            ("1.2.0", "1.2", True),
            ("1.2.9", "1.2", True),
            ("1.3.0", "1.2", False),
            ("1.1.9", "1.2", False),
            ("1.9.9", "1", True),
            ("2.0.0", "1", False),
            ("0.9.9", "1", False),
            ("1.0.0", "1.x", True),
            ("1.9.0", "1.x", True),
            ("2.0.0", "1.x", False),
            ("1.2.9", "1.2.*", True),
            ("1.3.0", "1.2.*", False),
        ])

    def test_partial_with_operators(self):
        self.check([
            ("1.2.0", ">=1.2", True),
            ("1.1.9", ">=1.2", False),
            ("1.2.9", ">1.2", False),
            ("1.3.0", ">1.2", True),
            ("1.9.9", ">1", False),
            ("2.0.0", ">1", True),
            ("1.1.9", "<1.2", True),
            ("1.2.0", "<1.2", False),
            ("1.2.0-alpha", "<1.2", False),
            ("1.2.9", "<=1.2", True),
            ("1.3.0", "<=1.2", False),
            ("1.9.0", "<=1", True),
            ("2.0.0", "<=1", False),
            ("1.2.0", "=1.2", True),
            ("1.3.0", "=1.2", False),
        ])

    def test_caret(self):
        self.check([
            ("1.2.3", "^1.2.3", True),
            ("1.9.9", "^1.2.3", True),
            ("2.0.0", "^1.2.3", False),
            ("1.2.2", "^1.2.3", False),
            ("0.2.9", "^0.2.3", True),
            ("0.3.0", "^0.2.3", False),
            ("0.0.3", "^0.0.3", True),
            ("0.0.4", "^0.0.3", False),
        ])

    def test_tilde(self):
        self.check([
            ("1.2.3", "~1.2.3", True),
            ("1.2.9", "~1.2.3", True),
            ("1.3.0", "~1.2.3", False),
            ("1.2.2", "~1.2.3", False),
        ])

    def test_hyphen(self):
        self.check([
            ("1.2.3", "1.2.3 - 2.3", True),
            ("1.5.0", "1.2.3 - 2.3", True),
            ("2.3.9", "1.2.3 - 2.3", True),
            ("2.4.0", "1.2.3 - 2.3", False),
            ("1.2.2", "1.2.3 - 2.3", False),
            ("2.9.9", "1.2.3 - 2", True),
            ("3.0.0", "1.2.3 - 2", False),
            ("1.2.0", "1.2 - 2.3.4", True),
            ("2.3.4", "1.2 - 2.3.4", True),
            ("2.3.5", "1.2 - 2.3.4", False),
        ])

    def test_or_and_combinations(self):
        self.check([
            ("1.5.0", "1.2.3 || 1.5.x", True),
            ("2.0.0", "1 || 3", False),
            ("3.1.0", "1 || 3", True),
            ("1.5.0", ">=1.2.3 <2.0.0", True),
            ("2.0.0", ">=1.2.3 <2.0.0", False),
            ("1.2.3", ">=1.2.3 <2.0.0 || >=5", True),
            ("4.0.0", ">=1.2.3 <2.0.0 || >=5", False),
        ])

    def test_prerelease_requires_matching_anchor(self):
        self.check([
            ("1.2.4-beta", ">1.2.3", False),
            ("1.2.3-beta.2", ">1.2.3-beta.1", True),
            ("1.2.3-beta.1", ">1.2.3-beta.1", False),
            ("3.4.5-alpha.9", ">1.2.3-alpha.3", False),
            ("1.2.3-beta.2", "^1.2.3-beta.2", True),
            ("1.2.3-beta.3", "^1.2.3-beta.2", True),
            ("1.2.3-beta.1", "^1.2.3-beta.2", False),
            ("1.2.3-rc.1", "^1.2.3-beta.1 || ^2.0.0", True),
            ("1.2.3-beta.2", "1.2.3-beta.1 - 1.2.3-beta.3", True),
            ("1.2.3-beta.2", ">=1.0.0 <2.0.0", False),
            ("1.0.0-beta", "*", False),
            ("1.5.0-beta", "1.x", False),
            ("1.5.0-beta", "<1.5.0-0", False),
            ("2.0.0-beta", "^1.2.3", False),
        ])

    def test_prerelease_below_bound_without_anchor_is_rejected(self):
        self.check([
            ("2.0.0-beta", "<2.0.0", False),
            ("2.0.0-beta", "<2", False),
            ("2.0.0-beta", "<2.0.0-rc.1", True),
            ("2.0.0-rc.2", "<2.0.0-rc.1", False),
        ])

    def test_version_objects_are_accepted(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))
        self.assertFalse(satisfies(Version.parse("2.0.0"), "^1.0.0"))

    def test_invalid_versions_raise(self):
        for version in ["1.2", "v1.2.3", "", "1.2.3-", "x"]:
            with self.subTest(version=version):
                with self.assertRaises(ValueError):
                    satisfies(version, "*")

    def test_invalid_ranges_raise(self):
        for range_ in [
            "1.2-beta",
            "1.x.3",
            "1.x-beta",
            ">= 1.2.3",
            "=>1.2",
            "<>1",
            "v1.2.3",
            "01.2.3",
            "1.02",
            "1.2.3.4",
            "1.2.x.3",
            ">=1.2.x.3",
            "*1",
            "1..2",
            "x.1",
            "^1.2",
            "^1.x",
            "^*",
            "~1",
            "~1.2-beta",
            "1.2.3 -2.3",
            "1.2.3- 2.3",
            "1.2.3 -",
            "1.2.3 - 2.3 - 4",
            "1.2.3 - 2.3 <4",
            "1.2.3 ||| 2",
            "1.2.3 || junk",
        ]:
            with self.subTest(range=range_):
                with self.assertRaises(ValueError):
                    satisfies("1.0.0", range_)


class MaxSatisfyingTests(unittest.TestCase):
    VERSIONS = ["1.0.0", "1.2.0", "1.10.0", "2.0.0-beta", "junk", "1.5.0+b"]

    def test_picks_highest_matching(self):
        self.assertEqual(max_satisfying(self.VERSIONS, "1.x"), "1.10.0")
        self.assertEqual(max_satisfying(self.VERSIONS, "1.2"), "1.2.0")

    def test_prerelease_only_matches_with_anchor(self):
        self.assertEqual(max_satisfying(self.VERSIONS, "*"), "1.10.0")
        self.assertEqual(max_satisfying(self.VERSIONS, "^2.0.0-alpha"), "2.0.0-beta")

    def test_returns_none_when_nothing_matches(self):
        self.assertIsNone(max_satisfying(self.VERSIONS, ">3"))
        self.assertIsNone(max_satisfying([], "*"))

    def test_invalid_strings_are_skipped(self):
        self.assertEqual(max_satisfying(["1.0", "x", "1.0.1"], "*"), "1.0.1")

    def test_returns_input_text_exactly(self):
        self.assertEqual(max_satisfying(["1.5.0+a", "1.5.0+b"], "1.5"), "1.5.0+a")

    def test_invalid_range_raises_even_without_versions(self):
        with self.assertRaises(ValueError):
            max_satisfying([], "1.x.3")
        with self.assertRaises(ValueError):
            max_satisfying(["1.0.0"], "^1.2")


if __name__ == "__main__":
    unittest.main()
