import random
import unittest

from semver import Version, max_satisfying, satisfies, sort_versions


class EdgeTests(unittest.TestCase):
    def test_immutable(self):
        with self.assertRaises(AttributeError):
            Version.parse("1.0.0").major = 2

    def test_max_tie_returns_first(self):
        self.assertEqual(max_satisfying(["1.0.0+a", "1.0.0+b"], "*"), "1.0.0+a")

    def test_sort_matches_pairwise_order(self):
        rnd = random.Random(1)
        pool = ["0.0.0", "1.0.0-a", "1.0.0-a.1", "1.0.0-1", "1.0.0-b",
                "1.0.0", "1.0.1", "1.1.0-rc.1", "2.0.0", "10.0.0"]
        for _ in range(50):
            vs = rnd.sample(pool, len(pool))
            out = sort_versions(vs)
            parsed = [Version.parse(s) for s in out]
            self.assertTrue(all(a < b for a, b in zip(parsed, parsed[1:])))

    def test_big_numbers(self):
        v = Version.parse("123456789012345678901234567890.0.0-99999999999999999999")
        self.assertEqual(str(v).split("-")[0], "123456789012345678901234567890.0.0")
        self.assertTrue(satisfies("2.0.0", ">=1.99999999999999999999"))

    def test_prerelease_zero_bound_not_user_opt_in(self):
        self.assertFalse(satisfies("1.2.0-0", "^1.0.0"))
        self.assertFalse(satisfies("2.0.0-0", "^1.0.0"))

    def test_copy_and_pickle(self):
        import copy, pickle
        v = Version.parse("1.2.3-a.1+b")
        for w in (copy.copy(v), copy.deepcopy(v), pickle.loads(pickle.dumps(v))):
            self.assertEqual(str(w), str(v))

    def test_only_ascii_whitespace_separates(self):
        self.assertTrue(satisfies("1.5.0", ">=1.0.0\t<2.0.0"))
        with self.assertRaises(ValueError):
            satisfies("1.5.0", ">=1.0.0\u00a0<2.0.0")


if __name__ == "__main__":
    unittest.main()
