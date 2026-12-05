import unittest

from semver import Version, max_satisfying, satisfies, sort_versions


class ParseTests(unittest.TestCase):
    def test_valid_round_trip(self):
        for s in ["0.0.0", "1.2.3", "1.2.3-alpha.1", "1.2.3+build.01", "1.0.0-0.3.7+a-b",
                  "1.0.0-x-y-z.--", "1.0.0-0A.is.legal"]:
            self.assertEqual(str(Version.parse(s)), s)

    def test_attributes(self):
        v = Version.parse("1.2.3-alpha.10.x+001.b")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 10, "x"))
        self.assertEqual(v.build, ("001", "b"))

    def test_invalid(self):
        for s in ["", "1", "1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03", "v1.2.3", " 1.2.3",
                  "1.2.3 ", "1.2.3\n", "1.2.3-", "1.2.3+", "1.2.3-01", "1.2.3-a..b", "1.2.3-a_b",
                  "1.2.3+a..b", "1.2.3-+x", "-1.2.3", "1.2.3-a+", "١.٢.٣", "1.2.3-é"]:
            with self.assertRaises(ValueError, msg=s):
                Version.parse(s)

    def test_non_string(self):
        with self.assertRaises(ValueError):
            Version.parse(None)


class OrderTests(unittest.TestCase):
    def test_spec_example_chain(self):
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                 "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "2.0.0", "2.1.0", "2.1.1"]
        vs = [Version.parse(s) for s in chain]
        for a, b in zip(vs, vs[1:]):
            self.assertTrue(a < b and a <= b and b > a and b >= a and a != b)

    def test_numeric_not_lexical(self):
        self.assertLess(Version.parse("1.9.0"), Version.parse("1.10.0"))
        self.assertLess(Version.parse("1.0.0-9"), Version.parse("1.0.0-10"))

    def test_build_ignored(self):
        a, b = Version.parse("1.0.0+a"), Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertTrue(a <= b and a >= b and not a < b and not a > b)
        self.assertEqual(len({a, b, Version.parse("1.0.0")}), 1)

    def test_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "2.0.0"


