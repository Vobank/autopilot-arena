import unittest

from semver import Version, max_satisfying, satisfies, sort_versions


class ParseTests(unittest.TestCase):
    def test_valid_roundtrip(self):
        for s in ["0.0.0", "1.2.3", "1.2.3-alpha.1", "1.2.3+b.01", "1.0.0-0.a-b+x-y",
                  "10.20.30-rc.1+build.5"]:
            self.assertEqual(str(Version.parse(s)), s)

    def test_invalid(self):
        for s in ["", "1", "1.2", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n", "01.2.3", "1.02.3",
                  "1.2.03", "1.2.3-", "1.2.3+", "1.2.3-01", "1.2.3-a..b", "1.2.3-a.", "1.2.3+a..b",
                  "1.2.3-a_b", "1.2.3.4", "-1.2.3", "1.2.3-é", "١.٢.٣"]:
            with self.assertRaises(ValueError, msg=s):
                Version.parse(s)

    def test_attributes(self):
        v = Version.parse("1.2.3-alpha.7.0x+001.b")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 7, "0x"))
        self.assertEqual(v.build, ("001", "b"))

    def test_build_leading_zeros_ok(self):
        self.assertEqual(Version.parse("1.0.0+001").build, ("001",))


class OrderTests(unittest.TestCase):
    def test_spec_chain(self):
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                 "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0",
                 "2.0.0", "10.0.0"]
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
        self.check(">1.2.3", ["1.2.4"], ["1.2.3", "1.2.3+b"])
        self.check(">=1.2.3", ["1.2.3", "2.0.0"], ["1.2.2"])
        self.check("<1.2.3", ["1.2.2"], ["1.2.3"])
        self.check("<=1.2.3", ["1.2.3"], ["1.2.4"])
        self.check("=1.2.3", ["1.2.3+x"], ["1.2.4"])
        self.check("1.2.3", ["1.2.3"], ["1.2.4"])

    def test_any(self):
        self.check("", ["0.0.0", "9.9.9"])
        self.check("   ", ["1.0.0"])
        self.check("*", ["1.0.0"])
        self.check("x", ["1.0.0"])
        self.check("X", ["1.0.0"])
        self.check("1.0.0 ||", ["5.0.0"])
        self.check(">=*", ["1.0.0"])
        self.check("<=*", ["1.0.0"])
        self.check("<*", [], ["0.0.0", "1.0.0"])
        self.check(">*", [], ["0.0.0", "1.0.0"])

    def test_partial(self):
        self.check("1.2", ["1.2.0", "1.2.9"], ["1.3.0", "1.1.9", "1.3.0-beta"])
        self.check("1", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.9"])
        self.check("1.x", ["1.5.0"], ["2.0.0"])
        self.check("1.2.*", ["1.2.5"], ["1.3.0"])
        self.check("=1.2", ["1.2.5"], ["1.3.0"])
        self.check(">=1.2", ["1.2.0"], ["1.1.9"])
        self.check(">1.2", ["1.3.0"], ["1.2.9"])
        self.check(">1", ["2.0.0"], ["1.9.9"])
        self.check("<1.2", ["1.1.9"], ["1.2.0"])
        self.check("<=1.2", ["1.2.9"], ["1.3.0"])
        self.check("<=1", ["1.9.9"], ["2.0.0"])
        self.check("<1", ["0.9.9"], ["1.0.0"])

    def test_caret_tilde(self):
        self.check("^1.2.3", ["1.2.3", "1.9.0"], ["2.0.0", "1.2.2"])
        self.check("^0.2.3", ["0.2.9"], ["0.3.0", "0.2.2"])
        self.check("^0.0.3", ["0.0.3"], ["0.0.4", "0.0.2"])
        self.check("~1.2.3", ["1.2.9"], ["1.3.0", "1.2.2"])
        self.check("^1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.3", "1.5.0"],
                   ["1.2.3-beta.1", "1.2.4-beta.1", "2.0.0"])

    def test_hyphen(self):
        self.check("1.2.3 - 2.3.4", ["1.2.3", "2.3.4"], ["2.3.5", "1.2.2"])
        self.check("1.2 - 2.3.4", ["1.2.0"], ["1.1.9"])
        self.check("1.2.3 - 2.3", ["2.3.9"], ["2.4.0"])
        self.check("1.2.3 - 2", ["2.9.9"], ["3.0.0"])
        self.check("1.2.3 - 2 || 5", ["5.1.0", "2.0.0"], ["4.0.0"])

    def test_or_and(self):
        self.check(">=1.0.0 <2.0.0 || >=3.0.0", ["1.5.0", "3.1.0"], ["2.5.0"])
        self.check(">=1.0.0   <1.5.0", ["1.2.0"], ["1.5.0"])

    def test_prerelease(self):
        self.check(">1.2.3", [], ["1.2.4-beta", "1.2.3-beta"])
        self.check(">1.2.3-beta.1", ["1.2.3-beta.2", "1.2.3"], ["1.2.4-beta"])
        self.check(">1.2.3-alpha.3", ["1.2.3-alpha.9"], ["3.4.5-alpha.9"])
        self.check("*", [], ["1.0.0-beta"])
        self.check(">=1.0.0-beta <2.0.0 || 3.0.0", ["1.0.0-rc.1"], ["2.0.0-beta", "3.0.0-beta"])
        self.check("1.0.0-beta - 2.0.0", ["1.0.0-beta", "1.0.0-rc"], ["1.5.0-beta"])

    def test_invalid_ranges(self):
        for r in ["1.2-beta", "1.x.3", "^1.2", "~1", "^", ">= 1.2.3", "> 1.2.3", "v1.2.3",
                  "1.2.3 -", "- 1.2.3", "1.2.3 - 2.0.0 3.0.0", "1.2.3 -2.0.0", ">=>1.0.0",
                  "1.2.3.4", "01.2.3", "a", "|", "===1.0.0", ">1.x.3", "1.2.3 - >2",
                  "^1.x", "x.2"]:
            with self.assertRaises(ValueError, msg=r):
                satisfies("1.0.0", r)

    def test_invalid_version(self):
        with self.assertRaises(ValueError):
            satisfies("1.0", "*")

    def test_accepts_version_object(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))


