import unittest

from semver import Version, max_satisfying, satisfies, sort_versions


class ParseTests(unittest.TestCase):
    def test_valid(self):
        v = Version.parse("1.2.3-alpha.1.0-x+build.007")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "0-x"))
        self.assertEqual(v.build, ("build", "007"))
        self.assertEqual(str(v), "1.2.3-alpha.1.0-x+build.007")

    def test_invalid(self):
        for s in ["", "1", "1.2", "01.2.3", "1.02.3", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ",
                  "1.2.3\n", "1.2.3-", "1.2.3+", "1.2.3-a..b", "1.2.3-01", "1.2.3-a.01",
                  "1.2.3-é", "1.2.3+a_b", "-1.2.3", "１.2.3", "1.2.3-a+"]:
            with self.subTest(s=s), self.assertRaises(ValueError):
                Version.parse(s)
        with self.assertRaises(ValueError):
            Version.parse(None)

    def test_leading_zero_rules(self):
        Version.parse("0.0.0")
        Version.parse("1.0.0-0")
        Version.parse("1.0.0-a.0")
        Version.parse("1.0.0-0a")
        Version.parse("1.0.0+001")


class OrderTests(unittest.TestCase):
    def test_spec_chain(self):
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2",
                 "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "2.0.0", "2.1.0", "2.1.1"]
        vs = [Version.parse(s) for s in chain]
        for i, a in enumerate(vs):
            for j, b in enumerate(vs):
                self.assertEqual(a < b, i < j)
                self.assertEqual(a <= b, i <= j)
                self.assertEqual(a > b, i > j)
                self.assertEqual(a >= b, i >= j)
                self.assertEqual(a == b, i == j)
                self.assertEqual(a != b, i != j)

    def test_numeric_not_lexical(self):
        self.assertLess(Version.parse("1.9.0"), Version.parse("1.10.0"))
        self.assertLess(Version.parse("1.0.0-9"), Version.parse("1.0.0-10"))
        self.assertLess(Version.parse("1.0.0-1"), Version.parse("1.0.0--"))
        self.assertLess(Version.parse("1.0.0-B"), Version.parse("1.0.0-a"))

    def test_build_ignored(self):
        a, b = Version.parse("1.0.0+a"), Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b}), 1)
        self.assertNotEqual(str(a), str(b))

    def test_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.1"


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng!r}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng!r}")

    def test_basic_ops(self):
        self.check(">1.2.3", ["1.2.4", "2.0.0"], ["1.2.3", "1.0.0"])
        self.check(">=1.2.3", ["1.2.3"], ["1.2.2"])
        self.check("<1.2.3", ["1.2.2"], ["1.2.3"])
        self.check("<=1.2.3", ["1.2.3+x"], ["1.2.4"])
        self.check("=1.2.3", ["1.2.3+x"], ["1.2.4"])
        self.check("1.2.3", ["1.2.3"], ["1.2.4"])

    def test_any(self):
        for r in ["", "  ", "*", "x", "X", ">=*", "<=*", "||", "1.2.3 || ", " || 1.2.3", "*  *"]:
            self.check(r, ["0.0.0", "9.9.9"])
        self.check("<*", [], ["1.0.0"])
        self.check(">*", [], ["1.0.0"])

    def test_partials(self):
        self.check("1.2", ["1.2.0", "1.2.9"], ["1.3.0", "1.1.9", "1.3.0-alpha"])
        self.check("1", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.9"])
        self.check("1.x", ["1.5.0"], ["2.0.0"])
        self.check("1.2.*", ["1.2.7"], ["1.3.0"])
        self.check("1.X.x", ["1.5.0"], ["2.0.0"])
        self.check("=1.2", ["1.2.5"], ["1.3.0"])
        self.check(">=1.2", ["1.2.0"], ["1.1.9"])
        self.check(">1.2", ["1.3.0"], ["1.2.9"])
        self.check(">1", ["2.0.0"], ["1.9.9"])
        self.check("<1.2", ["1.1.9"], ["1.2.0"])
        self.check("<=1.2", ["1.2.9"], ["1.3.0"])
        self.check("<=1", ["1.9.9"], ["2.0.0"])
        self.check("<1", ["0.9.9"], ["1.0.0"])
        self.check(">=1.x", ["1.0.0"], ["0.9.0"])

    def test_caret_tilde(self):
        self.check("^1.2.3", ["1.2.3", "1.9.0"], ["1.2.2", "2.0.0", "2.0.0-alpha"])
        self.check("^0.2.3", ["0.2.9"], ["0.3.0", "0.2.2"])
        self.check("^0.0.3", ["0.0.3"], ["0.0.4", "0.0.2"])
        self.check("^0.0.0", ["0.0.0"], ["0.0.1"])
        self.check("~1.2.3", ["1.2.9"], ["1.3.0", "1.2.2"])
        self.check("~0.2.3", ["0.2.9"], ["0.3.0"])
        self.check("^1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.3", "1.2.3", "1.5.0"],
                   ["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0-0"])

    def test_hyphen(self):
        self.check("1.2.3 - 2.3.4", ["1.2.3", "2.3.4"], ["1.2.2", "2.3.5"])
        self.check("1.2 - 2.3.4", ["1.2.0"], ["1.1.9", "2.3.5"])
        self.check("1.2.3 - 2.3", ["2.3.9"], ["2.4.0"])
        self.check("1.2.3 - 2", ["2.9.9"], ["3.0.0"])
        self.check("1.0.0-beta.1 - 2", ["1.0.0-beta.2"], ["1.0.0-alpha"])
        self.check("1 - 2 || 5", ["1.0.0", "5.0.0"], ["4.0.0"])

    def test_and_or(self):
        self.check(">=1.2.0 <1.5.0", ["1.4.9"], ["1.5.0", "1.1.0"])
        self.check("  >=1.2.0   <1.5.0  ", ["1.4.9"], ["1.5.0"])
        self.check("<1.0.0 || >=2.0.0", ["0.5.0", "2.0.0"], ["1.5.0"])

    def test_prerelease_rule(self):
        self.check(">1.2.3", ["1.2.4"], ["1.2.4-beta", "1.2.3-beta"])
        self.check(">1.2.3-beta.1", ["1.2.3-beta.2", "1.2.3", "1.2.4"], ["1.2.4-beta", "1.2.3-beta.1"])
        self.check(">1.2.3-alpha.3", ["1.2.3-alpha.4"], ["3.4.5-alpha.9"])
        self.check("*", [], ["1.0.0-alpha"])
        self.check("=1.0.0-alpha", ["1.0.0-alpha"], ["1.0.0-beta"])
        self.check("<2.0.0", ["1.0.0"], ["2.0.0-alpha", "1.0.0-alpha"])
        # per set: the unlock must come from the same set
        self.check("<1.0.0-5 || >=2.0.0", ["0.5.0"], ["2.0.0-alpha"])
        self.check(">=1.0.0-a <1.0.0-c || 2.0.0", ["1.0.0-b"])
        self.check("1.0.0-b - 1.0.0-d", ["1.0.0-c"])

    def test_invalid_ranges(self):
        for r in ["1.2-beta", "1.x.3", "> 1.0.0", ">= 1.0.0", ">", "^1", "^1.2", "~1.2", "~1.x",
                  "^1.2.x", "1.2.3.4", "01.2.3", "1.2.3 -2.0.0", "1.2.3 - ", "- 2.0.0",
                  "1 - 2 - 3", "1 - 2 <3", ">=1 - 2", "v1.2.3", "=>1.0.0", "1.2.3 - 2.0.0 || abc",
                  "1.x-beta", "^1.2.3 -", "x.1", "1..2", "1.2.3+", "!1.0.0", "==1.0.0", "^^1.2.3"]:
            with self.subTest(r=r), self.assertRaises(ValueError):
                satisfies("1.0.0", r)
        with self.assertRaises(ValueError):
            max_satisfying([], "bad")

    def test_invalid_version(self):
        with self.assertRaises(ValueError):
            satisfies("1.0", "*")

    def test_accepts_version_object(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))

    def test_build_in_range(self):
        self.check("1.2.3+meta", ["1.2.3"], ["1.2.4"])
        self.check("^1.2.3+meta", ["1.2.3"])


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "1.2.3", "bogus", "1.10.0", "2.0.0", "1.11.0-beta", "v1.9.0"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.10.0")
        self.assertEqual(max_satisfying(vs, ">=1.0.0-0 <1.12.0"), "1.10.0")
        self.assertIsNone(max_satisfying(vs, ">5"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertEqual(max_satisfying(["1.0.0+b", "1.0.0+a"], "1"), "1.0.0+b")
        self.assertEqual(max_satisfying(["1.0.0", "1.1.0-beta.1"], ">=1.0.0-0"), "1.0.0")
        self.assertEqual(max_satisfying(iter(["1.0.0"]), "*"), "1.0.0")

    def test_sort_versions(self):
        vs = ["1.0.0", "1.0.0-rc.1", "0.9.0+z", "0.9.0+a", "1.0.0-alpha", "0.10.0"]
        self.assertEqual(sort_versions(vs),
                         ["0.9.0+z", "0.9.0+a", "0.10.0", "1.0.0-alpha", "1.0.0-rc.1", "1.0.0"])
        self.assertEqual(vs[0], "1.0.0")  # input untouched
        self.assertEqual(sort_versions([]), [])
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "nope"])


if __name__ == "__main__":
    unittest.main()
