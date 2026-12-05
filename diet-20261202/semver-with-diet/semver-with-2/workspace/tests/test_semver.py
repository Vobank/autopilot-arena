import unittest

from semver import Version, max_satisfying, satisfies, sort_versions


class VersionTests(unittest.TestCase):
    def test_parse_valid(self):
        v = Version.parse("1.2.3-alpha.1.x-y+001.b")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y"))
        self.assertEqual(v.build, ("001", "b"))
        self.assertEqual(str(v), "1.2.3-alpha.1.x-y+001.b")

    def test_parse_invalid(self):
        for s in ["", "1", "1.2", "01.2.3", "1.02.3", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n",
                  "1.2.3-", "1.2.3+", "1.2.3-01", "1.2.3-a..b", "1.2.3-a_b", "1.2.3+a.", "1.2.3.4",
                  "-1.2.3", "1.2.3-+x", "１.2.3"]:
            with self.assertRaises(ValueError, msg=s):
                Version.parse(s)
        Version.parse("1.2.3+01")
        Version.parse("1.2.3-0a")
        Version.parse("0.0.0-0")

    def test_ordering(self):
        order = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2",
                 "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "2.0.0", "10.0.0"]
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
        self.assertEqual(len({a, b}), 1)
        self.assertNotEqual(a, "1.0.0")


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng}")

    def test_any(self):
        for r in ["", "  ", "*", "x", "X", "||", ">=*", "<=*", "1.0.0 || "]:
            self.check(r, yes=["1.0.0"])
        self.check("", yes=["0.0.0"])
        self.check("<*", no=["1.0.0"])
        self.check(">*", no=["1.0.0"])

    def test_partial(self):
        self.check("1.2", yes=["1.2.0", "1.2.9"], no=["1.3.0", "1.1.9", "1.3.0-0", "1.2.0-a"])
        self.check("1", yes=["1.0.0", "1.9.9"], no=["2.0.0", "0.9.9"])
        self.check("=1.x", yes=["1.5.0"], no=["2.0.0"])
        self.check("1.2.*", yes=["1.2.5"], no=["1.3.0"])
        self.check("1.x.x", yes=["1.2.5"], no=["2.0.0"])
        self.check(">=1.2", yes=["1.2.0"], no=["1.1.9"])
        self.check(">1.2", yes=["1.3.0", "2.0.0"], no=["1.2.9"])
        self.check(">1", yes=["2.0.0"], no=["1.9.9"])
        self.check("<1.2", yes=["1.1.9"], no=["1.2.0"])
        self.check("<=1.2", yes=["1.2.9"], no=["1.3.0"])
        self.check("<=1", yes=["1.9.9"], no=["2.0.0"])
        self.check("1.2.3", yes=["1.2.3", "1.2.3+b"], no=["1.2.4"])
        self.check("<1.2.3", yes=["1.2.2"], no=["1.2.3"])
        self.check("<=1.2.3", yes=["1.2.3"], no=["1.2.4"])

    def test_caret_tilde(self):
        self.check("^1.2.3", yes=["1.2.3", "1.9.0"], no=["2.0.0", "1.2.2", "2.0.0-0"])
        self.check("^0.2.3", yes=["0.2.9"], no=["0.3.0"])
        self.check("^0.0.3", yes=["0.0.3"], no=["0.0.4"])
        self.check("~1.2.3", yes=["1.2.9"], no=["1.3.0"])
        self.check("^1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3-beta.3", "1.5.0"],
                   no=["1.2.4-beta", "1.2.3-beta.1"])

    def test_hyphen(self):
        self.check("1.2 - 2.3.4", yes=["1.2.0", "2.3.4"], no=["1.1.9", "2.3.5"])
        self.check("1.2.3 - 2.3", yes=["2.3.9"], no=["2.4.0"])
        self.check("1.2.3 - 2", yes=["2.9.9"], no=["3.0.0"])
        self.check("1.0.0 - 2.0.0 || 5", yes=["5.1.0", "1.5.0"], no=["3.0.0"])
        self.check("1.0.0-beta.1 - 2.0.0", yes=["1.0.0-beta.2"], no=["1.0.1-beta"])
        self.check("1.0.0 - 2.0.0-rc.1", yes=["2.0.0-rc.1"], no=["2.0.0-rc.2"])

    def test_prerelease_rule(self):
        self.check(">1.2.3", no=["1.2.4-beta"], yes=["1.2.4"])
        self.check(">1.2.3-beta.1", yes=["1.2.3-beta.2", "1.2.4"], no=["1.2.4-beta"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"])
        self.check("*", no=["1.0.0-a"])
        self.check(">=1.0.0-a <2.0.0-0", yes=["1.0.0-b"], no=["1.5.0-b"])
        self.check("1.2.3-a || >2.0.0", yes=["1.2.3-a"], no=["2.0.1-a"])

    def test_or_and(self):
        self.check("<1.0.0 || >=2.0.0 <3.0.0", yes=["0.5.0", "2.5.0"], no=["1.5.0", "3.0.0"])

    def test_invalid(self):
        for r in ["1.2-beta", "1.x.3", "> 1.2.3", "^1.2", "~1", "^x", "1.2.3.4", "foo", ">=", "~>1.2.3",
                  "01.2.3", "1.2.3 -", "- 1.2.3", ">1.0.0 - 2.0.0", "1.2.3-beta+", "1 - ", "v1.2.3",
                  "1..2", "=>1"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)
        with self.assertRaises(ValueError):
            satisfies("bad", "*")

    def test_edge_forms(self):
        self.check("* - 2", yes=["1.2.3"])
        self.check(">=1.0.0\t<2.0.0", yes=["1.0.0"])
        self.check("||1.0.0", yes=["5.0.0"])
        for r in ["=", "^", "1.x-a", "<=x.1"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)

    def test_accepts_version_object(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "bad", "1.5.0+b", "1.2.0", "2.0.0"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.5.0+b")
        self.assertIsNone(max_satisfying(vs, ">5"))
        self.assertIsNone(max_satisfying([], "*"))
        with self.assertRaises(ValueError):
            max_satisfying(vs, "nope")

    def test_sort(self):
        self.assertEqual(sort_versions(["1.0.0+b", "1.0.0-a", "0.1.0", "1.0.0+a"]),
                         ["0.1.0", "1.0.0-a", "1.0.0+b", "1.0.0+a"])
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])


if __name__ == "__main__":
    unittest.main()
