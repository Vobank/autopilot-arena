"""Every worked example from the specification, checked literally."""

import unittest

from semver import Version, satisfies, sort_versions


def bounds_match(expected_range, rng):
    """`rng` must accept exactly the versions `expected_range` accepts, on the probes."""
    probes = ["0.0.1", "0.2.2", "0.2.3", "0.3.0", "1.0.0", "1.2.2", "1.2.3", "1.2.9",
              "1.3.0", "1.9.9", "2.0.0", "2.3.4", "2.4.0", "3.0.0", "1.2.3-0", "1.3.0-0",
              "2.0.0-0", "1.2.3-beta.2", "1.2.4-beta", "0.0.3", "0.0.4-0", "0.0.4"]
    for probe in probes:
        with_range = satisfies(probe, rng)
        expected = satisfies(probe, expected_range)
        assert with_range == expected, (probe, rng, expected_range)


class SpecExampleTests(unittest.TestCase):
    def test_partial_no_operator(self):
        bounds_match(">=1.2.0 <1.3.0-0", "1.2")
        bounds_match(">=1.0.0 <2.0.0-0", "1")
        bounds_match(">=0.0.0", "*")

    def test_partial_with_operators(self):
        bounds_match(">=1.2.0", ">=1.2")
        bounds_match(">=1.3.0", ">1.2")
        bounds_match(">=2.0.0", ">1")
        bounds_match("<1.2.0-0", "<1.2")
        bounds_match("<1.3.0-0", "<=1.2")
        bounds_match("<2.0.0-0", "<=1")

    def test_caret(self):
        bounds_match(">=1.2.3 <2.0.0-0", "^1.2.3")
        bounds_match(">=0.2.3 <0.3.0-0", "^0.2.3")
        bounds_match(">=0.0.3 <0.0.4-0", "^0.0.3")
        bounds_match(">=1.2.3-beta.2 <2.0.0-0", "^1.2.3-beta.2")

    def test_tilde(self):
        bounds_match(">=1.2.3 <1.3.0-0", "~1.2.3")

    def test_hyphen(self):
        bounds_match(">=1.2.0 <=2.3.4", "1.2 - 2.3.4")
        bounds_match(">=1.2.3 <2.4.0-0", "1.2.3 - 2.3")
        bounds_match(">=1.2.3 <3.0.0-0", "1.2.3 - 2")

    def test_prerelease_examples(self):
        self.assertFalse(satisfies("1.2.4-beta", ">1.2.3"))
        self.assertTrue(satisfies("1.2.3-beta.2", ">1.2.3-beta.1"))
        self.assertFalse(satisfies("3.4.5-alpha.9", ">1.2.3-alpha.3"))

    def test_star_examples(self):
        self.assertFalse(satisfies("1.0.0", "<*"))
        self.assertFalse(satisfies("1.0.0", ">*"))
        self.assertTrue(satisfies("1.0.0", ">=*"))
        self.assertTrue(satisfies("1.0.0", "<=*"))
        self.assertTrue(satisfies("1.0.0", "x"))
        self.assertTrue(satisfies("1.0.0", "X"))

    def test_sort_spec_order(self):
        self.assertEqual(
            sort_versions(["1.0.0", "1.0.0-beta.11", "1.0.0-alpha", "1.0.0-beta.2"]),
            ["1.0.0-alpha", "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0"],
        )

    def test_roundtrip_str(self):
        self.assertEqual(str(Version.parse("1.0.0-rc.1+b.2")), "1.0.0-rc.1+b.2")


if __name__ == "__main__":
    unittest.main()
