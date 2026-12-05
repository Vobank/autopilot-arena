import copy
import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_core_only(self):
        v = Version.parse("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())
        self.assertEqual(str(v), "1.2.3")

    def test_zero_components(self):
        self.assertEqual(str(Version.parse("0.0.0")), "0.0.0")

    def test_prerelease_identifiers_are_typed(self):
        v = Version.parse("1.0.0-alpha.1.0A.0")
        self.assertEqual(v.prerelease, ("alpha", 1, "0A", 0))

    def test_zero_prerelease_identifier_is_allowed(self):
        self.assertEqual(Version.parse("1.0.0-0").prerelease, (0,))

    def test_build_identifiers_are_strings_and_may_have_leading_zeros(self):
        v = Version.parse("1.0.0+001.exp-sha.5114f85")
        self.assertEqual(v.build, ("001", "exp-sha", "5114f85"))
        self.assertEqual(v.prerelease, ())

    def test_prerelease_and_build_round_trip(self):
        for text in ["1.0.0-rc.1", "1.0.0+build.7", "1.2.3-beta.2+exp.sha.5", "0.0.0-0A-b"]:
            with self.subTest(text=text):
                self.assertEqual(str(Version.parse(text)), text)

    def test_invalid_strings_raise(self):
        invalid = [
            "",
            "1",
            "1.2",
            "1.2.3.4",
            "v1.2.3",
            " 1.2.3",
            "1.2.3 ",
            "1.2.3\n",
            "1.2.3 beta",
            "01.2.3",
            "1.02.3",
            "1.2.03",
            "-1.2.3",
            "1..3",
            "1.2.3-",
            "1.2.3+",
            "1.2.3-01",
            "1.2.3-alpha..1",
            "1.2.3-a_b",
            "1.2.3-١",
            "1.2.3+a..b",
            "1.2.3+a+b",
            "1.2.3-beta+",
            "a.b.c",
        ]
        for text in invalid:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_non_string_raises_value_error(self):
        for value in (None, 123, 1.2):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    Version.parse(value)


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
                self.assertTrue(lower < higher)
                self.assertTrue(lower <= higher)
                self.assertTrue(higher > lower)
                self.assertTrue(higher >= lower)
                self.assertTrue(lower != higher)
                self.assertFalse(lower == higher)

    def test_numeric_identifiers_compare_numerically(self):
        self.assertLess(Version.parse("1.0.0-2"), Version.parse("1.0.0-10"))

    def test_numeric_identifier_is_lower_than_alphanumeric(self):
        self.assertLess(Version.parse("1.0.0-1"), Version.parse("1.0.0-a"))
        self.assertLess(Version.parse("1.0.0-99"), Version.parse("1.0.0-alpha"))

    def test_longer_prerelease_wins_when_prefix_equal(self):
        self.assertLess(Version.parse("1.0.0-alpha"), Version.parse("1.0.0-alpha.0"))

    def test_non_numeric_identifiers_compare_in_ascii_order(self):
        self.assertLess(Version.parse("1.0.0-Zeta"), Version.parse("1.0.0-alpha"))
        # "a" is a shorter identifier prefix of "a-b", so ["a", "b"] < ["a-b"].
        self.assertLess(Version.parse("1.0.0-a.b"), Version.parse("1.0.0-a-b"))

    def test_build_is_ignored_for_equality_and_order(self):
        a = Version.parse("1.0.0+build.1")
        b = Version.parse("1.0.0+build.2")
        plain = Version.parse("1.0.0")
        self.assertEqual(a, b)
        self.assertEqual(a, plain)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(hash(a), hash(plain))
        self.assertFalse(a < b)
        self.assertFalse(a > plain)
        self.assertTrue(a <= b)
        self.assertTrue(a >= b)

    def test_equal_versions_hash_once_in_set(self):
        items = {Version.parse(t) for t in ["1.2.3", "1.2.3+x", "1.2.3+y"]}
        self.assertEqual(len(items), 1)

    def test_compares_to_non_version_is_not_equal(self):
        self.assertNotEqual(Version.parse("1.2.3"), "1.2.3")
        self.assertFalse(Version.parse("1.2.3") == "1.2.3")
        with self.assertRaises(TypeError):
            Version.parse("1.2.3") < "1.2.4"

    def test_versions_are_immutable(self):
        v = Version.parse("1.2.3")
        with self.assertRaises(AttributeError):
            v.major = 9

    def test_copy_and_pickle_round_trip(self):
        import pickle

        v = Version.parse("1.2.3-rc.1+meta")
        self.assertEqual(copy.copy(v), v)
        self.assertEqual(copy.deepcopy(v), v)
        restored = pickle.loads(pickle.dumps(v))
        self.assertEqual(str(restored), "1.2.3-rc.1+meta")


class SortVersionsTests(unittest.TestCase):
    def test_sorts_ascending_by_precedence(self):
        given = ["1.10.0", "1.2.0", "1.2.0-rc.1", "1.2.0-beta", "0.9.9"]
        self.assertEqual(
            sort_versions(given),
            ["0.9.9", "1.2.0-beta", "1.2.0-rc.1", "1.2.0", "1.10.0"],
        )

    def test_equal_precedence_keeps_input_order(self):
        given = ["1.0.0+b", "1.0.0+a", "1.0.0", "0.1.0"]
        self.assertEqual(sort_versions(given), ["0.1.0", "1.0.0+b", "1.0.0+a", "1.0.0"])

    def test_empty_input(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_string_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "not-a-version"])


if __name__ == "__main__":
    unittest.main()
