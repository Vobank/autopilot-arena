import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_valid(self):
        for s in ["0.0.0", "1.2.3", "1.2.3-alpha.1", "1.2.3+build.01",
                  "1.2.3-0.x-y.0a+0.1", "10.20.30-rc-1", "1.0.0-0"]:
            self.assertEqual(str(Version.parse(s)), s)

    def test_invalid(self):
        for s in ["", "1", "1.2", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ",
                  "1.2.3\n", "01.2.3", "1.02.3", "1.2.03", "1.2.3-",
                  "1.2.3-01", "1.2.3-a..b", "1.2.3+", "1.2.3+a..b",
                  "1.2.3-a+", "1.2.3-a_b", "-1.2.3", "1.2.3-é", "١.٢.٣",
                  "1.2.3+b+c", "1.2.3-.a"]:
            with self.assertRaises(ValueError, msg=s):
                Version.parse(s)

    def test_non_string(self):
        with self.assertRaises(ValueError):
            Version.parse(None)

    def test_attributes(self):
        v = Version.parse("1.2.3-alpha.7.0b+x.01")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 7, "0b"))
        self.assertEqual(v.build, ("x", "01"))
        self.assertEqual(Version.parse("1.0.0").prerelease, ())
        self.assertEqual(Version.parse("1.0.0").build, ())


class OrderingTests(unittest.TestCase):
    def test_spec_example_chain(self):
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta",
                 "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11",
                 "1.0.0-rc.1", "1.0.0", "2.0.0", "2.1.0", "2.1.1"]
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

    def test_ascii_order(self):
        self.assertLess(Version.parse("1.0.0-B"), Version.parse("1.0.0-a"))

    def test_build_ignored(self):
        a, b = Version.parse("1.0.0+a"), Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b, Version.parse("1.0.0")}), 1)
        self.assertFalse(a < b)
        self.assertTrue(a <= b and a >= b)

    def test_other_types(self):
        v = Version.parse("1.0.0")
        self.assertNotEqual(v, "1.0.0")
        with self.assertRaises(TypeError):
            v < "1.0.0"


class SortTests(unittest.TestCase):
    def test_sort_stable_for_build(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "0.1.0", "1.0.0+a", "1.0.0-rc.1"]),
            ["0.1.0", "1.0.0-rc.1", "1.0.0+b", "1.0.0+a"],
        )

    def test_sort_invalid(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "nope"])

    def test_sort_empty(self):
        self.assertEqual(sort_versions([]), [])


if __name__ == "__main__":
    unittest.main()
