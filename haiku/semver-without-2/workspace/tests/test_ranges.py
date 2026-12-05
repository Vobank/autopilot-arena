import unittest

from semver import Version, satisfies


def sat(version, range_):
    return satisfies(version, range_)


class SpecExampleTests(unittest.TestCase):
    """Compare each range form against the explicit expansion from the spec."""

    def assertSameRange(self, range_, expanded, versions):
        for v in versions:
            with self.subTest(version=v, range=range_, expanded=expanded):
                self.assertEqual(sat(v, range_), sat(v, expanded))

    PROBES = [
        "0.0.0", "0.0.1", "0.2.2", "0.2.3", "0.2.9", "0.3.0", "0.3.0-0", "0.3.0-rc.1",
        "0.9.0", "1.0.0-0", "1.0.0", "1.1.9", "1.2.0-0", "1.2.0", "1.2.3-beta", "1.2.3",
        "1.2.9", "1.3.0-0", "1.3.0", "1.9.9", "2.0.0-0", "2.0.0", "2.3.4", "2.4.0-0",
        "2.4.0", "2.9.9", "3.0.0", "3.0.0-0", "10.0.0",
    ]

    def test_partial_no_operator(self):
        self.assertSameRange("1.2", ">=1.2.0 <1.3.0-0", self.PROBES)
        self.assertSameRange("1", ">=1.0.0 <2.0.0-0", self.PROBES)
        self.assertSameRange("1.2.x", ">=1.2.0 <1.3.0-0", self.PROBES)
        self.assertSameRange("1.X", ">=1.0.0 <2.0.0-0", self.PROBES)
        self.assertSameRange("1.2.*", ">=1.2.0 <1.3.0-0", self.PROBES)

    def test_partial_with_operators(self):
        self.assertSameRange(">=1.2", ">=1.2.0", self.PROBES)
        self.assertSameRange(">1.2", ">=1.3.0", self.PROBES)
        self.assertSameRange(">1", ">=2.0.0", self.PROBES)
        self.assertSameRange("<1.2", "<1.2.0-0", self.PROBES)
        self.assertSameRange("<=1.2", "<1.3.0-0", self.PROBES)
        self.assertSameRange("<=1", "<2.0.0-0", self.PROBES)
        self.assertSameRange("=1.2", ">=1.2.0 <1.3.0-0", self.PROBES)

    def test_wildcard_operators(self):
        for v in self.PROBES:
            self.assertFalse(sat(v, "<*"), v)
            self.assertFalse(sat(v, ">*"), v)
        for v in self.PROBES:
            if "-" in v:
                continue  # prereleases need a user-written prerelease comparator; see PrereleaseTests
            self.assertTrue(sat(v, ">=*"), v)
            self.assertTrue(sat(v, "<=*"), v)
            self.assertTrue(sat(v, "*"), v)
            self.assertTrue(sat(v, "x"), v)
            self.assertTrue(sat(v, "X"), v)

    def test_caret(self):
        self.assertSameRange("^1.2.3", ">=1.2.3 <2.0.0-0", self.PROBES)
        self.assertSameRange("^0.2.3", ">=0.2.3 <0.3.0-0", self.PROBES)
        self.assertSameRange("^0.0.3", ">=0.0.3 <0.0.4-0", self.PROBES)
        self.assertSameRange("^1.2.3-beta.2", ">=1.2.3-beta.2 <2.0.0-0", self.PROBES)

    def test_tilde(self):
        self.assertSameRange("~1.2.3", ">=1.2.3 <1.3.0-0", self.PROBES)
        self.assertSameRange("~1.2.3-beta.2", ">=1.2.3-beta.2 <1.3.0-0", self.PROBES)

    def test_hyphen(self):
        self.assertSameRange("1.2 - 2.3.4", ">=1.2.0 <=2.3.4", self.PROBES)
        self.assertSameRange("1.2.3 - 2.3", ">=1.2.3 <2.4.0-0", self.PROBES)
        self.assertSameRange("1.2.3 - 2", ">=1.2.3 <3.0.0-0", self.PROBES)


