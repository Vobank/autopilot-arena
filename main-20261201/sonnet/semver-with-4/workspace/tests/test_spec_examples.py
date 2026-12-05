"""Every worked example from the specification, as a table."""
import unittest

from semver import satisfies

# (range, version, expected)
CASES = [
    ("^1.2.3", "1.9.9", True), ("^1.2.3", "2.0.0", False),
    ("^0.2.3", "0.2.9", True), ("^0.2.3", "0.3.0", False),
    ("^0.0.3", "0.0.3", True), ("^0.0.3", "0.0.4", False),
    ("~1.2.3", "1.2.99", True), ("~1.2.3", "1.3.0", False),
    ("^1.2.3-beta.2", "1.2.3-beta.2", True),
    ("^1.2.3-beta.2", "1.2.3-beta.1", False),
    ("1.2 - 2.3.4", "1.2.0", True), ("1.2 - 2.3.4", "2.3.5", False),
    ("1.2.3 - 2.3", "2.3.9", True), ("1.2.3 - 2.3", "2.4.0", False),
    ("1.2.3 - 2", "2.9.9", True), ("1.2.3 - 2", "3.0.0", False),
    (">1.2.3", "1.2.4-beta", False),
    (">1.2.3-beta.1", "1.2.3-beta.2", True),
    (">1.2.3-alpha.3", "3.4.5-alpha.9", False),
    ("<*", "1.0.0", False), (">*", "1.0.0", False),
    (">=*", "1.0.0", True), ("<=*", "1.0.0", True),
    ("1", "1.9.9", True), ("1", "2.0.0", False),
    ("1.2", "1.2.5", True), ("1.2", "1.3.0", False),
    (">1.2", "1.2.9", False), (">1.2", "1.3.0", True),
    (">1", "1.9.9", False), (">1", "2.0.0", True),
    ("<1.2", "1.1.9", True), ("<1.2", "1.2.0", False),
    ("<=1.2", "1.2.9", True), ("<=1.2", "1.3.0", False),
    ("<=1", "1.9.9", True), ("<=1", "2.0.0", False),
]


class SpecExamples(unittest.TestCase):
    def test_table(self):
        for rng, ver, want in CASES:
            with self.subTest(range=rng, version=ver):
                self.assertEqual(satisfies(ver, rng), want)


if __name__ == "__main__":
    unittest.main()
