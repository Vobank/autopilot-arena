import unittest

from semver import Version, satisfies, max_satisfying, sort_versions

V = Version.parse


class VersionTests(unittest.TestCase):
    def test_parse_attributes(self):
        v = V("1.2.3-alpha.1.-x+b.01")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "-x"))
        self.assertEqual(v.build, ("b", "01"))
        self.assertEqual(str(v), "1.2.3-alpha.1.-x+b.01")

    def test_invalid(self):
        for s in ["", "1", "1.2", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ",
                  "01.2.3", "1.02.3", "1.2.03", "1.2.3-", "1.2.3+",
                  "1.2.3-01", "1.2.3-a..b", "1.2.3-a_b", "1.2.3\n", "-1.2.3"]:
            with self.assertRaises(ValueError, msg=s):
                V(s)

    def test_leading_zero_rules(self):
        V("1.2.3-0")
        V("1.2.3-0a")
        V("1.2.3+001")

    def test_ordering(self):
        order = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta",
                 "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11",
                 "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "2.0.0", "10.0.0"]
        vs = [V(s) for s in order]
        for i, a in enumerate(vs):
            for j, b in enumerate(vs):
                self.assertEqual(a < b, i < j)
                self.assertEqual(a <= b, i <= j)
                self.assertEqual(a > b, i > j)
                self.assertEqual(a >= b, i >= j)
                self.assertEqual(a == b, i == j)

    def test_build_ignored(self):
        self.assertEqual(V("1.0.0+a"), V("1.0.0+b"))
        self.assertEqual(hash(V("1.0.0+a")), hash(V("1.0.0")))
        self.assertFalse(V("1.0.0+a") < V("1.0.0+b"))


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng}")

    def test_any(self):
        self.check("", yes=["0.0.0", "9.9.9"])
        self.check("  ", yes=["1.0.0"])
        self.check("*", yes=["1.0.0"], no=["1.0.0-a"])
        self.check("1.x || ", yes=["5.0.0"])
        self.check(">=*", yes=["1.0.0"])
        self.check("<=x", yes=["1.0.0"])

    def test_nothing(self):
        self.check("<*", no=["0.0.0", "1.0.0"])
        self.check(">*", no=["1.0.0"])

    def test_partials(self):
        self.check("1.2", yes=["1.2.0", "1.2.9"], no=["1.3.0", "1.1.9"])
        self.check("=1", yes=["1.9.9"], no=["2.0.0", "0.9.9"])
        self.check("1.x", yes=["1.0.0"], no=["2.0.0"])
        self.check("1.2.*", yes=["1.2.5"], no=["1.3.0"])
        self.check(">=1.2", yes=["1.2.0"], no=["1.1.9"])
        self.check(">1.2", yes=["1.3.0"], no=["1.2.9"])
        self.check(">1", yes=["2.0.0"], no=["1.9.9"])
        self.check("<1.2", yes=["1.1.9"], no=["1.2.0"])
        self.check("<=1.2", yes=["1.2.9"], no=["1.3.0"])
        self.check("<=1", yes=["1.9.9"], no=["2.0.0"])

    def test_operators(self):
        self.check(">1.2.3", yes=["1.2.4"], no=["1.2.3"])
        self.check("<=1.2.3", yes=["1.2.3"], no=["1.2.4"])
        self.check("=1.2.3", yes=["1.2.3+x"], no=["1.2.4"])
        self.check(">=1.0.0 <2.0.0", yes=["1.5.0"], no=["2.0.0", "0.9.0"])
        self.check("<1.0.0 || >=2.0.0", yes=["0.1.0", "2.0.0"], no=["1.5.0"])

    def test_caret_tilde(self):
        self.check("^1.2.3", yes=["1.2.3", "1.9.0"], no=["2.0.0", "1.2.2"])
        self.check("^0.2.3", yes=["0.2.9"], no=["0.3.0"])
        self.check("^0.0.3", yes=["0.0.3"], no=["0.0.4"])
        self.check("~1.2.3", yes=["1.2.9"], no=["1.3.0"])
        self.check("^1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3-beta.3", "1.5.0"],
                   no=["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0-0"])

    def test_hyphen(self):
        self.check("1.2 - 2.3.4", yes=["1.2.0", "2.3.4"], no=["1.1.9", "2.3.5"])
        self.check("1.2.3 - 2.3", yes=["2.3.9"], no=["2.4.0"])
        self.check("1.2.3 - 2", yes=["2.9.9"], no=["3.0.0"])

    def test_prerelease(self):
        self.check(">1.2.3", no=["1.2.4-beta"])
        self.check(">1.2.3-beta.1", yes=["1.2.3-beta.2"], no=["3.4.5-alpha.9"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"])
        self.check(">=1.2.3-a <2.0.0", yes=["1.2.3-b", "1.5.0"], no=["1.5.0-b"])
        self.check("1.2.3-beta", yes=["1.2.3-beta"], no=["1.2.3-alpha"])

    def test_invalid_ranges(self):
        for r in ["1.2-beta", "1.x.3", "^1.2", "~1", "^1.x", "> 1.2.3",
                  "1.2.3 -2.0.0", "foo", "1.2.3.4", ">>1", "1.2.3 - ",
                  "1 - 2 - 3", "v1.2.3", "01.2.3", "^1.2.3 - 2"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)

    def test_invalid_version(self):
        with self.assertRaises(ValueError):
            satisfies("nope", "*")

    def test_accepts_version_object(self):
        self.assertTrue(satisfies(V("1.2.3"), "^1.0.0"))


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "bad", "1.5.0+b", "2.0.0", "1.2.0"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.5.0+b")
        self.assertIsNone(max_satisfying(vs, "^3.0.0"))
        self.assertIsNone(max_satisfying([], "*"))
        with self.assertRaises(ValueError):
            max_satisfying(vs, "^1")

    def test_sort_versions(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0-rc.1", "0.9.0", "1.0.0+a"]),
            ["0.9.0", "1.0.0-rc.1", "1.0.0+b", "1.0.0+a"])
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])


if __name__ == "__main__":
    unittest.main()
