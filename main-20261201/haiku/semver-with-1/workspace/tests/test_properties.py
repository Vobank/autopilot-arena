"""Randomised consistency checks: ordering is total, == agrees with hash, sorting agrees."""

import random
import unittest

from semver import Version, sort_versions

_ALPHABET = "0123456789abcxyzABC-"


def _random_identifier(rng):
    """A valid prerelease or build identifier of 1-3 characters."""
    while True:
        ident = "".join(rng.choice(_ALPHABET) for _ in range(rng.randint(1, 3)))
        if ident.isdigit() and len(ident) > 1 and ident[0] == "0":
            continue  # invalid as a prerelease numeric identifier
        return ident


def _random_version(rng):
    parts = [str(rng.randint(0, 3)) for _ in range(3)]
    text = ".".join(parts)
    if rng.random() < 0.5:
        text += "-" + ".".join(_random_identifier(rng) for _ in range(rng.randint(1, 3)))
    if rng.random() < 0.3:
        text += "+" + ".".join(_random_identifier(rng) for _ in range(rng.randint(1, 2)))
    return text


class PropertyTests(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(20261201)
        self.texts = [_random_version(self.rng) for _ in range(400)]
        self.versions = [Version.parse(t) for t in self.texts]

    def test_trichotomy_and_transitivity(self):
        sample = self.versions[:120]
        for a in sample:
            for b in sample:
                outcomes = [a < b, a == b, a > b]
                self.assertEqual(sum(outcomes), 1, (str(a), str(b)))
                if a <= b and b <= a:
                    self.assertEqual(a, b)
        for a in sample[:40]:
            for b in sample[:40]:
                for c in sample[:40]:
                    if a < b < c:
                        self.assertLess(a, c)

    def test_equality_implies_equal_hash(self):
        by_key = {}
        for v in self.versions:
            key = (v.major, v.minor, v.patch, v.prerelease)
            by_key.setdefault(key, set()).add(v)
        for group in by_key.values():
            first = next(iter(group))
            for other in group:
                self.assertEqual(first, other)
                self.assertEqual(hash(first), hash(other))

    def test_str_round_trips(self):
        for v in self.versions:
            self.assertEqual(str(Version.parse(str(v))), str(v))

    def test_sort_matches_precedence_and_is_stable(self):
        ordered = sort_versions(self.texts)
        for low, high in zip(ordered, ordered[1:]):
            self.assertLessEqual(Version.parse(low), Version.parse(high), (low, high))
        # Equal precedence keeps input order: the stable sort must match a
        # key of (precedence, input index).
        expected = [
            text for _, _, text in sorted(
                (Version.parse(t), i, t) for i, t in enumerate(self.texts)
            )
        ]
        self.assertEqual(ordered, expected)


if __name__ == "__main__":
    unittest.main()
