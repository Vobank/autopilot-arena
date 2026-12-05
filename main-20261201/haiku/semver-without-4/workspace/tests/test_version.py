import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_core_only(self):
        v = Version.parse("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())

    def test_zero_is_fine(self):
        self.assertEqual(Version.parse("0.0.0").core, (0, 0, 0))

    def test_prerelease_mixed_identifiers(self):
        v = Version.parse("1.0.0-alpha.1.x-y.0")
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y", 0))

    def test_build_keeps_strings_with_leading_zeros(self):
        v = Version.parse("1.0.0+001.build-2")
        self.assertEqual(v.build, ("001", "build-2"))

    def test_hyphen_in_prerelease_is_not_a_separator(self):
        self.assertEqual(Version.parse("1.0.0-a-b").prerelease, ("a-b",))

    def test_hyphens_are_allowed_in_identifiers(self):
        self.assertEqual(Version.parse("1.0.0+a-b").build, ("a-b",))
        self.assertEqual(Version.parse("1.2.3--a-").prerelease, ("-a-",))
        self.assertEqual(Version.parse("1.2.3-2.3.4").prerelease, (2, 3, 4))

    def test_invalid(self):
        bad = [
            "", "1", "1.2", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n",
            "01.2.3", "1.02.3", "1.2.03", "1.2.-3", "1.2.+3",
            "1.2.3-", "1.2.3-01", "1.2.3-alpha.01", "1.2.3-a..b", "1.2.3-.a",
            "1.2.3-a_b", "1.2.3-é",
            "1.2.3+", "1.2.3+a..b", "1.2.3+a+b", "1.2.3+a_b",
            "1.2.3-a+b+c", "1.2.3+a+",
            "-1.2.3", "1.2.3.", "a.b.c",
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_build_identifiers_may_have_leading_zeros(self):
        self.assertEqual(str(Version.parse("1.0.0+00")), "1.0.0+00")

    def test_non_string_is_type_error(self):
        with self.assertRaises(TypeError):
            Version.parse(123)

    def test_str_round_trips(self):
        for text in ["0.0.0", "1.2.3-rc.1", "1.2.3+sha.001", "1.2.3-0.3.7+build.2.x-y"]:
            with self.subTest(text=text):
                self.assertEqual(str(Version.parse(text)), text)


class OrderingTests(unittest.TestCase):
    def lt(self, a, b):
        self.assertLess(Version.parse(a), Version.parse(b), f"{a} < {b}")
        self.assertGreater(Version.parse(b), Version.parse(a), f"{b} > {a}")
        self.assertNotEqual(Version.parse(a), Version.parse(b))

    def test_spec_example_chain(self):
        chain = [
            "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
            "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0",
            "2.0.0", "2.1.0", "2.1.1",
        ]
        for lower, higher in zip(chain, chain[1:]):
            self.lt(lower, higher)

    def test_core_numeric_not_lexical(self):
        self.lt("1.9.0", "1.10.0")
        self.lt("9.0.0", "10.0.0")

    def test_numeric_prerelease_is_numeric(self):
        self.lt("1.0.0-2", "1.0.0-10")

    def test_numeric_identifier_below_alphanumeric(self):
        self.lt("1.0.0-10", "1.0.0-a")

    def test_ascii_order_for_alphanumeric(self):
        self.lt("1.0.0-A", "1.0.0-a")
        self.lt("1.0.0-Z", "1.0.0-a")

    def test_longer_prerelease_higher_when_prefix_equal(self):
        self.lt("1.0.0-alpha", "1.0.0-alpha.0")

    def test_build_ignored_for_ordering_and_equality(self):
        a = Version.parse("1.0.0+build.1")
        b = Version.parse("1.0.0+build.2")
        self.assertEqual(a, b)
        self.assertFalse(a < b)
        self.assertFalse(a > b)
        self.assertLessEqual(a, b)
        self.assertGreaterEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b}), 1)

    def test_build_ignored_against_prerelease_difference(self):
        self.assertNotEqual(Version.parse("1.0.0-a+x"), Version.parse("1.0.0"))
        self.assertEqual(Version.parse("1.0.0-a+x"), Version.parse("1.0.0-a+y"))

    def test_equality_with_non_version(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        self.assertFalse(Version.parse("1.0.0") == "1.0.0")

    def test_ordering_with_non_version_raises(self):
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "2.0.0"  # noqa: B015

    def test_hash_consistent_with_eq_for_prerelease(self):
        a = Version.parse("1.0.0-beta.2")
        b = Version.parse("1.0.0-beta.2+x")
        self.assertEqual(hash(a), hash(b))

    def test_immutable(self):
        v = Version.parse("1.2.3")
        with self.assertRaises(AttributeError):
            v.major = 5  # type: ignore[misc]


class SortVersionsTests(unittest.TestCase):
    def test_sorts_ascending(self):
        self.assertEqual(
            sort_versions(["1.10.0", "1.2.0", "1.2.0-rc.1", "1.2.0-alpha", "0.9.9"]),
            ["0.9.9", "1.2.0-alpha", "1.2.0-rc.1", "1.2.0", "1.10.0"],
        )

    def test_equal_precedence_keeps_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0+a", "1.0.0"]),
            ["1.0.0+b", "1.0.0+a", "1.0.0"],
        )
        self.assertEqual(sort_versions(["1.0.0+b", "1.0.0+a"]), ["1.0.0+b", "1.0.0+a"])

    def test_returns_strings_unchanged(self):
        self.assertEqual(sort_versions(["1.0.0+meta"]), ["1.0.0+meta"])

    def test_empty(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "01.0.0"])


if __name__ == "__main__":
    unittest.main()
