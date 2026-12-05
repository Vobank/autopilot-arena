import random
import unittest

from semver import Version, max_satisfying, sort_versions, satisfies

_ALNUM = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-"


def _random_number(rng):
    return "0" if rng.random() < 0.2 else str(rng.randint(1, 30))


def _random_identifier(rng, numeric_allowed_leading_zero):
    if rng.random() < 0.4:
        # Digits only: no leading zero in prerelease unless it is "0" itself.
        return _random_number(rng) if not numeric_allowed_leading_zero else str(rng.randint(0, 30)).zfill(rng.randint(1, 2))
    return "".join(rng.choice(_ALNUM) for _ in range(rng.randint(1, 4)))


def _random_version(rng):
    text = f"{_random_number(rng)}.{_random_number(rng)}.{_random_number(rng)}"
    if rng.random() < 0.4:
        text += "-" + ".".join(_random_identifier(rng, False) for _ in range(rng.randint(1, 3)))
    if rng.random() < 0.3:
        text += "+" + ".".join(_random_identifier(rng, True) for _ in range(rng.randint(1, 2)))
    return text


class PropertyTests(unittest.TestCase):
    """Randomised invariants over generated versions (seeded, so failures reproduce)."""

    def setUp(self):
        self.rng = random.Random(20261201)
        self.texts = [_random_version(self.rng) for _ in range(400)]

    def test_generated_versions_parse_and_round_trip(self):
        for text in self.texts:
            with self.subTest(text=text):
                self.assertEqual(str(Version.parse(text)), text)

    def test_ordering_is_total_and_consistent(self):
        versions = [Version.parse(t) for t in self.texts]
        for a in versions[:120]:
            for b in versions[:120]:
                # Exactly one of <, ==, > holds.
                self.assertEqual(sum([a < b, a == b, a > b]), 1)
                self.assertEqual(a <= b, a < b or a == b)
                self.assertEqual(a >= b, not (a < b))
                if a == b:
                    self.assertEqual(hash(a), hash(b))

    def test_sort_is_non_decreasing_and_stable(self):
        ordered = sort_versions(self.texts)
        parsed = [Version.parse(t) for t in ordered]
        for lower, higher in zip(parsed, parsed[1:]):
            self.assertLessEqual(lower, higher)
        # Exact expectation: a stable sort of the input indices by precedence.
        keys = [Version.parse(t) for t in self.texts]
        expected = [self.texts[i] for i in sorted(range(len(self.texts)), key=lambda i: keys[i])]
        self.assertEqual(ordered, expected)

    def test_max_satisfying_is_a_maximum(self):
        for range_text in ["*", "^1.2.0", ">=5 <20", "1.x || 9.x"]:
            best = max_satisfying(self.texts, range_text)
            matching = [Version.parse(t) for t in self.texts if satisfies(t, range_text)]
            if not matching:
                self.assertIsNone(best)
                continue
            self.assertTrue(satisfies(best, range_text))
            self.assertEqual(Version.parse(best), max(matching))


if __name__ == "__main__":
    unittest.main()
