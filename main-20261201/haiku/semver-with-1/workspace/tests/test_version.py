import unittest

from semver import Version, sort_versions


class ParseTests(unittest.TestCase):
    def test_core_and_text_round_trip(self):
        for text in ["0.0.0", "1.2.3", "10.20.30", "1.0.0-alpha", "1.0.0-0",
                     "1.0.0-alpha.1.x-y", "1.0.0+build.01", "1.0.0-rc.1+sha.5114f85"]:
            self.assertEqual(str(Version.parse(text)), text)

    def test_attributes(self):
        v = Version.parse("1.2.3-alpha.7.beta+exp.sha.5114f85")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))
        self.assertEqual(v.prerelease, ("alpha", 7, "beta"))
        self.assertEqual(v.build, ("exp", "sha", "5114f85"))
        self.assertIsInstance(v.prerelease[1], int)

    def test_build_identifiers_may_have_leading_zeros(self):
        self.assertEqual(Version.parse("1.0.0+01.002").build, ("01", "002"))

    def test_invalid_versions_raise(self):
        bad = ["", "1", "1.2", "1.2.3.4", "v1.2.3", " 1.2.3", "1.2.3 ", "01.2.3", "1.02.3",
               "1.2.03", "1.2.3-", "1.2.3-alpha..1", "1.2.3-01", "1.2.3-a_b", "1.2.3+",
               "1.2.3+a..b", "1.2.3+a+b", "-1.2.3", "1.2.3\n", "1.2.3-beta+", "a.b.c"]
        for text in bad:
            with self.subTest(text=text), self.assertRaises(ValueError):
                Version.parse(text)

    def test_constructor_validates_parts(self):
        bad_calls = [
            (-1, 0, 0), (1.0, 0, 0), (True, 0, 0), (1, 2, 3, ("01",)),
            (1, 2, 3, ("1",)), (1, 2, 3, ("",)), (1, 2, 3, ("a.b",)), (1, 2, 3, (-1,)),
            (1, 2, 3, (1.5,)), (1, 2, 3, (), ("",)), (1, 2, 3, (), ("a+b",)), (1, 2, 3, (), (1,)),
        ]
        for args in bad_calls:
            with self.subTest(args=args), self.assertRaises(ValueError):
                Version(*args)

    def test_constructor_accepts_leading_zero_build(self):
        self.assertEqual(str(Version(1, 2, 3, (0,), ("01",))), "1.2.3-0+01")

    def test_bare_string_is_not_an_identifier_list(self):
        with self.assertRaises(ValueError):
            Version(1, 2, 3, "alpha")
        with self.assertRaises(ValueError):
            Version(1, 2, 3, (), "abc")

    def test_copy_and_pickle_round_trip(self):
        import copy
        import pickle
        v = Version.parse("1.2.3-rc.1+build.5")
        self.assertEqual(copy.copy(v), v)
        self.assertEqual(copy.deepcopy(v), v)
        restored = pickle.loads(pickle.dumps(v))
        self.assertEqual(str(restored), str(v))
        self.assertEqual(restored.build, v.build)

    def test_non_string_raises_type_error(self):
        with self.assertRaises(TypeError):
            Version.parse(123)


class OrderingTests(unittest.TestCase):
    def assertOrder(self, *texts):
        """Each text is strictly lower than the next one."""
        for low, high in zip(texts, texts[1:]):
            a, b = Version.parse(low), Version.parse(high)
            self.assertLess(a, b, f"{low} < {high}")
            self.assertGreater(b, a)
            self.assertLessEqual(a, b)
            self.assertGreaterEqual(b, a)
            self.assertNotEqual(a, b)

    def test_spec_example_order(self):
        self.assertOrder(
            "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
            "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0",
        )

    def test_numeric_core_compares_numerically(self):
        self.assertOrder("1.9.0", "1.10.0", "2.0.0")
        self.assertOrder("0.0.9", "0.0.10")

    def test_numeric_identifiers_lower_than_alphanumeric(self):
        self.assertOrder("1.0.0-1", "1.0.0-a")
        self.assertOrder("1.0.0-9", "1.0.0-10")  # numeric, not text order
        self.assertOrder("1.0.0-1a", "1.0.0-a")  # ASCII order among strings

    def test_longer_prerelease_is_higher_when_prefix_equal(self):
        self.assertOrder("1.0.0-a", "1.0.0-a.0")

    def test_build_is_ignored_for_order_and_equality(self):
        a = Version.parse("1.0.0+one")
        b = Version.parse("1.0.0+two")
        self.assertEqual(a, b)
        self.assertFalse(a != b)
        self.assertFalse(a < b)
        self.assertTrue(a <= b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b}), 1)

    def test_equal_versions_hash_equal(self):
        self.assertEqual(hash(Version.parse("1.2.3-rc.1")), hash(Version.parse("1.2.3-rc.1")))

    def test_comparison_with_other_types(self):
        self.assertNotEqual(Version.parse("1.0.0"), "1.0.0")
        with self.assertRaises(TypeError):
            Version.parse("1.0.0") < "1.0.0"

    def test_immutable(self):
        v = Version.parse("1.0.0")
        with self.assertRaises(AttributeError):
            v.major = 2


class SortTests(unittest.TestCase):
    def test_sorts_by_precedence(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0", "1.0.0-alpha", "2.0.0-0"]),
            ["0.9.0", "1.0.0-alpha", "1.0.0-rc.1", "1.0.0", "2.0.0-0"],
        )

    def test_equal_precedence_keeps_input_order(self):
        self.assertEqual(
            sort_versions(["1.0.0+b", "1.0.0", "1.0.0+a"]),
            ["1.0.0+b", "1.0.0", "1.0.0+a"],
        )

    def test_invalid_string_raises(self):
        with self.assertRaises(ValueError):
            sort_versions(["1.0.0", "x"])

    def test_empty(self):
        self.assertEqual(sort_versions([]), [])


if __name__ == "__main__":
    unittest.main()
