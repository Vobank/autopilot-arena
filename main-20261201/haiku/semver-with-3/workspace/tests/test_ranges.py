import unittest

from semver import Version, satisfies


def yes(range_text, *versions):
    return [(v, range_text) for v in versions]


class SatisfiesCases(unittest.TestCase):
    def check(self, cases):
        for version, range_text, expected in cases:
            with self.subTest(version=version, range=range_text):
                self.assertIs(satisfies(version, range_text), expected)

    def test_plain_comparators(self):
        self.check([
            ("1.2.3", ">=1.2.3", True),
            ("1.2.2", ">=1.2.3", False),
            ("1.2.3", ">1.2.3", False),
            ("1.2.4", ">1.2.3", True),
            ("1.2.3", "<=1.2.3", True),
            ("1.2.3", "<1.2.3", False),
            ("1.2.3", "=1.2.3", True),
            ("1.2.3", "1.2.3", True),
            ("1.2.4", "1.2.3", False),
            ("1.2.3+build", "=1.2.3+other", True),
        ])

    def test_and_or(self):
        self.check([
            ("1.5.0", ">=1.0.0 <2.0.0", True),
            ("2.0.0", ">=1.0.0 <2.0.0", False),
            ("1.5.0", "<1.0.0 || >=1.4.0", True),
            ("0.5.0", "<1.0.0 || >=1.4.0", True),
            ("1.2.0", "<1.0.0 || >=1.4.0", False),
            ("1.2.0", ">=1.0.0 <1.4.0 || >=2.0.0", True),
        ])

    def test_empty_range_and_set_mean_any(self):
        self.check([
            ("0.0.1", "", True),
            ("9.9.9", "   ", True),
            ("1.0.0", "1.0.0 ||", True),
            ("1.0.0", "|| 2.0.0", True),
        ])

    def test_partial_versions(self):
        self.check([
            ("1.2.0", "1.2", True),
            ("1.2.9", "1.2", True),
            ("1.3.0", "1.2", False),
            ("1.2.0-0", "1.2", False),
            ("1.2.0-rc", "1.2", False),
            ("1.9.9", "1", True),
            ("2.0.0", "1", False),
            ("0.9.9", "1", False),
            ("1.0.0", "1.x", True),
            ("1.2.3", "1.2.*", True),
            ("1.3.0", "1.2.X", False),
            ("5.0.0", "*", True),
            ("5.0.0", "x", True),
            ("5.0.0", "X", True),
            ("5.0.0", "=*", True),
        ])

    def test_partial_with_operators(self):
        self.check([
            ("1.2.0", ">=1.2", True),
            ("1.1.9", ">=1.2", False),
            ("1.2.0", ">1.2", False),
            ("1.3.0", ">1.2", True),
            ("2.0.0", ">1", True),
            ("1.9.9", ">1", False),
            ("1.1.9", "<1.2", True),
            ("1.2.0", "<1.2", False),
            ("1.2.0", "<=1.2", True),
            ("1.2.9", "<=1.2", True),
            ("1.3.0", "<=1.2", False),
            ("1.9.9", "<=1", True),
            ("2.0.0", "<=1", False),
            ("1.9.9", "<1", False),
            ("0.0.0", "<*", False),
            ("0.0.0", ">*", False),
            ("0.0.0", ">=*", True),
            ("0.0.0", "<=*", True),
        ])

    def test_caret(self):
        self.check([
            ("1.2.3", "^1.2.3", True),
            ("1.9.0", "^1.2.3", True),
            ("2.0.0", "^1.2.3", False),
            ("1.2.2", "^1.2.3", False),
            ("0.2.3", "^0.2.3", True),
            ("0.2.9", "^0.2.3", True),
            ("0.3.0", "^0.2.3", False),
            ("0.0.3", "^0.0.3", True),
            ("0.0.4", "^0.0.3", False),
            ("0.0.4-0", "^0.0.3", False),
        ])

    def test_caret_with_prerelease(self):
        self.check([
            ("1.2.3-beta.2", "^1.2.3-beta.2", True),
            ("1.2.3", "^1.2.3-beta.2", True),
            ("1.2.3-beta.3", "^1.2.3-beta.2", True),
            ("1.2.3-beta.1", "^1.2.3-beta.2", False),
            ("2.0.0-0", "^1.2.3-beta.2", False),
        ])

    def test_tilde(self):
        self.check([
            ("1.2.3", "~1.2.3", True),
            ("1.2.9", "~1.2.3", True),
            ("1.3.0", "~1.2.3", False),
            ("1.2.2", "~1.2.3", False),
            ("1.3.0-0", "~1.2.3", False),
        ])

    def test_hyphen(self):
        self.check([
            ("1.2.3", "1.2.3 - 2.3.4", True),
            ("2.3.4", "1.2.3 - 2.3.4", True),
            ("2.3.5", "1.2.3 - 2.3.4", False),
            ("1.2.0", "1.2 - 2.3.4", True),
            ("2.3.4", "1.2 - 2.3.4", True),
            ("2.3.9", "1.2.3 - 2.3", True),
            ("2.4.0", "1.2.3 - 2.3", False),
            ("2.4.0-0", "1.2.3 - 2.3", False),
            ("3.0.0", "1.2.3 - 2", False),
            ("2.9.9", "1.2.3 - 2", True),
            ("1.2.2", "1.2.3 - 2", False),
        ])

    def test_prerelease_rule(self):
        self.check([
            ("1.2.4-beta", ">1.2.3", False),
            ("1.2.3-beta.2", ">1.2.3-beta.1", True),
            ("3.4.5-alpha.9", ">1.2.3-alpha.3", False),
            ("1.2.3-beta.2", ">1.2.3", False),
            ("1.2.3-beta.2", "^1.2.3-beta.1", True),
            ("1.2.3-beta.2", "1.2.3-beta.1 - 1.2.3", True),
            ("1.2.3-beta.2", "^1.2.3", False),
            ("1.2.4-beta", "^1.2.3", False),
            ("1.2.4-beta", "^1.2.3 || 1.2.4-beta", True),
            ("1.2.3-0", "1.x", False),
            ("1.2.3-0", "*", False),
            ("1.2.3-0", "", True),
            ("1.0.0-beta", ">=1.0.0-alpha", True),
            ("1.0.0-beta.1", "~1.0.0-beta", True),
            ("1.0.0-beta", ">=1.0.0-alpha <=1.0.0-beta", True),
            ("1.2.3-beta", ">=1.2.3-alpha <1.2.3-zeta", True),
            ("1.2.4-beta", "1.2.3 - 1.2.4-beta", True),
            ("1.2.4-beta", "1.2.3 - 1.2.5", False),
            ("1.2.4-beta", "1.2 - 1.3", False),
        ])

    def test_accepts_version_objects(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))
        self.assertFalse(satisfies(Version.parse("2.0.0"), "^1.0.0"))

    def test_invalid_versions_raise(self):
        for version in ["1.2", "v1.2.3", "1.2.3 ", "", None]:
            with self.subTest(version=version):
                with self.assertRaises(ValueError):
                    satisfies(version, "*")

    def test_invalid_ranges_raise(self):
        bad = [
            "1.2-beta", ">=1.2-beta", "1.x.3", "1.x.3.4", "1.2.3.4", "v1.2.3",
            ">= 1.2.3", "1.2.3 >", "^1.2", "~1", "^x", "~*", "^", "~",
            "1.2 -", "- 1.2.3", "1.2.3 - 2.0.0 3.0.0", "1.2 - 2 - 3", "1.2.3 -2.3.0",
            ">=", "==1.2.3", "1..2", "01.2.3", "1.02",
        ]
        for text in bad:
            with self.subTest(range=text):
                with self.assertRaises(ValueError):
                    satisfies("1.0.0", text)

    def test_only_ascii_spaces_separate_comparators(self):
        with self.assertRaises(ValueError):
            satisfies("1.0.0", ">=1.0.0 1.0.0")
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "\xa01.0.0")
        self.assertTrue(satisfies("1.0.0", ">=1.0.0\t1.0.0 "))

    def test_range_errors_name_the_bad_comparator(self):
        for text, bad in [(">= 1.0.0", ">="), (">", ">"), ("1.0.0 1.2-beta", "1.2-beta")]:
            with self.subTest(range=text):
                with self.assertRaisesRegex(ValueError, repr(bad)):
                    satisfies("1.0.0", text)

    def test_wildcards_only_as_whole_parts(self):
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "1.2x")
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "x.2")


if __name__ == "__main__":
    unittest.main()
