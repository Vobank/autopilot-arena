import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_core(self):
        v = Version.parse("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())
        self.assertEqual(str(Version.parse("0.0.0")), "0.0.0")

    def test_prerelease_and_build_round_trip(self):
        for text in ["1.0.0-alpha", "1.0.0-alpha.1.x-y", "1.0.0+build.01", "1.0.0-rc.1+sha.5114f85"]:
            self.assertEqual(str(Version.parse(text)), text)

    def test_prerelease_attribute_types(self):
        v = Version.parse("1.0.0-alpha.1.beta-2")
        self.assertEqual(v.prerelease, ("alpha", 1, "beta-2"))
        self.assertEqual(Version.parse("1.0.0+01.a").build, ("01", "a"))

    def test_invalid(self):
        bad = [
            "", "1", "1.2", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n",
            "01.2.3", "1.02.3", "1.2.03", "1.2.3-", "1.2.3+", "1.2.3-01", "1.2.3-a..b",
            "1.2.3-a.", "1.2.3+a..b", "1.2.3+a+b", "1.2.3-α", "+1.2.3", "-1.2.3",
            "1.2.3-beta+", "1.-2.3", None, 123,
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_build_may_have_leading_zeros(self):
        Version.parse("1.2.3+001")

    def test_constructor_validates_components(self):
        self.assertEqual(str(Version(1, 2, 3, ("rc", "1"), ("001",))), "1.2.3-rc.1+001")
        bad = [
            dict(major=-1, minor=0, patch=0),
            dict(major=1, minor="2", patch=0),
            dict(major=True, minor=0, patch=0),
            dict(major=1, minor=0, patch=0, prerelease=("01",)),
            dict(major=1, minor=0, patch=0, prerelease=("a..b",)),
            dict(major=1, minor=0, patch=0, prerelease=(1,)),
            dict(major=1, minor=0, patch=0, build=("a+b",)),
        ]
        for kwargs in bad:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    Version(**kwargs)


class OrderingTests(unittest.TestCase):
    def assertOrder(self, *texts):
        """Each text is strictly lower than the next one."""
        for low, high in zip(texts, texts[1:]):
            with self.subTest(low=low, high=high):
                a, b = Version.parse(low), Version.parse(high)
                self.assertTrue(a < b)
                self.assertTrue(a <= b)
                self.assertTrue(b > a)
                self.assertTrue(b >= a)
                self.assertFalse(a > b)
                self.assertFalse(a >= b)
                self.assertNotEqual(a, b)

    def test_spec_example_chain(self):
        self.assertOrder(
            "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
            "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0",
        )

    def test_numeric_part_is_numeric(self):
        self.assertOrder("1.9.0", "1.10.0", "2.0.0")
        self.assertOrder("1.0.9", "1.0.10")

    def test_numeric_identifiers_lower_than_alphanumeric(self):
        self.assertOrder("1.0.0-1", "1.0.0-a")
        self.assertOrder("1.0.0-9", "1.0.0-10a")

    def test_ascii_order_for_non_numeric(self):
        self.assertOrder("1.0.0-A", "1.0.0-a", "1.0.0-b")

    def test_longer_prerelease_is_higher_when_prefix_equal(self):
        self.assertOrder("1.0.0-a", "1.0.0-a.0")

    def test_build_is_ignored(self):
        a = Version.parse("1.0.0+build1")
        b = Version.parse("1.0.0+build2")
        self.assertEqual(a, b)
        self.assertFalse(a < b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(a, Version.parse("1.0.0"))

    def test_hash_consistent_with_equality_in_sets(self):
        self.assertEqual(len({Version.parse("1.0.0-a+x"), Version.parse("1.0.0-a+y")}), 1)

    def test_comparison_with_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.0"

    def test_immutable(self):
        v = Version.parse("1.0.0")
        with self.assertRaises(AttributeError):
            v.major = 2

    def test_repr_round_trip(self):
        v = Version.parse("1.0.0-rc.1")
        self.assertEqual(repr(v), "Version.parse('1.0.0-rc.1')")


class SortTests(unittest.TestCase):
    def test_sort_by_precedence(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0", "1.0.0-beta", "1.0.0-alpha"]),
            ["0.9.0", "1.0.0-alpha", "1.0.0-beta", "1.0.0-rc.1", "1.0.0"],
        )

    def test_equal_precedence_keeps_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0+a", "0.1.0", "1.0.0"]),
            ["0.1.0", "1.0.0+b", "1.0.0+a", "1.0.0"],
        )

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])

    def test_empty(self):
        self.assertEqual(sort_versions([]), [])

    def test_bare_string_is_rejected(self):
        with self.assertRaises(ValueError):
            sort_versions("1.0.0")


if __name__ == "__main__":
    unittest.main()
