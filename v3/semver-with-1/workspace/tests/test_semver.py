import unittest

from semver import Version, max_satisfying, satisfies, sort_versions

V = Version.parse


class ParseTests(unittest.TestCase):
    def test_valid(self):
        v = V("1.2.3-alpha.1.x-y+build.01")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y"))
        self.assertEqual(v.build, ("build", "01"))
        self.assertEqual(str(v), "1.2.3-alpha.1.x-y+build.01")
        self.assertEqual(str(V("0.0.0")), "0.0.0")

    def test_invalid(self):
        for s in ["", "1", "1.2", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n", "01.2.3", "1.02.3",
                  "1.2.03", "1.2.3-", "1.2.3+", "1.2.3-01", "1.2.3-a..b", "1.2.3-a.", "1.2.3+a..b",
                  "1.2.3-é", "1.2.3-1.01", "-1.2.3", "1.2.3.4", "١.2.3", "1.2.3-a+b+c"]:
            with self.assertRaises(ValueError, msg=s):
                V(s)
        with self.assertRaises(ValueError):
            Version.parse(None)

    def test_constructor_validates(self):
        self.assertEqual(Version(1, 2, 3, ("a", 1), ("01",)), V("1.2.3-a.1"))
        for args in [(-1, 0, 0), (1.0, 0, 0), (1, 2, 3, ("01",)), (1, 2, 3, ("1",)),
                     (1, 2, 3, ("",)), (1, 2, 3, (), ("a b",)), (1, 2, 3, (-1,))]:
            with self.assertRaises(ValueError, msg=args):
                Version(*args)

    def test_leading_zero_rules(self):
        self.assertEqual(V("1.2.3-0").prerelease, (0,))
        self.assertEqual(V("1.2.3-0a").prerelease, ("0a",))
        self.assertEqual(V("1.2.3+001").build, ("001",))


