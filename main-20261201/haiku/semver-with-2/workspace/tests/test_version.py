import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_core_and_canonical_text(self):
        v = Version.parse("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())
        self.assertEqual(str(v), "1.2.3")

    def test_zero_is_fine(self):
        self.assertEqual(str(Version.parse("0.0.0")), "0.0.0")

    def test_prerelease_and_build_round_trip(self):
        text = "1.0.0-alpha.1.0a-b+exp.sha.5114f85.01"
        v = Version.parse(text)
        self.assertEqual(v.prerelease, ("alpha", 1, "0a-b"))
        self.assertEqual(v.build, ("exp", "sha", "5114f85", "01"))
        self.assertEqual(str(v), text)

    def test_numeric_prerelease_identifiers_are_ints(self):
        self.assertEqual(Version.parse("1.0.0-0").prerelease, (0,))
        self.assertEqual(Version.parse("1.0.0-10.x").prerelease, (10, "x"))

    def test_invalid_versions_raise(self):
        bad = [
            "", "1", "1.2", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n",
            "01.2.3", "1.02.3", "1.2.03", "1.2.3-", "1.2.3+", "1.2.3-01",
            "1.2.3-alpha..1", "1.2.3-.a", "1.2.3+a..b", "1.2.3+", "1.2.3-a+b+c",
            "-1.2.3", "+1.2.3", "1.2.-3", "1.2.3-α", "1.2.3-a_b", "1.2.3+a b",
            "1.2.3-beta+", None, 123,
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_build_identifiers_may_have_leading_zeros(self):
        self.assertEqual(str(Version.parse("1.0.0+001")), "1.0.0+001")

    def test_constructor_builds_equivalent_versions(self):
        self.assertEqual(str(Version(1, 2, 3, ("beta", "2"), ("b",))), "1.2.3-beta.2+b")
        self.assertEqual(Version(1, 2, 3, ("alpha", 1)), Version.parse("1.2.3-alpha.1"))
        with self.assertRaises(ValueError):
            Version(1, 2, 3, "alpha")
        with self.assertRaises(ValueError):
            Version(1, -2, 3)

    def test_attributes_are_read_only(self):
        v = Version.parse("1.2.3")
        with self.assertRaises(AttributeError):
            v.major = 5


class OrderingTests(unittest.TestCase):
    def assertOrder(self, *texts):
        """Each text has strictly lower precedence than the next one."""
        for low, high in zip(texts, texts[1:]):
            a, b = Version.parse(low), Version.parse(high)
            with self.subTest(low=low, high=high):
                self.assertTrue(a < b)
                self.assertTrue(a <= b)
                self.assertTrue(b > a)
                self.assertTrue(b >= a)
                self.assertFalse(a == b)
                self.assertTrue(a != b)

    def test_semver_spec_example_order(self):
        self.assertOrder(
            "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
            "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0",
        )

    def test_core_is_numeric_not_lexical(self):
        self.assertOrder("1.9.0", "1.10.0", "2.0.0")
        self.assertOrder("0.0.9", "0.0.10")

    def test_numeric_prerelease_lower_than_alphanumeric(self):
        self.assertOrder("1.0.0-1", "1.0.0-a")

    def test_prerelease_ascii_order(self):
        self.assertOrder("1.0.0-Z", "1.0.0-a")
        self.assertOrder("1.0.0-alpha-1", "1.0.0-alpha1")

    def test_numeric_prerelease_is_numeric_comparison(self):
        self.assertOrder("1.0.0-2", "1.0.0-10")

    def test_build_is_ignored_for_order_and_equality(self):
        a = Version.parse("1.0.0+build.1")
        b = Version.parse("1.0.0+build.2")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertFalse(a < b)
        self.assertTrue(a <= b)
        self.assertTrue(a >= b)

    def test_hash_consistent_with_equality_in_sets(self):
        values = {Version.parse(t) for t in ["1.0.0", "1.0.0+x", "1.0.0-rc.1", "1.0.0-rc.1+y"]}
        self.assertEqual(len(values), 2)

    def test_comparison_with_other_types_is_not_equal(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.1"


class SortTests(unittest.TestCase):
    def test_sorts_by_precedence(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0", "1.0.0-beta", "2.0.0"]),
            ["0.9.0", "1.0.0-beta", "1.0.0-rc.1", "1.0.0", "2.0.0"],
        )

    def test_equal_precedence_keeps_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0+a", "0.1.0"]),
            ["0.1.0", "1.0.0+b", "1.0.0+a"],
        )

    def test_returns_strings_exactly_as_given(self):
        self.assertEqual(sort_versions(["1.0.0+meta"]), ["1.0.0+meta"])

    def test_empty(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "v2.0.0"])


if __name__ == "__main__":
    unittest.main()
