import unittest

from semver import Version, max_satisfying, satisfies, sort_versions

V = Version.parse


class ParseTests(unittest.TestCase):
    def test_valid_roundtrip(self):
        for s in ["0.0.0", "1.2.3", "1.2.3-alpha.1", "1.2.3+001.x", "1.0.0-0.3.7+build-1", "1.0.0-a-b.0"]:
            self.assertEqual(str(Version.parse(s)), s)

    def test_attributes(self):
        v = V("1.2.3-alpha.7.x-1+005.b")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 7, "x-1"))
        self.assertEqual(v.build, ("005", "b"))

    def test_invalid(self):
        for s in ["", "1", "1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03", "v1.2.3", " 1.2.3", "1.2.3 ",
                  "1.2.3\n", "1.2.3-", "1.2.3+", "1.2.3-a..b", "1.2.3-01", "1.2.3-a.01", "1.2.3-é",
                  "1.2.3+a.", "-1.2.3", "1.2.3-a+", "١.2.3", None, 5]:
            with self.assertRaises(ValueError, msg=repr(s)):
                Version.parse(s)

    def test_leading_zero_ok_in_alnum_and_build(self):
        self.assertEqual(V("1.0.0-0a").prerelease, ("0a",))
        self.assertEqual(V("1.0.0-0").prerelease, (0,))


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

    def test_ascii_order(self):
        self.assertLess(V("1.0.0-B"), V("1.0.0-a"))
        self.assertLess(V("1.0.0-1"), V("1.0.0-A"))

    def test_build_ignored(self):
        a, b = V("1.0.0+a"), V("1.0.0+b")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertFalse(a < b)
        self.assertTrue(a <= b and a >= b)
        self.assertEqual(len({a, b}), 1)

    def test_other_types(self):
        self.assertNotEqual(V("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            V("1.0.0") < 1


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng!r}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng!r}")

    def test_basic_ops(self):
        self.check(">1.2.3", ["1.2.4", "2.0.0"], ["1.2.3", "1.2.3+b"])
        self.check(">=1.2.3", ["1.2.3", "1.3.0"], ["1.2.2"])
        self.check("<1.2.3", ["1.2.2"], ["1.2.3"])
        self.check("<=1.2.3", ["1.2.3", "0.1.0"], ["1.2.4"])
        self.check("=1.2.3", ["1.2.3", "1.2.3+x"], ["1.2.4"])
        self.check("1.2.3", ["1.2.3"], ["1.2.4"])

    def test_partial(self):
        self.check("1.2", ["1.2.0", "1.2.9"], ["1.3.0", "1.1.9", "1.3.0-0", "1.2.0-beta"])
        self.check("1", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.9"])
        self.check("=1.2", ["1.2.5"], ["1.3.0"])
        self.check("1.x", ["1.5.5"], ["2.0.0"])
        self.check("1.2.*", ["1.2.7"], ["1.3.0"])
        self.check("1.X.x", ["1.0.0"], ["2.0.0"])
        self.check(">=1.2", ["1.2.0"], ["1.1.9"])
        self.check(">1.2", ["1.3.0"], ["1.2.9"])
        self.check(">1", ["2.0.0"], ["1.9.9"])
        self.check("<1.2", ["1.1.9"], ["1.2.0"])
        self.check("<=1.2", ["1.2.9"], ["1.3.0"])
        self.check("<=1", ["1.9.9"], ["2.0.0"])
        self.check("<*", (), ["0.0.0", "1.0.0"])
        self.check(">*", (), ["0.0.0", "1.0.0"])
        self.check(">=*", ["0.0.0", "5.0.0"])
        self.check("<=*", ["0.0.0", "5.0.0"])

    def test_any(self):
        for r in ["", "   ", "*", "x", "X", "||", "1.0.0 ||", "=*", "* *"]:
            self.check(r, ["0.0.0", "9.9.9"])

    def test_or_and(self):
        self.check("<1.0.0 || >=2.0.0 <3.0.0", ["0.5.0", "2.5.0"], ["1.5.0", "3.0.0"])
        self.check(">=1.2.0   <1.4.0", ["1.3.0"], ["1.4.0", "1.1.0"])

    def test_caret_tilde(self):
        self.check("^1.2.3", ["1.2.3", "1.9.9"], ["2.0.0", "1.2.2", "2.0.0-0"])
        self.check("^0.2.3", ["0.2.9"], ["0.3.0", "0.2.2"])
        self.check("^0.0.3", ["0.0.3"], ["0.0.4", "0.0.2"])
        self.check("~1.2.3", ["1.2.9"], ["1.3.0", "1.2.2"])
        self.check("^1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.11", "1.2.3", "1.5.0"],
                   ["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0"])
        self.check("~1.2.3-beta", ["1.2.3-beta", "1.2.5"], ["1.3.0"])
        self.check("^1.2.3+build", ["1.2.3"])

    def test_hyphen(self):
        self.check("1.2.3 - 2.3.4", ["1.2.3", "2.3.4", "2.0.0"], ["1.2.2", "2.3.5"])
        self.check("1.2 - 2.3.4", ["1.2.0"], ["1.1.9"])
        self.check("1.2.3 - 2.3", ["2.3.9"], ["2.4.0"])
        self.check("1.2.3 - 2", ["2.9.9"], ["3.0.0"])
        self.check("  1.2.3   -   2  ", ["2.9.9"], ["3.0.0"])
        self.check("1.2.3 - 2.0.0 || 5.0.0", ["5.0.0", "1.5.0"], ["3.0.0"])
        self.check("1.0.0-beta.1 - 1.0.0-beta.3", ["1.0.0-beta.2"], ["1.0.0", "1.0.0-gamma"])

    def test_prerelease_rule(self):
        self.check(">1.2.3", [], ["1.2.4-beta", "2.0.0-rc.1"])
        self.check(">1.2.3-beta.1", ["1.2.3-beta.2", "1.2.3", "1.2.4"], ["1.2.4-beta", "1.2.3-alpha"])
        self.check(">1.2.3-alpha.3", ["1.2.3-alpha.4"], ["3.4.5-alpha.9"])
        self.check("*", ["1.0.0"], ["1.0.0-beta"])
        self.check("^1.2.3", ["1.5.0"], ["1.5.0-beta"])
        self.check("1.2.3-beta", ["1.2.3-beta"], ["1.2.3-alpha", "1.2.3-beta.1"])
        # the prerelease comparator must be in the same set
        self.check(">=1.2.3-beta.1 || <1.0.0", ["1.2.3-beta.5"], ["0.5.0-x"])
        self.check("<1.0.0 || >=1.2.3-beta.1", ["1.2.3-beta.5"], ["0.5.0-x"])
        self.check(">=1.2.3-beta.1 <2.0.0", ["1.2.3-beta.5"], ["1.2.4-beta"])

    def test_invalid_ranges(self):
        for r in ["1.2-beta", "1.x.3", "1.*.3", "^1.2", "~1", "^1.x", "^*", "> 1.0.0", ">= 1.0.0", "foo", "1.2.3.4",
                  "01.2.3", ">>1.0.0", "=<1.0.0", "1.2.3 -", "- 1.2.3", "1.2.3 - 2.0.0 3.0.0", "1.2.3 - - 2.0.0",
                  ">=1.0.0 - 2.0.0", "1.0.0 - >2.0.0", "1.2.3-", "1.2.3 - 2.0.0-", "1.2+b", "1.2.x-beta", "v1.2.3",
                  "^1.2.3 - 2.0.0", "1.2.3 - 2.0.0 - 3.0.0", "<", "1.2.3||x.y", ">=1.0.0 -  "]:
            with self.assertRaises(ValueError, msg=repr(r)):
                satisfies("1.0.0", r)

    def test_invalid_version(self):
        with self.assertRaises(ValueError):
            satisfies("1.0", "*")
        with self.assertRaises(ValueError):
            satisfies("1.0.0", "x.y")

    def test_version_object(self):
        self.assertTrue(satisfies(V("1.2.3"), "^1.0.0"))


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "1.2.0", "junk", "1.5.0-beta", "2.0.0", "1.4.9+z"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.4.9+z")
        self.assertEqual(max_satisfying(vs, ">=1.5.0-alpha <2.0.0"), "1.5.0-beta")
        self.assertIsNone(max_satisfying(vs, ">5"))
        self.assertIsNone(max_satisfying([], "*"))
        self.assertEqual(max_satisfying(["1.0.0+a", "1.0.0+b"], "*"), "1.0.0+a")
        with self.assertRaises(ValueError):
            max_satisfying(vs, "bad")

    def test_sort(self):
        vs = ["1.0.0", "1.0.0-rc.1", "0.9.0", "1.0.0+b", "1.0.0+a", "10.0.0", "2.0.0"]
        self.assertEqual(sort_versions(vs),
                         ["0.9.0", "1.0.0-rc.1", "1.0.0", "1.0.0+b", "1.0.0+a", "2.0.0", "10.0.0"])
        self.assertEqual(vs[0], "1.0.0")
        self.assertEqual(sort_versions([]), [])
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])


class ConsistencyTests(unittest.TestCase):
    def test_total_order_and_roundtrip(self):
        import itertools
        pool = [V(s) for s in ["0.0.0", "1.0.0", "1.0.0-1", "1.0.0-a", "1.0.0-a.1", "1.0.0-a.b", "1.0.1",
                               "1.0.0+x", "2.0.0-rc.1", "2.0.0"]]
        for a, b in itertools.product(pool, repeat=2):
            self.assertEqual(sum([a < b, a == b, a > b]), 1)
            if a == b:
                self.assertEqual(hash(a), hash(b))
            self.assertEqual(V(str(a)).prerelease, a.prerelease)
        self.assertEqual(repr(V("1.2.3")), "Version('1.2.3')")


if __name__ == "__main__":
    unittest.main()