class EdgeTests(unittest.TestCase):
    def test_wildcard_forms(self):
        for r in ["x.x.x", "1.X", "*.*", "1.x.x", "=*", "=x", "1.2.X"]:
            self.assertTrue(satisfies("1.2.3", r), r)
        self.assertTrue(satisfies("1.2.3", "x.x.x"))
        self.assertTrue(satisfies("1.2.3", "1.X"))
        self.assertFalse(satisfies("2.2.3", "1.x.x"))

    def test_hyphen_wildcards(self):
        self.assertTrue(satisfies("0.0.1", "* - 2"))
        self.assertTrue(satisfies("99.0.0", "1 - *"))
        self.assertFalse(satisfies("0.9.0", "1 - *"))

    def test_zero_versions(self):
        self.assertTrue(satisfies("0.0.0", "^0.0.0"))
        self.assertFalse(satisfies("0.0.1", "^0.0.0"))
        self.assertTrue(satisfies("0.0.0", "0"))

    def test_hash_and_set(self):
        self.assertEqual(hash(Version.parse("1.0.0-a+x")), hash(Version.parse("1.0.0-a+y")))
        self.assertNotEqual(Version.parse("1.0.0-a"), Version.parse("1.0.0"))

    def test_copy_and_pickle(self):
        import copy, pickle
        v = Version.parse("1.2.3-a.1+b")
        for w in (copy.copy(v), copy.deepcopy(v), pickle.loads(pickle.dumps(v))):
            self.assertEqual(str(w), str(v))

    def test_immutable(self):
        v = Version.parse("1.0.0")
        with self.assertRaises(AttributeError):
            del v.major
        with self.assertRaises(AttributeError):
            Version.parse("1.0.0").major = 2


class HelperTests(unittest.TestCase):
    def test_max_satisfying(self):
        vs = ["1.0.0", "1.5.0", "bogus", "2.0.0", "1.9.0+x", "1.2.3-beta"]
        self.assertEqual(max_satisfying(vs, "^1.0.0"), "1.9.0+x")
        self.assertIsNone(max_satisfying(vs, ">=3"))
        self.assertIsNone(max_satisfying([], "*"))
        with self.assertRaises(ValueError):
            max_satisfying(vs, "^1")

    def test_sort_versions(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0-rc.1", "0.9.0", "1.0.0+a", "1.0.0"]),
            ["0.9.0", "1.0.0-rc.1", "1.0.0+b", "1.0.0+a", "1.0.0"],
        )
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "nope"])


if __name__ == "__main__":
    unittest.main()
