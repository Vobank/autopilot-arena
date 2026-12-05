import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_core_only(self):
        v = Version.parse("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())
        self.assertEqual(str(v), "1.2.3")

    def test_zero_is_fine(self):
        self.assertEqual(str(Version.parse("0.0.0")), "0.0.0")

    def test_prerelease_and_build_attributes(self):
        v = Version.parse("1.0.0-alpha.1.x-y+build.01.a-b")
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y"))
        self.assertEqual(v.build, ("build", "01", "a-b"))

    def test_numeric_identifier_types(self):
        self.assertEqual(Version.parse("1.0.0-0.10.01a").prerelease, (0, 10, "01a"))

    def test_round_trip(self):
        for text in ["1.2.3", "1.2.3-rc.1", "1.2.3+sha.01", "0.0.0-0-a+b-c.d"]:
            self.assertEqual(str(Version.parse(text)), text)

    def test_invalid(self):
        bad = [
            "", "1", "1.2", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n",
            "01.2.3", "1.02.3", "1.2.03", "-1.2.3", "1.2.3-", "1.2.3+",
            "1.2.3-01", "1.2.3-alpha..1", "1.2.3-.a", "1.2.3-a.", "1.2.3+a..b",
            "1.2.3-a_b", "1.2.3+a+b", "1.2.3-α", "1.2.3+", "1.2.3-a+",
            "1.2.3-0.01", "1.2.3+a b", "1.2.3-a.01.00b-.", "1.2.3+a..",
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_non_string_is_invalid(self):
        with self.assertRaises(ValueError):
            Version.parse(None)

    def test_build_may_have_leading_zeros(self):
        self.assertEqual(str(Version.parse("1.0.0+001")), "1.0.0+001")


class OrderingTests(unittest.TestCase):
    def lt(self, a, b):
        return Version.parse(a) < Version.parse(b)

    def test_core_precedence(self):
        self.assertTrue(self.lt("1.2.3", "1.2.4"))
        self.assertTrue(self.lt("1.9.0", "1.10.0"))
        self.assertTrue(self.lt("1.99.99", "2.0.0"))

    def test_prerelease_is_lower(self):
        self.assertTrue(self.lt("1.0.0-alpha", "1.0.0"))
        self.assertTrue(self.lt("1.0.0-0", "1.0.0"))

    def test_semver_spec_example(self):
        order = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                 "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0"]
        for a, b in zip(order, order[1:]):
            with self.subTest(a=a, b=b):
                self.assertTrue(self.lt(a, b))
                self.assertFalse(self.lt(b, a))

    def test_numeric_identifiers_below_alphanumeric(self):
        self.assertTrue(self.lt("1.0.0-1", "1.0.0-a"))
        self.assertTrue(self.lt("1.0.0-9", "1.0.0-10"))
        self.assertTrue(self.lt("1.0.0-a", "1.0.0-b"))
        self.assertTrue(self.lt("1.0.0-A", "1.0.0-a"))  # ASCII order

    def test_longer_prerelease_is_higher_when_prefix_equal(self):
        self.assertTrue(self.lt("1.0.0-a", "1.0.0-a.0"))

    def test_all_six_operators(self):
        a, b = Version.parse("1.0.0-a"), Version.parse("1.0.0")
        self.assertTrue(a < b)
        self.assertTrue(a <= b)
        self.assertFalse(a > b)
        self.assertFalse(a >= b)
        self.assertTrue(b > a)
        self.assertTrue(b >= a)
        self.assertTrue(a != b)
        self.assertFalse(a == b)

    def test_build_ignored_for_equality_and_order(self):
        a = Version.parse("1.0.0+a")
        b = Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertFalse(a < b)
        self.assertFalse(a > b)
        self.assertLessEqual(a, b)
        self.assertGreaterEqual(a, b)

    def test_hash_consistent_with_equality(self):
        self.assertEqual(hash(Version.parse("1.0.0+a")), hash(Version.parse("1.0.0+b")))
        self.assertEqual(len({Version.parse("1.0.0-rc.1+x"), Version.parse("1.0.0-rc.1")}), 1)

    def test_comparison_with_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.0"


class SortVersionsTests(unittest.TestCase):
    def test_sorts_by_precedence(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0", "1.0.0-beta", "2.0.0"]),
            ["0.9.0", "1.0.0-beta", "1.0.0-rc.1", "1.0.0", "2.0.0"],
        )

    def test_equal_precedence_keeps_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0", "1.0.0+a"]),
            ["1.0.0+b", "1.0.0", "1.0.0+a"],
        )

    def test_returns_strings_as_given(self):
        self.assertEqual(sort_versions(["1.0.0+x", "0.1.0"]), ["0.1.0", "1.0.0+x"])

    def test_empty(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "nope"])


if __name__ == "__main__":
    unittest.main()
