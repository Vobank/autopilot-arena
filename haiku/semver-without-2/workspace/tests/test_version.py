import unittest

from semver import Version


class ParseTests(unittest.TestCase):
    def test_core(self):
        v = Version.parse("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())

    def test_zero_components_allowed(self):
        self.assertEqual(str(Version.parse("0.0.0")), "0.0.0")

    def test_prerelease_and_build(self):
        v = Version.parse("1.0.0-alpha.1.0a.-x+build.01.x-y")
        self.assertEqual(v.prerelease, ("alpha", 1, "0a", "-x"))
        self.assertEqual(v.build, ("build", "01", "x-y"))

    def test_numeric_prerelease_is_int(self):
        self.assertEqual(Version.parse("1.0.0-0").prerelease, (0,))
        self.assertEqual(Version.parse("1.0.0-10").prerelease, (10,))

    def test_build_may_have_leading_zeros(self):
        self.assertEqual(Version.parse("1.0.0+001").build, ("001",))

    def test_round_trip(self):
        for text in ["1.2.3", "1.0.0-rc.1", "1.0.0+exp.sha.5114f85", "0.0.0-0.3.7+x"]:
            self.assertEqual(str(Version.parse(text)), text)

    def test_invalid(self):
        bad = [
            "", "1", "1.2", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n", "01.2.3", "1.02.3",
            "1.2.03", "1.2.3.4", "1.2.-3", "-1.2.3", "1.2.3-", "1.2.3-01", "1.2.3-alpha..1",
            "1.2.3-.a", "1.2.3+", "1.2.3+a..b", "1.2.3+a_b", "1.2.3-α", "1.2.3-a b",
            "1.2.3-1.01", "1.2.3+a-b+c", "1.2.3\n",
        ]
        for text in bad:
            with self.subTest(text=text), self.assertRaises(ValueError):
                Version.parse(text)

    def test_non_ascii_digits_rejected(self):
        with self.assertRaises(ValueError):
            Version.parse("１.2.3")


class OrderingTests(unittest.TestCase):
    def assertOrder(self, *texts):
        """Each text must be strictly lower than the next one."""
        versions = [Version.parse(t) for t in texts]
        for lo, hi in zip(versions, versions[1:]):
            self.assertLess(lo, hi)
            self.assertGreater(hi, lo)
            self.assertLessEqual(lo, hi)
            self.assertGreaterEqual(hi, lo)
            self.assertNotEqual(lo, hi)

    def test_spec_example_chain(self):
        self.assertOrder(
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
            "2.0.0",
            "2.1.0",
            "2.1.1",
        )

    def test_numeric_compared_numerically(self):
        self.assertOrder("1.2.9", "1.2.10", "1.10.0", "2.0.0")

    def test_prerelease_below_release(self):
        self.assertOrder("1.0.0-0", "1.0.0")

    def test_numeric_identifier_below_alpha(self):
        self.assertOrder("1.0.0-1", "1.0.0-a")

    def test_ascii_order_for_alpha(self):
        self.assertOrder("1.0.0-A", "1.0.0-a")  # uppercase sorts before lowercase
        self.assertOrder("1.0.0-alpha-b", "1.0.0-alpha-c")

    def test_longer_prerelease_higher_when_prefix_equal(self):
        self.assertOrder("1.0.0-a", "1.0.0-a.0")

    def test_numeric_prerelease_is_numeric_not_lexical(self):
        self.assertOrder("1.0.0-alpha.2", "1.0.0-alpha.10")

    def test_build_ignored_for_equality_and_hash(self):
        a = Version.parse("1.0.0+build.1")
        b = Version.parse("1.0.0+build.2")
        c = Version.parse("1.0.0")
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertFalse(a < b)
        self.assertFalse(a > b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(hash(a), hash(c))
        self.assertEqual(len({a, b, c}), 1)

    def test_equality_with_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.0"

    def test_immutable(self):
        v = Version.parse("1.0.0")
        with self.assertRaises(AttributeError):
            v.major = 2


if __name__ == "__main__":
    unittest.main()