class OrderTests(unittest.TestCase):
    def test_spec_example_chain(self):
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
        self.assertFalse(a < b)
        self.assertEqual(len({a, b, V("1.0.0")}), 1)

    def test_other_types(self):
        self.assertNotEqual(V("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            V("1.0.0") < "1.0.1"


class RangeTests(unittest.TestCase):
    def check(self, rng, yes=(), no=()):
        for v in yes:
            self.assertTrue(satisfies(v, rng), f"{v} should satisfy {rng!r}")
        for v in no:
            self.assertFalse(satisfies(v, rng), f"{v} should not satisfy {rng!r}")

    def test_any(self):
        for r in ["", "  ", "*", "x", "X", "||", "1.0.0 || ", ">=*", "<=*", "=*", "*.*.*"]:
            self.check(r, yes=["0.0.0", "9.9.9"])
        self.check("", no=["1.0.0-a"])

    def test_nothing(self):
        for r in ["<*", ">*"]:
            self.check(r, no=["0.0.0", "1.0.0", "1.0.0-a"])

    def test_partials(self):
        self.check("1.2", yes=["1.2.0", "1.2.9"], no=["1.1.9", "1.3.0", "1.3.0-0", "1.2.0-a"])
        self.check("=1.2.x", yes=["1.2.5"], no=["1.3.0"])
        self.check("1", yes=["1.0.0", "1.9.9"], no=["2.0.0", "0.9.9"])
        self.check("1.x", yes=["1.5.0"], no=["2.0.0"])
        self.check(">=1.2", yes=["1.2.0", "3.0.0"], no=["1.1.9"])
        self.check(">1.2", yes=["1.3.0", "2.0.0"], no=["1.2.9"])
        self.check(">1", yes=["2.0.0"], no=["1.9.9"])
        self.check("<1.2", yes=["1.1.9", "0.1.0"], no=["1.2.0"])
        self.check("<=1.2", yes=["1.2.9"], no=["1.3.0"])
        self.check("<=1", yes=["1.9.9"], no=["2.0.0"])
        self.check("1.2.3", yes=["1.2.3", "1.2.3+b"], no=["1.2.4"])
        self.check("<1.2.3", yes=["1.2.2"], no=["1.2.3"])

    def test_caret_tilde(self):
        self.check("^1.2.3", yes=["1.2.3", "1.9.0"], no=["1.2.2", "2.0.0", "2.0.0-1"])
        self.check("^0.2.3", yes=["0.2.9"], no=["0.3.0", "0.2.2"])
        self.check("^0.0.3", yes=["0.0.3"], no=["0.0.4", "0.0.2"])
        self.check("~1.2.3", yes=["1.2.9"], no=["1.3.0", "1.2.2"])
        self.check("^1.2.3-beta.2", yes=["1.2.3-beta.2", "1.2.3-beta.3", "1.2.3"],
                   no=["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0"])

    def test_hyphen(self):
        self.check("1.2 - 2.3.4", yes=["1.2.0", "2.3.4"], no=["1.1.9", "2.3.5"])
        self.check("1.2.3 - 2.3", yes=["2.3.9"], no=["2.4.0", "1.2.2"])
        self.check("1.2.3 - 2", yes=["2.9.9"], no=["3.0.0"])

    def test_or_and(self):
        self.check(">=1.0.0 <2.0.0 || 3.x", yes=["1.5.0", "3.1.0"], no=["2.0.0", "4.0.0"])

    def test_prerelease_rule(self):
        self.check(">1.2.3", no=["1.2.4-beta"], yes=["1.2.4"])
        self.check(">1.2.3-beta.1", yes=["1.2.3-beta.2"], no=["1.2.4-beta.1", "1.2.3-beta.1"])
        self.check(">1.2.3-alpha.3", no=["3.4.5-alpha.9"], yes=["3.4.5"])
        self.check("1.0.0-beta || >=2.0.0", yes=["1.0.0-beta"], no=["1.0.0-alpha", "2.0.0-rc"])
        self.check("1.0.0 - 2.0.0-rc.1", yes=["2.0.0-rc.1"], no=["1.5.0-a"])
        self.check("1.2.3-beta.1 - 2", yes=["1.2.3-beta.2"], no=["1.5.0-a"])
        self.check("<1.2.3-z", yes=["1.2.3-a"], no=["1.2.2-a"])

    def test_invalid_range(self):
        for r in ["1.2-beta", "1.x.3", "1.2.x-beta", "^1.2", "~1", "^1.x", "^*", "> 1.0.0", ">= 1",
                  "01.2.3", "1.02", "a", "1.2.3 -", "- 1.2.3", "1.0.0 - 2.0.0 - 3.0.0",
                  "1.0.0 - 2.0.0 3.0.0", ">=1.0.0 - 2.0.0", "==1.0.0", "1.2.3-01", "^^1.2.3",
                  "1.2.3 || x.1", "v1.2.3", "1.2.3+", "=>1.0.0"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)

    def test_version_arg(self):
        self.assertTrue(satisfies(V("1.2.3"), "^1.0.0"))
        with self.assertRaises(ValueError):
            satisfies("1.2", "*")
        with self.assertRaises(ValueError):
            satisfies("1.2.3", "bad")


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "junk", "1.5.0+b", "1.5.0+a", "2.0.0", "1.9.0-beta", "v1.1.0"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.5.0+b")
        self.assertEqual(max_satisfying(vs, "*"), "2.0.0")
        self.assertIsNone(max_satisfying(vs, ">=3"))
        self.assertIsNone(max_satisfying([], "*"))
        with self.assertRaises(ValueError):
            max_satisfying([], "1.x.3")

    def test_bare_string_rejected(self):
        with self.assertRaises(TypeError):
            max_satisfying("1.0.0", "*")
        with self.assertRaises(TypeError):
            sort_versions("1.0.0")

    def test_sort_versions(self):
        vs = ["1.0.0+z", "1.0.0-rc.1", "0.9.0", "1.0.0+a", "1.0.0"]
        self.assertEqual(sort_versions(vs), ["0.9.0", "1.0.0-rc.1", "1.0.0+z", "1.0.0+a", "1.0.0"])
        self.assertEqual(vs[0], "1.0.0+z")
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])


