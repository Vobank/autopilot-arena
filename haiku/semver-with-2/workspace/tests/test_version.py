import unittest

from semver import Version


class ParseTests(unittest.TestCase):
    def test_valid_versions_round_trip(self):
        for text in [
            "0.0.0",
            "1.2.3",
            "10.20.30",
            "1.2.3-alpha",
            "1.2.3-alpha.1",
            "1.2.3-0.3.7",
            "1.2.3-0a.x-y",
            "1.0.0-x-y-z.--",
            "1.2.3+build.5",
            "1.2.3+001",
            "1.2.3-beta+exp.sha.5114f85",
        ]:
            with self.subTest(text=text):
                self.assertEqual(str(Version.parse(text)), text)

    def test_invalid_versions_raise(self):
        for text in [
            "",
            "1",
            "1.2",
            "1.2.3.4",
            "01.2.3",
            "1.02.3",
            "1.2.03",
            "-1.2.3",
            "+1.2.3",
            "v1.2.3",
            " 1.2.3",
            "1.2.3 ",
            "1.2.3\n",
            "1.2.3-",
            "1.2.3+",
            "1.2.3-01",
            "1.2.3-a..b",
            "1.2.3-.a",
            "1.2.3+a..b",
            "1.2.3-a+b+c",
            "1.2.3-a_b",
            "1.2.3+build!",
            "1.2.3-beta+",
            "1.x.3",
            "a.b.c",
        ]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_non_string_raises_type_error(self):
        with self.assertRaises(TypeError):
            Version.parse(123)

    def test_attributes(self):
        v = Version.parse("1.2.3-alpha.1.x+b1.02")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "x"))
        self.assertEqual(v.build, ("b1", "02"))

    def test_attributes_are_read_only(self):
        v = Version.parse("1.2.3")
        with self.assertRaises(AttributeError):
            v.major = 2

    def test_repr_is_parseable_hint(self):
        self.assertEqual(repr(Version.parse("1.2.3-rc.1")), "Version.parse('1.2.3-rc.1')")


class OrderingTests(unittest.TestCase):
    def test_semver_spec_precedence_chain(self):
        chain = [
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
        versions = [Version.parse(t) for t in chain]
        for lower, higher in zip(versions, versions[1:]):
            with self.subTest(lower=str(lower), higher=str(higher)):
                self.assertLess(lower, higher)
                self.assertGreater(higher, lower)
                self.assertLessEqual(lower, higher)
                self.assertGreaterEqual(higher, lower)
                self.assertNotEqual(lower, higher)

    def test_numeric_identifiers_compare_numerically(self):
        self.assertLess(Version.parse("1.0.0-2"), Version.parse("1.0.0-10"))

    def test_numeric_lower_than_alphanumeric(self):
        self.assertLess(Version.parse("1.0.0-9"), Version.parse("1.0.0-a"))

    def test_build_is_ignored_for_order_and_equality(self):
        a = Version.parse("1.0.0+build.1")
        b = Version.parse("1.0.0+build.2")
        self.assertEqual(a, b)
        self.assertFalse(a != b)
        self.assertFalse(a < b)
        self.assertTrue(a <= b)
        self.assertTrue(a >= b)
        self.assertEqual(hash(a), hash(b))

    def test_equal_versions_hash_alike_in_sets(self):
        self.assertEqual(len({Version.parse("1.2.3+a"), Version.parse("1.2.3+b"), Version.parse("1.2.3")}), 1)

    def test_comparison_with_other_types_is_not_equal_and_raises_for_order(self):
        v = Version.parse("1.2.3")
        self.assertNotEqual(v, "1.2.3")
        self.assertFalse(v == "1.2.3")
        with self.assertRaises(TypeError):
            v < "1.2.4"  # noqa: B015


if __name__ == "__main__":
    unittest.main()
