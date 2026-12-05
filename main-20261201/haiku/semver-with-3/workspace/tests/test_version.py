import unittest

from semver import Version


class ParseTests(unittest.TestCase):
    def test_core_only(self):
        v = Version.parse("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ())
        self.assertEqual(v.build, ())

    def test_zero_is_fine(self):
        self.assertEqual(str(Version.parse("0.0.0")), "0.0.0")

    def test_prerelease_and_build_attributes(self):
        v = Version.parse("1.0.0-alpha.1.x-y+exp.sha.5114f85.01")
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y"))
        self.assertEqual(v.build, ("exp", "sha", "5114f85", "01"))

    def test_numeric_prerelease_identifier_is_int(self):
        self.assertEqual(Version.parse("1.0.0-0").prerelease, (0,))

    def test_huge_numbers_error_names_the_problem(self):
        # Python caps int(str) at 4300 digits by default; the error must say what is wrong.
        with self.assertRaisesRegex(ValueError, "digits"):
            Version.parse("9" * 5000 + ".0.0")

    def test_round_trip(self):
        for text in ["1.2.3", "0.0.0-0", "1.0.0-rc.1+build.7", "1.0.0+001", "2.0.0-a-b.c"]:
            self.assertEqual(str(Version.parse(text)), text)

    def test_invalid(self):
        bad = [
            "", "1", "1.2", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ", "1.2.3\n",
            "01.2.3", "1.02.3", "1.2.03", "-1.2.3", "1.2.-3", "1.2.3-", "1.2.3+",
            "1.2.3-alpha..1", "1.2.3-.alpha", "1.2.3+build..1", "1.2.3-01", "1.2.3-alpha.01",
            "1.2.3-alpha_1", "1.2.3+build+2", "1.2.3-αβ", "1.2.3+a b", None, 123,
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    Version.parse(text)


class OrderingTests(unittest.TestCase):
    def assertOrder(self, *texts):
        """Each version is strictly lower than the next one."""
        versions = [Version.parse(t) for t in texts]
        for lower, higher in zip(versions, versions[1:]):
            with self.subTest(lower=str(lower), higher=str(higher)):
                self.assertLess(lower, higher)
                self.assertGreater(higher, lower)
                self.assertLessEqual(lower, higher)
                self.assertGreaterEqual(higher, lower)
                self.assertNotEqual(lower, higher)

    def test_semver_spec_example(self):
        self.assertOrder(
            "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
            "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0",
        )

    def test_numeric_compared_numerically_not_as_text(self):
        self.assertOrder("1.2.9", "1.2.10", "1.10.0", "2.0.0")

    def test_numeric_identifier_below_alphanumeric(self):
        self.assertOrder("1.0.0-1", "1.0.0-a")

    def test_longer_prerelease_is_higher_when_prefix_equal(self):
        self.assertOrder("1.0.0-alpha", "1.0.0-alpha.0")

    def test_prerelease_below_release(self):
        self.assertOrder("2.0.0-0", "2.0.0")

    def test_ascii_order_for_alphanumeric(self):
        self.assertOrder("1.0.0-A", "1.0.0-B", "1.0.0-a")

    def test_build_ignored_for_equality_and_hash(self):
        a = Version.parse("1.0.0+one")
        b = Version.parse("1.0.0+two")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertFalse(a < b)
        self.assertFalse(a != b)
        self.assertEqual(len({a, b}), 1)

    def test_equality_with_non_version(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.1"

    def test_immutable(self):
        v = Version.parse("1.0.0")
        with self.assertRaises(AttributeError):
            v.major = 2
        with self.assertRaises(AttributeError):
            del v._patch

    def test_constructor_validates_parts(self):
        bad = [
            (-1, 0, 0), ("1", 0, 0), (True, 0, 0), (1, 2, 3, ("01x", -1)),
            (1, 2, 3, (None,)), (1, 2, 3, (), (5,)),
        ]
        for args in bad:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    Version(*args)
        self.assertEqual(str(Version(1, 2, 3, ("rc", 1), ("b",))), "1.2.3-rc.1+b")

    def test_constructor_rejects_numbers_that_cannot_be_displayed(self):
        with self.assertRaises(ValueError):
            Version(10**5000, 0, 0)
        # Right at the limit is still accepted and displayable.
        self.assertEqual(len(str(Version(10**4299, 0, 0).major)), 4300)

    def test_constructor_rejects_text_that_parse_would_reject(self):
        bad = [
            (1, 0, 0, "alpha"), (1, 0, 0, ("5",)), (1, 0, 0, ("01",)), (1, 0, 0, ("",)),
            (1, 0, 0, ("a.b",)), (1, 0, 0, (), "build1"), (1, 0, 0, (), ("x+y",)),
        ]
        for args in bad:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    Version(*args)
        # Constructed and parsed versions agree on equality and text.
        built = Version(1, 0, 0, (5,))
        self.assertEqual(built, Version.parse("1.0.0-5"))
        self.assertEqual(hash(built), hash(Version.parse("1.0.0-5")))


if __name__ == "__main__":
    unittest.main()