class EdgeTests(unittest.TestCase):
    def test_whitespace_and_hyphen_edges(self):
        self.assertTrue(satisfies("1.5.0", " \t>=1.0.0 \n <2.0.0 "))
        self.assertTrue(satisfies("1.5.0", "1.0.0 - 2.0.0 || 9.0.0"))
        self.assertTrue(satisfies("0.5.0", "* - 1"))
        self.assertFalse(satisfies("1.0.0", "<1.0.0-0"))

    def test_prerelease_ordering_in_max_satisfying(self):
        vs = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-beta"]
        self.assertEqual(max_satisfying(vs, ">=1.0.0-alpha"), "1.0.0-beta")
        self.assertIsNone(max_satisfying(vs, ">=1.0.0"))

    def test_roundtrip(self):
        for s in ["0.0.0", "1.2.3-0", "1.2.3-a.0.b-c+001.x", "10.20.30+meta"]:
            self.assertEqual(str(V(s)), s)

    def test_numeric_vs_text_prerelease(self):
        self.assertLess(V("1.0.0-2"), V("1.0.0-10"))
        self.assertLess(V("1.0.0-10"), V("1.0.0-1a"))
        self.assertLess(V("1.0.0-Z"), V("1.0.0-a"))

    def test_prerelease_rule_per_set(self):
        # the prerelease comparator must be in the same set as the matching bounds
        self.assertFalse(satisfies("1.2.3-beta", "1.2.3-alpha || >=1.0.0"))
        self.assertTrue(satisfies("1.2.3-beta", "1.2.3-beta || >=1.0.0"))
        self.assertFalse(satisfies("1.2.3-beta", ">=1.2.3-alpha <1.2.3-beta"))

    def test_sort_stable_many_equal(self):
        vs = [f"1.0.0+{i}" for i in range(10, 0, -1)] + ["0.1.0"]
        self.assertEqual(sort_versions(vs), ["0.1.0"] + vs[:-1])

    def test_hyphen_partial_lower_with_wildcard(self):
        self.assertTrue(satisfies("1.0.0", "1.x - 2.x"))
        self.assertTrue(satisfies("2.9.9", "1.x - 2.x"))
        self.assertFalse(satisfies("3.0.0", "1.x - 2.x"))

    def test_caret_zero_minor_prerelease_bound(self):
        self.assertTrue(satisfies("0.0.3", "^0.0.3"))
        self.assertFalse(satisfies("0.0.4-0", "^0.0.3"))
        self.assertFalse(satisfies("0.3.0-0", "^0.2.3-0"))

    def test_tilde_prerelease_lower_bound(self):
        self.assertTrue(satisfies("1.2.3-rc.2", "~1.2.3-rc.1"))
        self.assertFalse(satisfies("1.2.3-rc.0", "~1.2.3-rc.1"))
        self.assertFalse(satisfies("1.3.0-0", "~1.2.3-rc.1"))

    def test_equal_sign_and_build_in_range(self):
        self.assertTrue(satisfies("1.2.3", "=1.2.3+anything"))
        self.assertTrue(satisfies("1.2.3+x", ">=1.2.3+y <=1.2.3"))

    def test_comparison_operators_on_partials(self):
        self.assertTrue(satisfies("0.9.9", "<1"))
        self.assertFalse(satisfies("1.0.0", "<1"))
        self.assertTrue(satisfies("1.0.0", ">=1.x"))
        self.assertTrue(satisfies("5.0.0", "<=*"))

    def test_version_object_accepted_by_satisfies(self):
        self.assertTrue(satisfies(V("1.0.0-beta"), ">=1.0.0-alpha"))
        self.assertFalse(satisfies(V("1.0.0-beta"), ">=0.9.0"))

    def test_immutable(self):
        with self.assertRaises(AttributeError):
            V("1.0.0").major = 2
        with self.assertRaises(AttributeError):
            del V("1.0.0").major

    def test_only_ascii_whitespace_separates(self):
        for r in ["1.0.0 <2.0.0", ">=1.0.0\x1c<2.0.0"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)


if __name__ == "__main__":
    unittest.main()
