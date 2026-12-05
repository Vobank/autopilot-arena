import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_core_fields(self):
        v = Version.parse("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())

    def test_zero_is_allowed(self):
        self.assertEqual(str(Version.parse("0.0.0")), "0.0.0")

    def test_prerelease_and_build(self):
        v = Version.parse("1.0.0-alpha.1.x-y+build.01.sha")
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y"))
        self.assertEqual(v.build, ("build", "01", "sha"))

    def test_build_may_have_leading_zeros(self):
        self.assertEqual(Version.parse("1.0.0+007").build, ("007",))

    def test_round_trip(self):
        for text in ["1.2.3", "0.0.0-0", "1.0.0-rc.1+exp.sha.5114f85", "2.0.0+b-1"]:
            self.assertEqual(str(Version.parse(text)), text)

    def test_invalid_inputs_raise(self):
        bad = [
            "", "1", "1.2", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n",
            "01.2.3", "1.02.3", "1.2.03", "1.2.3-", "1.2.3+", "1.2.3-01",
            "1.2.3-alpha..1", "1.2.3-.a", "1.2.3+a..b", "1.2.3-a_b", "1.2.3+a+b",
            "-1.2.3", "1.2.-3", "1.2.3-beta+", "1.2.3-α", "١.2.3", None, 123,
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_leading_zero_prerelease_identifier_allowed_when_alphanumeric(self):
        self.assertEqual(Version.parse("1.0.0-01a").prerelease, ("01a",))

    def test_constructor_rejects_negative_components(self):
        with self.assertRaises(ValueError):
            Version(-1, 0, 0)


class OrderingTests(unittest.TestCase):
    def order(self, *texts):
        """Assert the texts are strictly ascending in precedence."""
        versions = [Version.parse(t) for t in texts]
        for lower, higher in zip(versions, versions[1:]):
            self.assertLess(lower, higher)
            self.assertGreater(higher, lower)
            self.assertLessEqual(lower, higher)
            self.assertGreaterEqual(higher, lower)
            self.assertNotEqual(lower, higher)

    def test_semver_spec_example(self):
        self.order(
            "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
            "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0",
        )

    def test_numeric_compared_numerically(self):
        self.order("1.0.0-2", "1.0.0-10")

    def test_numeric_below_alphanumeric(self):
        self.order("1.0.0-99", "1.0.0-a")

    def test_ascii_order_for_strings(self):
        self.order("1.0.0-A", "1.0.0-a")

    def test_longer_prerelease_is_higher_when_prefix_equal(self):
        self.order("1.0.0-a", "1.0.0-a.0")

    def test_major_minor_patch_numeric(self):
        self.order("1.9.0", "1.10.0", "2.0.0")
        self.order("0.0.9", "0.0.10")

    def test_build_ignored_for_equality_and_hash(self):
        a = Version.parse("1.0.0+one")
        b = Version.parse("1.0.0+two")
        self.assertEqual(a, b)
        self.assertFalse(a != b)
        self.assertFalse(a < b)
        self.assertFalse(a > b)
        self.assertTrue(a <= b and a >= b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b}), 1)

    def test_equal_versions_hash_equal(self):
        self.assertEqual(hash(Version.parse("1.2.3-rc.1")), hash(Version.parse("1.2.3-rc.1")))

    def test_comparison_with_non_version_is_not_supported(self):
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.1"  # noqa: B015
        self.assertFalse(Version.parse("1.0.0") == "1.0.0")

    def test_immutable(self):
        v = Version.parse("1.0.0")
        with self.assertRaises(AttributeError):
            v.major = 2  # type: ignore[misc]


class SortVersionsTests(unittest.TestCase):
    def test_sorts_ascending(self):
        self.assertEqual(
            sort_versions(["1.10.0", "1.2.0", "1.2.0-rc.1", "0.9.0"]),
            ["0.9.0", "1.2.0-rc.1", "1.2.0", "1.10.0"],
        )

    def test_equal_precedence_keeps_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0", "1.0.0+a"]),
            ["1.0.0+b", "1.0.0", "1.0.0+a"],
        )

    def test_empty(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "bad"])


if __name__ == "__main__":
    unittest.main()
