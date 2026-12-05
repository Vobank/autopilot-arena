import unittest

from semver import Version, max_satisfying, satisfies, sort_versions


class ParseTests(unittest.TestCase):
    def test_valid(self):
        v = Version.parse("1.2.3-alpha.1.x-y+build.007")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y"))
        self.assertEqual(v.build, ("build", "007"))
        self.assertEqual(str(v), "1.2.3-alpha.1.x-y+build.007")
        self.assertEqual(Version.parse("0.0.0").prerelease, ())

    def test_invalid(self):
        for s in ["", "1", "1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03", "v1.2.3", " 1.2.3",
                  "1.2.3 ", "1.2.3\n", "1.2.3-", "1.2.3+", "1.2.3-01", "1.2.3-a..b", "1.2.3-a_b",
                  "1.2.3+a..b", "-1.2.3", "1.2.3-+b", "١.2.3"]:
            with self.subTest(s=s):
                with self.assertRaises(ValueError):
                    Version.parse(s)

    def test_zero_prefixed_alnum_prerelease_ok(self):
        self.assertEqual(Version.parse("1.0.0-0a").prerelease, ("0a",))
        self.assertEqual(Version.parse("1.0.0-0").prerelease, (0,))


class OrderTests(unittest.TestCase):
    def test_spec_chain(self):
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2",
                 "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "2.0.0", "10.0.0"]
        vs = [Version.parse(s) for s in chain]
        for i, a in enumerate(vs):
            for j, b in enumerate(vs):
                self.assertEqual(a < b, i < j)
                self.assertEqual(a <= b, i <= j)
                self.assertEqual(a > b, i > j)
                self.assertEqual(a >= b, i >= j)
                self.assertEqual(a == b, i == j)
                self.assertEqual(a != b, i != j)

    def test_build_ignored(self):
        a, b = Version.parse("1.0.0+a"), Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b}), 1)

    def test_ascii_order(self):
        self.assertLess(Version.parse("1.0.0-B"), Version.parse("1.0.0-a"))

    def test_foreign_type(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")


class SatisfiesTests(unittest.TestCase):
    CASES = [
        ("1.2.3", "", True), ("1.2.3", "  ", True), ("1.2.3", "*", True), ("1.2.3", "x || 1", True),
        ("1.2.3", "1.2.3", True), ("1.2.3", "=1.2.3", True), ("1.2.4", "=1.2.3", False),
        ("1.2.9", "1.2", True), ("1.3.0", "1.2", False), ("1.9.9", "1", True), ("2.0.0", "1", False),
        ("1.2.9", "1.2.x", True), ("1.2.9", "1.2.*", True), ("1.5.0", "1.X", True), ("2.0.0", "1.x", False),
        ("1.2.0", ">=1.2", True), ("1.1.9", ">=1.2", False),
        ("1.2.9", ">1.2", False), ("1.3.0", ">1.2", True), ("1.9.9", ">1", False), ("2.0.0", ">1", True),
        ("1.1.9", "<1.2", True), ("1.2.0", "<1.2", False),
        ("1.2.9", "<=1.2", True), ("1.3.0", "<=1.2", False), ("1.9.0", "<=1", True), ("2.0.0", "<=1", False),
        ("0.0.0", "<*", False), ("1.0.0", ">*", False), ("1.0.0", ">=*", True), ("1.0.0", "<=*", True),
        ("1.9.9", "^1.2.3", True), ("2.0.0", "^1.2.3", False), ("1.2.2", "^1.2.3", False),
        ("0.2.9", "^0.2.3", True), ("0.3.0", "^0.2.3", False), ("0.0.3", "^0.0.3", True),
        ("0.0.4", "^0.0.3", False),
        ("1.2.9", "~1.2.3", True), ("1.3.0", "~1.2.3", False),
        ("1.2.3", "1.2.3 - 2", True), ("2.9.9", "1.2.3 - 2", True), ("3.0.0", "1.2.3 - 2", False),
        ("2.3.9", "1.2.3 - 2.3", True), ("2.4.0", "1.2.3 - 2.3", False),
        ("1.2.0", "1.2 - 2.3.4", True), ("1.1.9", "1.2 - 2.3.4", False), ("2.3.5", "1.2 - 2.3.4", False),
        ("1.5.0", ">=1.2.0 <2.0.0", True), ("2.5.0", ">=1.2.0 <2.0.0 || >=3", False),
        ("3.5.0", "<1 || >=3", True),
        # prereleases
        ("1.2.4-beta", ">1.2.3", False), ("1.2.3-beta.2", ">1.2.3-beta.1", True),
        ("3.4.5-alpha.9", ">1.2.3-alpha.3", False), ("1.2.3-beta.2", "^1.2.3-beta.1", True),
        ("1.2.4-beta", "^1.2.3-beta.2", False), ("1.2.3-beta.1", "^1.2.3-beta.2", False),
        ("1.2.3-beta", "*", False), ("2.0.0-0", "^1.2.3", False), ("1.0.0-rc", "1.0.0-rc", True),
        ("1.2.3-b", ">=1.2.3-a <2", True), ("1.2.3-b", ">=1.2.3-a || <1", True),
        ("2.0.0-b", "1.2.3-a - 2.0.0-c", True), ("1.5.0-b", "1.2.3-a - 2.0.0-c", False),
        ("1.0.0+build", "1.0.0", True),
        ("1.2.3", "1.2.3+b", True), ("1.0.0", "1.*.*", True), ("1.2.3", "x.x.x", True),
        ("1.5.0", "1.x - 2", True), ("1.5.0", "1.2.3 - 2.x", True), ("2.0.0-a", "<=2.0.0-b", True),
    ]

    def test_cases(self):
        for version, rng, expected in self.CASES:
            with self.subTest(version=version, range=rng):
                self.assertIs(satisfies(version, rng), expected)

    def test_version_object(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))

    def test_invalid_range(self):
        for r in ["1.2-beta", "1.x.3", "^1.2", "~1", "^x", "> 1", ">= 1.2.3", "1.2.3 -2", "1.2.3 - 2 - 3",
                  "1.2.3 - 2 <3", "-", "a", "1.2.3.4", ">=", "==1", "^^1.2.3", "1.2.3+b.1.", "01.2", "||| 1",
                  ">=1 - 2", "1.2.x-beta"]:
            with self.subTest(r=r):
                with self.assertRaises(ValueError):
                    satisfies("1.2.3", r)

    def test_invalid_version(self):
        with self.assertRaises(ValueError):
            satisfies("1.2", "*")

    def test_invalid_range_in_later_set(self):
        with self.assertRaises(ValueError):
            satisfies("9.9.9", "* || ^1")


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.2.3", "bogus", "1.10.0", "1.9.0", "2.0.0", "1.11.0-beta", "1.5.0+x"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.10.0")
        self.assertEqual(max_satisfying(vs, ">=1.0.0-0 <2"), "1.10.0")
        self.assertEqual(max_satisfying(vs, "1.5"), "1.5.0+x")
        self.assertIsNone(max_satisfying(vs, ">5"))
        self.assertIsNone(max_satisfying([], "*"))
        with self.assertRaises(ValueError):
            max_satisfying(vs, "^1.2")

    def test_sort_versions(self):
        self.assertEqual(sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0", "1.0.0-alpha"]),
                         ["0.9.0", "1.0.0-alpha", "1.0.0-rc.1", "1.0.0"])
        self.assertEqual(sort_versions(["1.0.0+b", "1.0.0+a", "0.1.0"]), ["0.1.0", "1.0.0+b", "1.0.0+a"])
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])


if __name__ == "__main__":
    unittest.main()
