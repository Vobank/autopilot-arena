import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_core_only(self):
        v = Version.parse("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())

    def test_zero_is_allowed(self):
        self.assertEqual(str(Version.parse("0.0.0")), "0.0.0")

    def test_prerelease_identifiers_are_typed(self):
        self.assertEqual(Version.parse("1.0.0-alpha.1.x-y").prerelease, ("alpha", 1, "x-y"))

    def test_zero_prerelease_identifier_is_numeric(self):
        self.assertEqual(Version.parse("1.0.0-0").prerelease, (0,))

    def test_build_metadata(self):
        v = Version.parse("1.0.0+exp.sha.5114f85")
        self.assertEqual(v.build, ("exp", "sha", "5114f85"))

    def test_build_identifiers_may_have_leading_zeros(self):
        self.assertEqual(Version.parse("1.0.0+001.01").build, ("001", "01"))

    def test_prerelease_and_build_together(self):
        v = Version.parse("1.2.3-beta.2+build.7")
        self.assertEqual(v.prerelease, ("beta", 2))
        self.assertEqual(v.build, ("build", "7"))

    def test_str_round_trips(self):
        for text in [
            "0.0.0",
            "10.20.30",
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-0.3.7",
            "1.0.0-x.7.z.92",
            "1.0.0-alpha-a.b-c-somethinglong+build.1-aef.1-its-okay",
            "1.0.0+001",
        ]:
            with self.subTest(text=text):
                self.assertEqual(str(Version.parse(text)), text)

    def test_invalid(self):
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
            "1.2.a",
            "1.2.3-",
            "1.2.3+",
            "1.2.3-01",
            "1.2.3-alpha..1",
            "1.2.3-.alpha",
            "1.2.3-alpha.",
            "1.2.3+a..b",
            "1.2.3+a+b",
            "1.2.3-beta_1",
            "1.2.3+build!",
            "1.2.3-α",
        ]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_non_string_is_rejected(self):
        with self.assertRaises(TypeError):
            Version.parse(None)

    def test_repr(self):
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
        ]
        versions = [Version.parse(t) for t in chain]
        for lower, higher in zip(versions, versions[1:]):
            with self.subTest(lower=str(lower), higher=str(higher)):
                self.assertLess(lower, higher)
                self.assertGreater(higher, lower)
                self.assertLessEqual(lower, higher)
                self.assertGreaterEqual(higher, lower)
                self.assertNotEqual(lower, higher)

    def test_numeric_core_compares_numerically(self):
        self.assertLess(Version.parse("1.9.0"), Version.parse("1.10.0"))
        self.assertLess(Version.parse("1.0.9"), Version.parse("1.1.0"))
        self.assertLess(Version.parse("1.99.99"), Version.parse("2.0.0"))

    def test_numeric_prerelease_identifiers_are_not_compared_as_text(self):
        self.assertLess(Version.parse("1.0.0-2"), Version.parse("1.0.0-10"))

    def test_numeric_identifier_below_alphanumeric(self):
        self.assertLess(Version.parse("1.0.0-99"), Version.parse("1.0.0-alpha"))

    def test_zero_prerelease_below_alpha(self):
        self.assertLess(Version.parse("1.2.0-0"), Version.parse("1.2.0-alpha"))

    def test_longer_prerelease_wins_when_prefix_equal(self):
        self.assertLess(Version.parse("1.0.0-alpha"), Version.parse("1.0.0-alpha.0"))

    def test_prerelease_is_below_release(self):
        self.assertLess(Version.parse("2.0.0-rc.9"), Version.parse("2.0.0"))

    def test_build_is_ignored_for_equality_and_order(self):
        a = Version.parse("1.0.0+a")
        b = Version.parse("1.0.0+b")
        self.assertEqual(a, b)
        self.assertFalse(a < b)
        self.assertFalse(a > b)
        self.assertTrue(a <= b)
        self.assertTrue(a >= b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b, Version.parse("1.0.0")}), 1)

    def test_equal_versions_hash_equal(self):
        self.assertEqual(hash(Version.parse("1.0.0-rc.1")), hash(Version.parse("1.0.0-rc.1+x")))

    def test_comparison_with_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.1"


class SortVersionsTests(unittest.TestCase):
    def test_sorts_ascending_and_returns_input_strings(self):
        self.assertEqual(
            sort_versions(["2.0.0", "1.0.0", "1.0.0-beta", "1.10.0", "1.2.0-0"]),
            ["1.0.0-beta", "1.0.0", "1.2.0-0", "1.10.0", "2.0.0"],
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
            sort_versions(["1.0.0", "1.0"])


if __name__ == "__main__":
    unittest.main()