class SatisfiesTests(unittest.TestCase):
    CASES = [
        # (range, version, expected)
        ("", "1.2.3", True), ("  ", "0.0.0", True), ("*", "5.0.0", True), ("x", "1.0.0", True),
        ("1.2.3 || ", "9.9.9", True), (">=1.0.0 || ", "0.1.0", True),
        ("1.2", "1.2.9", True), ("1.2", "1.3.0", False), ("1.2.x", "1.2.0", True),
        ("1", "1.9.9", True), ("1", "2.0.0", False), ("1.x", "1.0.0", True), ("1.X.*", "1.5.0", True),
        ("=1.2.3", "1.2.3+b", True), ("=1.2.3", "1.2.4", False), ("1.2.3", "1.2.3", True),
        (">1.2", "1.2.9", False), (">1.2", "1.3.0", True), (">1", "1.9.9", False), (">1", "2.0.0", True),
        (">=1.2", "1.2.0", True), (">=1.2", "1.1.9", False),
        ("<1.2", "1.1.9", True), ("<1.2", "1.2.0", False), ("<=1.2", "1.2.9", True),
        ("<=1.2", "1.3.0", False), ("<=1", "1.9.9", True), ("<=1", "2.0.0", False),
        ("<*", "1.0.0", False), (">*", "1.0.0", False), (">=*", "0.0.1", True), ("<=*", "9.0.0", True),
        ("<1.2.3", "1.2.2", True), ("<1.2.3", "1.2.3", False),
        (">1.2.3 <1.2.6", "1.2.4", True), (">1.2.3 <1.2.6", "1.2.6", False),
        ("^1.2.3", "1.9.9", True), ("^1.2.3", "2.0.0", False), ("^1.2.3", "1.2.2", False),
        ("^0.2.3", "0.2.9", True), ("^0.2.3", "0.3.0", False),
        ("^0.0.3", "0.0.3", True), ("^0.0.3", "0.0.4", False),
        ("~1.2.3", "1.2.9", True), ("~1.2.3", "1.3.0", False), ("~0.2.3", "0.2.5", True),
        ("1.2.3 - 2.3.4", "2.3.4", True), ("1.2.3 - 2.3.4", "2.3.5", False),
        ("1.2 - 2.3.4", "1.2.0", True), ("1.2.3 - 2.3", "2.3.9", True), ("1.2.3 - 2.3", "2.4.0", False),
        ("1.2.3 - 2", "2.9.9", True), ("1.2.3 - 2", "3.0.0", False), ("* - 2", "0.1.0", True),
        ("1.0.0 || 2.0.0", "2.0.0", True), ("1.0.0 || 2.0.0", "3.0.0", False),
        ("1.2.3 - 2.0.0 || ^5.0.0", "5.1.0", True),
        # prereleases
        ("^1.2.3-beta.2", "1.2.3-beta.2", True), ("^1.2.3-beta.2", "1.2.3-beta.3", True),
        ("^1.2.3-beta.2", "1.2.3-beta.1", False), ("^1.2.3-beta.2", "1.3.0-beta.1", False),
        ("^1.2.3-beta.2", "1.2.4", True),
        (">1.2.3", "1.2.4-beta", False), (">1.2.3-beta.1", "1.2.3-beta.2", True),
        (">1.2.3-alpha.3", "3.4.5-alpha.9", False), (">1.2.3-alpha.3", "3.4.5", True),
        ("*", "1.0.0-beta", False), ("", "1.0.0-beta", False), ("1.x", "1.2.3-rc.1", False),
        (">=1.2.3-a <1.2.3-c || >5", "1.2.3-b", True),
        (">=1.2.3-a <2.0.0", "1.2.4-b", False),
        ("1.2.3-a - 1.2.3-c", "1.2.3-b", True), ("1.2.3 - 1.2.5-c", "1.2.5-b", True),
        ("1.2.3 - 1.2.5-c", "1.2.4-b", False),
        ("=1.2.3-beta", "1.2.3-beta", True), ("<1.2.3-beta", "1.2.3-alpha", True),
        ("<2.0.0", "2.0.0-alpha", False), ("<2.0.0-5", "2.0.0-1", True),
        # tag is per set
        (">=1.0.0-a <2.0.0 || >=3.0.0", "1.0.1-b", False),
    ]

    def test_cases(self):
        for rng, ver, expected in self.CASES:
            with self.subTest(range=rng, version=ver):
                self.assertIs(satisfies(ver, rng), expected)
                self.assertIs(satisfies(Version.parse(ver), rng), expected)

    def test_invalid_ranges(self):
        for rng in ["1.2-beta", "1.x.3", "x.2", "1.2.3.4", "> 1.2.3", ">= 1", "^1.2", "~1", "^x",
                    "1.2.3 -2.0.0", "1.2.3- 2.0.0", "1.2.3 - 2.0.0 3.0.0", "- 1.0.0", "1.0.0 -",
                    "1.2.3 - ", "1.2.3 - 2.0.0 - 3.0.0", "<", "=>1.0.0", "1.2.3 ||| 2", "v1.2.3",
                    "01.2.3", "1.2+b", "^1.2.3 || foo", ">=1.0.0 foo", "~1.2.x", ">=1.2.3 - 2.0.0",
                    "1.2.3 - >2.0.0", "1.2.3 - 2.0.0 || 1.x.3"]:
            with self.subTest(range=rng):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", rng)

    def test_invalid_range_raises_even_if_earlier_set_matches(self):
        with self.assertRaises(ValueError):
            satisfies("1.2.3", "* || 1.x.3")

    def test_invalid_version(self):
        for v in ["", "1.2", "v1.2.3", " 1.2.3"]:
            with self.assertRaises(ValueError):
                satisfies(v, "*")

    def test_build_allowed_on_full(self):
        self.assertTrue(satisfies("1.2.3", "1.2.3+build"))


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "1.5.0", "garbage", "2.0.0", "1.9.9", "v1.7.0", "1.6.0-beta"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.9.9")
        self.assertEqual(max_satisfying(vs, "*"), "2.0.0")
        self.assertIsNone(max_satisfying(vs, ">=3"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertEqual(max_satisfying(["1.0.0+b", "1.0.0+a"], "1"), "1.0.0+b")
        self.assertEqual(max_satisfying(["1.2.3-beta.2", "1.2.3-beta.1"], ">=1.2.3-beta.1"),
                         "1.2.3-beta.2")

    def test_max_satisfying_invalid_range(self):
        with self.assertRaises(ValueError):
            max_satisfying([], "1.x.3")

    def test_sort_versions(self):
        vs = ["1.0.0", "1.0.0-rc.1", "0.9.0", "1.0.0-alpha", "10.0.0", "2.0.0"]
        self.assertEqual(sort_versions(vs), ["0.9.0", "1.0.0-alpha", "1.0.0-rc.1", "1.0.0",
                                             "2.0.0", "10.0.0"])
        self.assertEqual(sort_versions(["1.0.0+b", "1.0.0+a", "0.1.0", "1.0.0+c"]),
                         ["0.1.0", "1.0.0+b", "1.0.0+a", "1.0.0+c"])
        self.assertEqual(sort_versions([]), [])

    def test_sort_invalid(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "nope"])


if __name__ == "__main__":
    unittest.main()
