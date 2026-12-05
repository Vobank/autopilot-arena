import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_core(self):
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

    def test_round_trip(self):
        for text in ["1.2.3", "1.0.0-rc.1", "1.0.0+20130313", "2.0.0-0.3.7+x.y", "1.0.0-0A.is.legal"]:
            self.assertEqual(str(Version.parse(text)), text)

    def test_prerelease_numeric_identifier_is_int(self):
        self.assertEqual(Version.parse("1.0.0-0").prerelease, (0,))

    def invalid(self, *texts):
        for text in texts:
            with self.subTest(text=text), self.assertRaises(ValueError):
                Version.parse(text)

    def test_invalid_versions(self):
        self.invalid(
            "",
            "1",
            "1.2",
            "1.2.3.4",
            "v1.2.3",
            " 1.2.3",
            "1.2.3 ",
            "1.2.3\n",
            "01.2.3",
            "1.02.3",
            "1.2.03",
            "1.2.3-",
            "1.2.3+",
            "1.2.3-01",
            "1.2.3-alpha..1",
            "1.2.3-.alpha",
            "1.2.3-alpha_1",
            "1.2.3+build..1",
            "1.2.3+",
            "-1.2.3",
            "1.2.3-α",
            "1.2.3-beta+bu ild",
        )

    def test_type_error_for_non_string(self):
        with self.assertRaises(TypeError):
            Version.parse(123)


class OrderingTests(unittest.TestCase):
    def test_spec_example_order(self):
        ordered = [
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
        ]
        versions = [Version.parse(t) for t in ordered]
        for lower, higher in zip(versions, versions[1:]):
            with self.subTest(lower=str(lower), higher=str(higher)):
                self.assertLess(lower, higher)
                self.assertLessEqual(lower, higher)
                self.assertGreater(higher, lower)
                self.assertGreaterEqual(higher, lower)
                self.assertNotEqual(lower, higher)

    def test_numeric_core_is_compared_numerically(self):
        self.assertLess(Version.parse("1.9.0"), Version.parse("1.10.0"))

    def test_numeric_prerelease_identifiers_compare_numerically(self):
        self.assertLess(Version.parse("1.0.0-2"), Version.parse("1.0.0-10"))

    def test_numeric_lower_than_alphanumeric(self):
        self.assertLess(Version.parse("1.0.0-9"), Version.parse("1.0.0-a"))

    def test_build_ignored_for_ordering_and_equality(self):
        a = Version.parse("1.0.0+build.1")
        b = Version.parse("1.0.0+build.2")
        c = Version.parse("1.0.0")
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertFalse(a < b)
        self.assertFalse(a != b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(hash(a), hash(c))

    def test_hash_consistent_with_equality(self):
        self.assertEqual(hash(Version.parse("1.0.0-rc.1")), hash(Version.parse("1.0.0-rc.1")))
        self.assertEqual(len({Version.parse("1.0.0"), Version.parse("1.0.0+x")}), 1)

    def test_comparison_with_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.0"

    def test_immutable(self):
        v = Version.parse("1.0.0")
        with self.assertRaises(AttributeError):
            v.major = 2


class SortVersionsTests(unittest.TestCase):
    def test_sorts_ascending(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.9", "1.0.0-alpha", "2.0.0+b"]),
            ["0.9.9", "1.0.0-alpha", "1.0.0-rc.1", "1.0.0", "2.0.0+b"],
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
            sort_versions(["1.0.0", "nope"])


if __name__ == "__main__":
    unittest.main()
