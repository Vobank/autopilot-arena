import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_valid_forms_round_trip(self):
        for text in [
            "0.0.0",
            "1.2.3",
            "10.20.30",
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-0.3.7",
            "1.0.0-x.7.z.92",
            "1.0.0-x-y-z.--",
            "1.0.0+20130313144700",
            "1.0.0-beta+exp.sha.5114f85",
            "1.0.0+001",
            "1.0.0-beta+01",
        ]:
            with self.subTest(text=text):
                self.assertEqual(str(Version.parse(text)), text)

    def test_attributes(self):
        v = Version.parse("1.2.3-alpha.1.beta+build.01")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 1, "beta"))
        self.assertEqual(v.build, ("build", "01"))
        self.assertIsInstance(v.prerelease[1], int)

    def test_empty_prerelease_and_build(self):
        v = Version.parse("1.2.3")
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())

    def test_invalid(self):
        for text in [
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
            "1.2.3+",
            "1.2.3-01",
            "1.2.3-alpha..1",
            "1.2.3-.alpha",
            "1.2.3-alpha.",
            "1.2.3-al pha",
            "1.2.3-al_pha",
            "1.2.3+build+more",
            "1.2.3+a..b",
            "1.2.3-beta+",
            "1.2.3++",
            "١.2.3",  # non-ASCII digit
        ]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)

    def test_non_string_is_value_error(self):
        with self.assertRaises(ValueError):
            Version.parse(123)  # type: ignore[arg-type]


class OrderingTests(unittest.TestCase):
    def assertOrdered(self, *texts):
        """Each version is strictly lower than the next one."""
        versions = [Version.parse(t) for t in texts]
        for lower, higher in zip(versions, versions[1:]):
            with self.subTest(lower=str(lower), higher=str(higher)):
                self.assertLess(lower, higher)
                self.assertGreater(higher, lower)
                self.assertLessEqual(lower, higher)
                self.assertGreaterEqual(higher, lower)
                self.assertNotEqual(lower, higher)
                self.assertFalse(lower > higher)
                self.assertFalse(higher < lower)

    def test_spec_precedence_chain(self):
        # The example chain from the SemVer 2.0.0 specification.
        self.assertOrdered(
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
        )

    def test_core_is_numeric(self):
        self.assertOrdered("1.9.0", "1.10.0", "2.0.0")
        self.assertOrdered("1.0.9", "1.0.10")

    def test_prerelease_is_lower_than_release(self):
        self.assertOrdered("1.2.3-0", "1.2.3")

    def test_numeric_identifiers_are_numeric(self):
        self.assertOrdered("1.0.0-2", "1.0.0-10")

    def test_numeric_lower_than_alphanumeric(self):
        self.assertOrdered("1.0.0-9", "1.0.0-a")
        self.assertOrdered("1.0.0-1a", "1.0.0-a")

    def test_ascii_order_for_alphanumeric(self):
        self.assertOrdered("1.0.0-A", "1.0.0-B", "1.0.0-a")

    def test_longer_prerelease_is_higher_when_prefix_equal(self):
        self.assertOrdered("1.0.0-alpha", "1.0.0-alpha.0")

    def test_build_is_ignored(self):
        a = Version.parse("1.0.0+build.1")
        b = Version.parse("1.0.0+build.2")
        c = Version.parse("1.0.0")
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertFalse(a < b)
        self.assertFalse(a > b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(hash(a), hash(c))

    def test_hash_consistent_with_eq_in_sets(self):
        seen = {Version.parse("1.2.3-beta+x"), Version.parse("1.2.3-beta+y")}
        self.assertEqual(len(seen), 1)
        self.assertIn(Version.parse("1.2.3-beta"), seen)

    def test_equality_with_non_version(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        self.assertFalse(Version.parse("1.0.0") == "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.0"  # noqa: B015

    def test_total_ordering_operators_all_present(self):
        a, b = Version.parse("1.0.0"), Version.parse("2.0.0")
        self.assertTrue(a < b and a <= b and b > a and b >= a and a != b)
        self.assertTrue(a == Version.parse("1.0.0"))


class SortTests(unittest.TestCase):
    def test_sorts_ascending(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0", "1.10.0", "1.2.0-beta"]),
            ["0.9.0", "1.0.0-rc.1", "1.0.0", "1.2.0-beta", "1.10.0"],
        )

    def test_build_ties_keep_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0+a", "0.1.0", "1.0.0"]),
            ["0.1.0", "1.0.0+b", "1.0.0+a", "1.0.0"],
        )

    def test_returns_strings_unchanged(self):
        self.assertEqual(sort_versions(["1.0.0+meta"]), ["1.0.0+meta"])

    def test_empty(self):
        self.assertEqual(sort_versions([]), [])

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "nope"])


if __name__ == "__main__":
    unittest.main()
