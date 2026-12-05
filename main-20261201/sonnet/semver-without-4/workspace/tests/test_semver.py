import unittest

from semver import Version, satisfies, max_satisfying, sort_versions


class VersionTests(unittest.TestCase):
    def test_parse(self):
        v = Version.parse("1.2.3-alpha.1.0-x+b.01")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "0-x"))
        self.assertEqual(v.build, ("b", "01"))
        self.assertEqual(str(v), "1.2.3-alpha.1.0-x+b.01")

    def test_invalid(self):
        for s in ["", "1", "1.2", "01.2.3", "1.2.3-", "1.2.3-01", "v1.2.3", " 1.2.3",
                  "1.2.3 ", "1.2.3\n", "1.2.3+", "1.2.3-a..b", "1.2.3.4", "1.2.-3",
                  "١.2.3"]:
            with self.assertRaises(ValueError, msg=s):
                Version.parse(s)

    def test_order(self):
        order = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                 "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1",
                 "1.10.0", "2.0.0"]
        vs = [Version.parse(s) for s in order]
        for i, a in enumerate(vs):
            for j, b in enumerate(vs):
                self.assertEqual(a < b, i < j)
                self.assertEqual(a <= b, i <= j)
                self.assertEqual(a > b, i > j)
                self.assertEqual(a >= b, i >= j)
                self.assertEqual(a == b, i == j)

    def test_build_ignored(self):
        a, b = Version.parse("1.0.0+a"), Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng!r}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng!r}")

    def test_any(self):
        for r in ["", "  ", "*", "x", "X", ">=*", "<=*", "1 || "]:
            self.check(r, yes=["0.0.0", "9.9.9"])
        self.check("<*", no=["1.0.0", "0.0.0"])
        self.check(">*", no=["1.0.0"])

    def test_partial(self):
        self.check("1.2", ["1.2.0", "1.2.9"], ["1.3.0", "1.1.9"])
        self.check("1", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.9"])
        self.check("1.x", ["1.5.0"], ["2.0.0"])
        self.check("1.2.*", ["1.2.7"], ["1.3.0"])
        self.check("=1.2.3", ["1.2.3+x"], ["1.2.4"])
        self.check(">=1.2", ["1.2.0"], ["1.1.9"])
        self.check(">1.2", ["1.3.0"], ["1.2.9"])
        self.check(">1", ["2.0.0"], ["1.9.9"])
        self.check("<1.2", ["1.1.9"], ["1.2.0"])
        self.check("<=1.2", ["1.2.9"], ["1.3.0"])
        self.check("<=1", ["1.9.9"], ["2.0.0"])
        self.check(">1.2.3 <2", ["1.2.4"], ["1.2.3", "2.0.0"])

    def test_caret_tilde(self):
        self.check("^1.2.3", ["1.2.3", "1.9.0"], ["2.0.0", "1.2.2"])
        self.check("^0.2.3", ["0.2.9"], ["0.3.0"])
        self.check("^0.0.3", ["0.0.3"], ["0.0.4"])
        self.check("~1.2.3", ["1.2.9"], ["1.3.0"])
        self.check("^1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.3", "1.5.0"],
                   ["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0-0"])

    def test_hyphen(self):
        self.check("1.2 - 2.3.4", ["1.2.0", "2.3.4"], ["1.1.9", "2.3.5"])
        self.check("1.2.3 - 2.3", ["2.3.9"], ["2.4.0"])
        self.check("1.2.3 - 2", ["2.9.9"], ["3.0.0"])

    def test_or(self):
        self.check("1.x || >=3 <4", ["1.5.0", "3.1.0"], ["2.0.0", "4.0.0"])

    def test_prerelease(self):
        self.check(">1.2.3", no=["1.2.4-beta", "1.2.3-beta"])
        self.check(">1.2.3-beta.1", ["1.2.3-beta.2", "1.2.4"], ["1.2.4-beta", "1.2.3-beta.1"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"])
        self.check("1.2.3-beta.1 || >=2", ["1.2.3-beta.1"])
        self.check("*", no=["1.0.0-beta"])

    def test_invalid_range(self):
        for r in ["1.2-beta", "1.x.3", ">= 1.2", "^1.2", "~1", "^x", "1.2.3.4", "foo",
                  "1.2.3 - ", "1 - 2 - 3", "1 - 2 3", ">=>1", "01.2.3", "1.2.3 || bad", "="]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)
        with self.assertRaises(ValueError):
            satisfies("bad", "*")

    def test_accepts_version_object(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))

    def test_max_satisfying(self):
        vs = ["1.0.0", "bad", "1.5.0+b", "2.0.0", "1.4.0"]
        self.assertEqual(max_satisfying(vs, "1.x"), "1.5.0+b")
        self.assertIsNone(max_satisfying(vs, ">5"))
        with self.assertRaises(ValueError):
            max_satisfying([], "bad")

    def test_sort(self):
        self.assertEqual(sort_versions(["1.0.0+b", "1.0.0-a", "0.1.0", "1.0.0+a"]),
                         ["0.1.0", "1.0.0-a", "1.0.0+b", "1.0.0+a"])
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])


if __name__ == "__main__":
    unittest.main()
