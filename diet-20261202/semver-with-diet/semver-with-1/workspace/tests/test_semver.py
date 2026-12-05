import unittest

from semver import Version, max_satisfying, satisfies, sort_versions


class VersionTests(unittest.TestCase):
    def test_parse_attributes(self):
        v = Version.parse("1.2.3-alpha.1.x-y+001.b")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y"))
        self.assertEqual(v.build, ("001", "b"))
        self.assertEqual(str(v), "1.2.3-alpha.1.x-y+001.b")

    def test_invalid(self):
        for s in ["", "1", "1.2", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n", "01.2.3", "1.02.3",
                  "1.2.3-", "1.2.3-01", "1.2.3-a..b", "1.2.3+", "1.2.3+a.", "1.2.3-a_b",
                  "1.2.3.4", "1.2.3-a+b+c", "١.٢.٣", "-1.2.3"]:
            with self.assertRaises(ValueError, msg=s):
                Version.parse(s)
        with self.assertRaises(ValueError):
            Version.parse(None)

    def test_valid_edge(self):
        for s in ["0.0.0", "1.2.3-0", "1.2.3-0a", "1.2.3-a-b", "1.2.3+01", "1.2.3-1.0.a+0"]:
            self.assertEqual(str(Version.parse(s)), s)

    def test_precedence_chain(self):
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

    def test_ascii_order(self):
        self.assertLess(Version.parse("1.0.0-Z"), Version.parse("1.0.0-a"))
        self.assertLess(Version.parse("1.0.0-1"), Version.parse("1.0.0-0a"))

    def test_build_ignored(self):
        a, b = Version.parse("1.0.0+a"), Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b}), 1)
        self.assertNotEqual(a, "1.0.0")


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng!r}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng!r}")

    def test_any(self):
        self.check("", ["0.0.0", "9.9.9"], ["1.0.0-a"])
        self.check("  ", ["1.2.3"])
        self.check("*", ["1.2.3"])
        self.check("x || <1", ["5.0.0"])
        self.check("1.2.3 || ", ["7.0.0"])
        self.check(">=*", ["1.0.0"])
        self.check("<=*", ["1.0.0"])
        self.check("<*", no=["0.0.0", "1.0.0"])
        self.check(">*", no=["0.0.0", "1.0.0"])

    def test_partial(self):
        self.check("1.2", ["1.2.0", "1.2.9"], ["1.3.0", "1.1.9", "1.3.0-0"])
        self.check("1", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.9"])
        self.check("=1.x", ["1.5.0"], ["2.0.0"])
        self.check("1.2.*", ["1.2.5"], ["1.3.0"])
        self.check("1.X.x", ["1.2.5"], ["2.0.0"])
        self.check(">=1.2", ["1.2.0"], ["1.1.9"])
        self.check(">1.2", ["1.3.0"], ["1.2.9"])
        self.check(">1", ["2.0.0"], ["1.9.9"])
        self.check("<1.2", ["1.1.9"], ["1.2.0"])
        self.check("<=1.2", ["1.2.9"], ["1.3.0"])
        self.check("<=1", ["1.9.9"], ["2.0.0"])
        self.check("1.2.3", ["1.2.3", "1.2.3+b"], ["1.2.4"])
        self.check(">1.2.3 <=2.0.0", ["2.0.0", "1.2.4"], ["1.2.3"])

    def test_caret_tilde(self):
        self.check("^1.2.3", ["1.2.3", "1.9.9"], ["2.0.0", "1.2.2"])
        self.check("^0.2.3", ["0.2.9"], ["0.3.0", "0.2.2"])
        self.check("^0.0.3", ["0.0.3"], ["0.0.4", "0.0.2"])
        self.check("~1.2.3", ["1.2.9"], ["1.3.0", "1.2.2"])
        self.check("^1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.3", "1.2.3", "1.5.0"],
                   ["1.2.3-beta.1", "1.2.4-beta", "2.0.0-0"])
        self.check("~1.2.3-b", ["1.2.3-b.1"], ["1.2.4-b"])

    def test_hyphen(self):
        self.check("1.2 - 2.3.4", ["1.2.0", "2.3.4"], ["1.1.9", "2.3.5"])
        self.check("1.2.3 - 2.3", ["2.3.9"], ["2.4.0"])
        self.check("1.2.3 - 2", ["2.9.9"], ["3.0.0", "1.2.2"])
        self.check("1.0.0-a.1 - 2", ["1.0.0-a.2"], ["1.0.1-a"])

    def test_or_and_whitespace(self):
        self.check("  ^1.0.0   <1.5.0 || >=3 ", ["1.4.0", "3.1.0"], ["1.5.0", "2.0.0"])

    def test_prerelease_rule(self):
        self.check(">1.2.3", no=["1.2.4-beta"])
        self.check(">1.2.3-beta.1", ["1.2.3-beta.2"], ["1.2.4-beta"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"])
        self.check(">1.2.3-alpha.3 || >=3.4.5-alpha.1", ["3.4.5-alpha.9"])
        self.check("*", no=["1.0.0-a"])
        self.check("1.2.3-a", ["1.2.3-a", "1.2.3-a+x"])

    def test_invalid_ranges(self):
        for r in ["1.2-beta", "1.x.3", "^1.2", "~1", "^1.x", "> 1.2.3", "v1.2.3", "1.2.3.4", "01.2",
                  "1.2.3 -", "1 - 2 - 3", "1 - 2 <3", "a", "||| 1", "<>1", "=>1", "1.2.3-", "^", "~1.2.3-",
                  "1.2.x-beta", "1.2.3 - ", "1.*.*.*"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.2.3", r)
        with self.assertRaises(ValueError):
            satisfies("bad", "*")
        with self.assertRaises(ValueError):
            max_satisfying([], "bad")

    def test_version_object(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.2.3", "junk", "1.9.0", "1.10.0+b", "2.0.0", "1.11.0-rc.1"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.10.0+b")
        self.assertIsNone(max_satisfying(vs, ">=3"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertEqual(max_satisfying(vs, "^1.0.0 || ~1.11.0-rc.0"), "1.11.0-rc.1")

    def test_sort(self):
        got = sort_versions(["1.0.0+b", "1.0.0", "1.0.0-rc.1", "0.9.0", "1.0.0+a"])
        self.assertEqual(got, ["0.9.0", "1.0.0-rc.1", "1.0.0+b", "1.0.0", "1.0.0+a"])
        self.assertEqual(sort_versions([]), [])
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])


if __name__ == "__main__":
    unittest.main()


class ConstructorTests(unittest.TestCase):
    def test_immutable(self):
        v = Version.parse("1.0.0")
        with self.assertRaises(AttributeError):
            v.major = 2

    def test_validates(self):
        for args in [(-1, 0, 0), (1, 0, 0, ("01",)), (1, 0, 0, ("10",)), (1, 0, 0, (), ("a b",)), (1.0, 0, 0)]:
            with self.assertRaises(ValueError, msg=args):
                Version(*args)
        self.assertEqual(str(Version(1, 2, 3, (10, "a"), ("b",))), "1.2.3-10.a+b")
