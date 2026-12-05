import unittest

from semver import Version

VALID = [
    "0.0.0",
    "1.2.3",
    "10.20.30",
    "1.0.0-alpha",
    "1.0.0-0A.is.legal",
    "1.0.0-x-y-z.--",
    "1.0.0-alpha.01A",
    "1.0.0+001",
    "1.0.0+21AF26D3----117B344092BD",
    "1.0.0-rc.1+build.1",
    "2.0.0-0",
]

INVALID = [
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
    "-1.2.3",
    "1.2.3-",
    "1.2.3-01",
    "1.2.3-alpha.01",
    "1.2.3-a..b",
    "1.2.3-.a",
    "1.2.3+",
    "1.2.3+a..b",
    "1.2.3+a_b",
    "1.2.3-a_b",
    "1.2.3 - beta",
    "1.2.3-beta+",
    "1.2.3+build!",
    "1.2.a",
]


class ParseTests(unittest.TestCase):
    def test_attributes(self):
        version = Version.parse("1.2.3-alpha.1+build.5")
        self.assertEqual((version.major, version.minor, version.patch), (1, 2, 3))
        self.assertEqual(version.prerelease, ("alpha", 1))
        self.assertEqual(version.build, ("build", "5"))

    def test_release_has_empty_prerelease_and_build(self):
        version = Version.parse("4.5.6")
        self.assertEqual(version.prerelease, ())
        self.assertEqual(version.build, ())

    def test_build_identifiers_may_have_leading_zeros(self):
        self.assertEqual(Version.parse("1.0.0+001.01").build, ("001", "01"))

    def test_numeric_prerelease_identifiers_become_ints(self):
        self.assertEqual(Version.parse("1.0.0-0.3.7").prerelease, (0, 3, 7))

    def test_valid_strings_parse_and_round_trip(self):
        for text in VALID:
            with self.subTest(text=text):
                self.assertEqual(str(Version.parse(text)), text)

    def test_invalid_strings_raise_value_error(self):
        for text in INVALID:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_non_string_raises_value_error(self):
        for value in (None, 1, 1.0, ["1.2.3"]):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    Version.parse(value)

    def test_direct_construction_is_validated(self):
        self.assertEqual(str(Version(1, 2, 3, ("alpha", 1), ("b",))), "1.2.3-alpha.1+b")
        for args in (
            (-1, 0, 0),
            (1.0, 0, 0),
            (True, 0, 0),
            (1, 2, 3, ("",)),
            (1, 2, 3, ("a b",)),
            (1, 2, 3, (-1,)),
            (1, 2, 3, (), ("",)),
            (1, 2, 3, (), ("a+b",)),
        ):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    Version(*args)

    def test_constructed_numeric_prerelease_string_matches_parse(self):
        built = Version(1, 0, 0, ("10",))
        parsed = Version.parse("1.0.0-10")
        self.assertEqual(built, parsed)
        self.assertEqual(hash(built), hash(parsed))
        self.assertEqual(built.prerelease, (10,))
        self.assertLess(built, Version.parse("1.0.0-alpha"))

    def test_constructor_rejects_bad_identifiers_and_bare_strings(self):
        for args in (
            (1, 0, 0, ("01",)),
            (1, 0, 0, "beta"),
            (1, 0, 0, (), "b1"),
        ):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    Version(*args)

    def test_copy_and_pickle_round_trip(self):
        import copy
        import pickle

        version = Version.parse("1.2.3-rc.1+build.9")
        self.assertEqual(copy.deepcopy(version), version)
        self.assertEqual(str(pickle.loads(pickle.dumps(version))), "1.2.3-rc.1+build.9")

    def test_cannot_delete_attributes(self):
        version = Version.parse("1.2.3")
        with self.assertRaises(AttributeError):
            del version.prerelease

    def test_is_immutable(self):
        version = Version.parse("1.2.3")
        with self.assertRaises(AttributeError):
            version.major = 9


class OrderingTests(unittest.TestCase):
    def assertStrictlyIncreasing(self, texts):
        versions = [Version.parse(text) for text in texts]
        for i, low in enumerate(versions):
            for high in versions[i + 1:]:
                self.assertTrue(low < high, f"{low} < {high}")
                self.assertTrue(low <= high)
                self.assertTrue(high > low)
                self.assertTrue(high >= low)
                self.assertTrue(low != high)
                self.assertFalse(low == high)

    def test_semver_spec_precedence_chain(self):
        self.assertStrictlyIncreasing([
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
        ])

    def test_numeric_prerelease_identifiers_are_numeric_and_lower_than_text(self):
        self.assertStrictlyIncreasing(["1.0.0-2", "1.0.0-10", "1.0.0-alpha"])

    def test_core_numbers_compare_numerically(self):
        self.assertStrictlyIncreasing(["1.9.9", "1.10.0", "2.0.0"])

    def test_prerelease_is_lower_than_release_of_same_core(self):
        self.assertTrue(Version.parse("1.0.0-0") < Version.parse("1.0.0"))

    def test_build_is_ignored_for_equality_and_ordering(self):
        a = Version.parse("1.0.0+a")
        b = Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertFalse(a < b)
        self.assertFalse(b < a)
        self.assertTrue(a <= b and a >= b)
        self.assertFalse(a != b)

    def test_hash_consistent_with_equality(self):
        a = Version.parse("1.0.0+a")
        b = Version.parse("1.0.0+b")
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b, Version.parse("1.0.0")}), 1)

    def test_not_equal_to_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")

    def test_repr_shows_canonical_text(self):
        self.assertEqual(repr(Version.parse("1.0.0-rc.1")), "Version('1.0.0-rc.1')")


if __name__ == "__main__":
    unittest.main()