class BasicMatchingTests(unittest.TestCase):
    def test_accepts_version_objects(self):
        self.assertTrue(satisfies(Version.parse("1.2.3"), "^1.0.0"))
        self.assertFalse(satisfies(Version.parse("2.0.0"), "^1.0.0"))

    def test_empty_range_and_set_match_any(self):
        self.assertTrue(sat("0.0.1", ""))
        self.assertTrue(sat("9.9.9", "   "))
        self.assertTrue(sat("1.0.0", "   ||  1.2.3"))
        self.assertTrue(sat("1.0.0", "1.2.3 ||"))

    def test_and_within_set(self):
        self.assertTrue(sat("1.5.0", ">=1.2.0 <2.0.0"))
        self.assertFalse(sat("2.0.0", ">=1.2.0 <2.0.0"))
        self.assertFalse(sat("1.1.0", ">=1.2.0 <2.0.0"))

    def test_or_between_sets(self):
        r = "<1.0.0 || >=2.0.0 <3.0.0"
        self.assertTrue(sat("0.9.0", r))
        self.assertFalse(sat("1.5.0", r))
        self.assertTrue(sat("2.5.0", r))
        self.assertFalse(sat("3.0.0", r))

    def test_explicit_equality(self):
        self.assertTrue(sat("1.2.3+build", "=1.2.3"))
        self.assertFalse(sat("1.2.4", "=1.2.3"))
        self.assertTrue(sat("1.2.3", "1.2.3"))

    def test_build_metadata_in_range_is_allowed(self):
        self.assertTrue(sat("1.2.3", "1.2.3+meta"))
        self.assertTrue(sat("1.2.4", ">=1.2.3+meta"))

    def test_invalid_version_raises(self):
        for v in ["1.2", "v1.2.3", "", "1.2.3-"]:
            with self.subTest(version=v), self.assertRaises(ValueError):
                sat(v, "*")

    def test_invalid_ranges_raise(self):
        bad = [
            "1.2-beta", ">=1.2-beta", "1.x.3", "*.2", "1.*.3", "^1.2", "~1", "^*", "~x",
            "^", ">=", ">= 1.2", "1.2.3 - ", "- 1.2.3", "1.2.3 -2.3", "1.2.3- 2.3",
            "1.2.3 - 2.3 - 4", "1.2.3 - 2.3 4", "1.2.3 2.3 - 4", "1.2.3 - >=2",
            "1.2.3 | 2", "1.2.3,2", "1.2.3.4", ">=v1.2.3", "01.2.3", "1.2.3 ^",
            "1.2.3 ||| 2.0.0", "^1.2.3-", "1.2.3+", "1.x-beta", "=1.2.x-beta",
        ]
        for r in bad:
            with self.subTest(range=r), self.assertRaises(ValueError):
                sat("1.2.3", r)


class PrereleaseTests(unittest.TestCase):
    def test_prerelease_not_matched_without_anchor(self):
        self.assertFalse(sat("1.2.4-beta", ">1.2.3"))
        self.assertFalse(sat("1.2.3-beta", ">1.0.0"))
        self.assertFalse(sat("1.2.3-beta", "*"))

    def test_prerelease_matched_with_same_mmp_anchor(self):
        self.assertTrue(sat("1.2.3-beta.2", ">1.2.3-beta.1"))
        self.assertFalse(sat("1.2.3-beta.1", ">1.2.3-beta.1"))
        self.assertFalse(sat("3.4.5-alpha.9", ">1.2.3-alpha.3"))

    def test_anchor_must_match_mmp_exactly(self):
        self.assertFalse(sat("1.2.4-beta.2", ">=1.2.3-beta.1 <1.2.5"))
        self.assertTrue(sat("1.2.3-beta.2", ">=1.2.3-beta.1 <1.2.5"))

    def test_caret_and_tilde_anchor(self):
        self.assertTrue(sat("1.2.3-beta.3", "^1.2.3-beta.2"))
        self.assertTrue(sat("1.2.3-beta.3", "~1.2.3-beta.2"))
        self.assertFalse(sat("1.2.5-beta", "~1.2.3-beta.2"))  # anchor MMP must match
        self.assertFalse(sat("1.2.5-beta", "^1.2.3"))

    def test_hyphen_bound_anchors(self):
        self.assertTrue(sat("1.2.3-rc", "1.2.3-alpha - 1.2.4"))
        self.assertFalse(sat("1.2.4-rc", "1.2.3 - 1.2.4"))

    def test_generated_bounds_do_not_anchor(self):
        self.assertFalse(sat("1.3.0-beta", "1.2"))
        self.assertFalse(sat("1.2.0-beta", "1.2"))

    def test_prerelease_in_or_set_anchors_only_its_own_set(self):
        r = ">1.2.3-beta.1 || >=2.0.0"
        self.assertTrue(sat("1.2.3-beta.2", r))
        self.assertFalse(sat("2.0.0-rc", r))
        self.assertTrue(sat("2.0.1", r))

    def test_equal_to_prerelease(self):
        self.assertTrue(sat("1.0.0-rc.1", "=1.0.0-rc.1"))
        self.assertFalse(sat("1.0.0-rc.2", "=1.0.0-rc.1"))


if __name__ == "__main__":
    unittest.main()
