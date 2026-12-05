import unittest

from semver import Version, max_satisfying, satisfies, sort_versions

V = Version.parse


class ParseTests(unittest.TestCase):
    def test_valid_roundtrip(self):
        for s in ["0.0.0", "1.2.3", "1.2.3-alpha.1", "1.2.3+build.01", "1.2.3-a-b.0+x-y", "10.20.30-0A.is.legal"]:
            self.assertEqual(str(V(s)), s)

    def test_attributes(self):
        v = V("1.2.3-alpha.7.x-y+001.b")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 7, "x-y"))
        self.assertEqual(v.build, ("001", "b"))

    def test_invalid(self):
        bad = ["", "1", "1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03", "v1.2.3", " 1.2.3", "1.2.3 ",
               "1.2.3\n", "1.2.3-", "1.2.3+", "1.2.3-a..b", "1.2.3-01", "1.2.3-a.", "1.2.3+a..b",
               "1.2.3-é", "1.2.3-a+b+c", "-1.2.3", "1.2.x", "١.2.3"]
        for s in bad:
            with self.assertRaises(ValueError, msg=s):
                V(s)

    def test_non_string(self):
        with self.assertRaises(ValueError):
            Version.parse(None)


class OrderTests(unittest.TestCase):
    def test_spec_chain(self):
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2",
                 "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "2.0.0", "10.0.0"]
        vs = [V(s) for s in chain]
        for i, a in enumerate(vs):
            for j, b in enumerate(vs):
                self.assertEqual(a < b, i < j)
                self.assertEqual(a <= b, i <= j)
                self.assertEqual(a > b, i > j)
                self.assertEqual(a >= b, i >= j)
                self.assertEqual(a == b, i == j)
                self.assertEqual(a != b, i != j)

    def test_build_ignored(self):
        a, b = V("1.0.0+a"), V("1.0.0+b")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b}), 1)

    def test_other_types(self):
        self.assertNotEqual(V("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            V("1.0.0") < "2.0.0"


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng!r}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng!r}")

    def test_any(self):
        for r in ["", "   ", "*", "x", "X", "1.0.0 || ", ">=*", "<=*", "* *"]:
            self.check(r, yes=["0.0.0", "9.9.9"], no=["1.0.0-a"] if r.strip() else [])
        self.check("<*", no=["0.0.0"])
        self.check(">*", no=["99.0.0"])

    def test_partials(self):
        self.check("1.2", yes=["1.2.0", "1.2.9"], no=["1.3.0", "1.1.9", "1.3.0-0"])
        self.check("=1.2", yes=["1.2.5"], no=["1.3.0"])
        self.check("1", yes=["1.0.0", "1.9.9"], no=["2.0.0", "0.9.9"])
        self.check("1.x", yes=["1.5.0"], no=["2.0.0"])
        self.check("1.2.*", yes=["1.2.7"], no=["1.3.0"])
        self.check("1.x.x", yes=["1.0.1"], no=["2.0.0"])
        self.check("*.*.*", yes=["3.0.0"])
        self.check(">=1.2", yes=["1.2.0", "2.0.0"], no=["1.1.9"])
        self.check(">1.2", yes=["1.3.0"], no=["1.2.9"])
        self.check(">1", yes=["2.0.0"], no=["1.9.9"])
        self.check("<1.2", yes=["1.1.9"], no=["1.2.0"])
        self.check("<=1.2", yes=["1.2.9"], no=["1.3.0"])
        self.check("<=1", yes=["1.9.9"], no=["2.0.0"])
        self.check("<1", yes=["0.9.9"], no=["1.0.0"])
        self.check("=1.2.3", yes=["1.2.3+b"], no=["1.2.4"])
        self.check(">1.2.3 <=2.0.0", yes=["2.0.0", "1.2.4"], no=["1.2.3", "2.0.1"])

    def test_caret_tilde(self):
        self.check("^1.2.3", yes=["1.2.3", "1.9.9"], no=["2.0.0", "1.2.2"])
        self.check("^0.2.3", yes=["0.2.9"], no=["0.3.0"])
        self.check("^0.0.3", yes=["0.0.3"], no=["0.0.4"])
        self.check("~1.2.3", yes=["1.2.9"], no=["1.3.0"])
        self.check("^1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3-beta.3", "1.5.0"],
                   no=["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0-0"])

    def test_hyphen(self):
        self.check("1.2.3 - 2.3.4", yes=["1.2.3", "2.3.4"], no=["2.3.5"])
        self.check("1.2 - 2.3.4", yes=["1.2.0"], no=["1.1.9"])
        self.check("1.2.3 - 2.3", yes=["2.3.9"], no=["2.4.0"])
        self.check("1.2.3 - 2", yes=["2.9.9"], no=["3.0.0"])
        self.check("1.0.0-beta - 2", yes=["1.0.0-beta", "1.0.0"], no=["1.0.0-alpha"])
        self.check("1 - 2 || 5", yes=["5.0.0", "1.5.0"], no=["3.0.0"])

    def test_or(self):
        self.check("^1.0.0 || ^3.0.0", yes=["1.5.0", "3.1.0"], no=["2.0.0"])

    def test_prerelease_rule(self):
        self.check(">1.2.3", no=["1.2.4-beta"], yes=["1.2.4"])
        self.check(">1.2.3-beta.1", yes=["1.2.3-beta.2", "1.3.0"], no=["1.3.0-rc.1"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"], yes=["3.4.5"])
        self.check("<2.0.0", no=["1.0.0-a"])
        self.check("1.0.0-a || >=1.0.0-b", yes=["1.0.0-a", "1.0.0-c"])
        self.check("1.0.0-a >=1.0.0", no=["1.0.0-b"])
        self.check("^1.2.3-beta.2 || *", no=["1.5.0-x"])

    def test_invalid_ranges(self):
        bad = ["1.2-beta", "1.x.3", "^1.2", "~1", "^*", ">= 1.2.3", ">=", "1.2.3 -2.0.0", "1.2.3- 2.0.0",
               "1.2.3 - 2.0.0 - 3.0.0", "1.2.3 - 2.0.0 ^1.0.0", "-", "a", "1.2.3.4", ">>1", "v1.2.3",
               "1.2.3 ||| 2", "01.2.3", "=>1", "1.*.3", "~1.2.x", ">=1.2.3-", "1.2.x-beta"]
        for r in bad:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.2.3", r)

    def test_invalid_version(self):
        for v in ["", "1.2", " 1.2.3", "v1.2.3"]:
            with self.assertRaises(ValueError):
                satisfies(v, "*")

    def test_version_object(self):
        self.assertTrue(satisfies(V("1.2.3"), "^1.0.0"))


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "bogus", "1.5.0", "2.0.0", "1.9.0+b", "1.2.0"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.9.0+b")
        self.assertIsNone(max_satisfying(vs, "^3.0.0"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertIsNone(max_satisfying(["x"], "*"))
        with self.assertRaises(ValueError):
            max_satisfying([], "1.2-beta")

    def test_sort(self):
        vs = ["1.0.0+b", "1.0.0-rc.1", "0.9.0", "1.0.0+a", "1.0.0-alpha"]
        self.assertEqual(sort_versions(vs), ["0.9.0", "1.0.0-alpha", "1.0.0-rc.1", "1.0.0+b", "1.0.0+a"])
        self.assertEqual(sort_versions([]), [])
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "nope"])


if __name__ == "__main__":
    unittest.main()
