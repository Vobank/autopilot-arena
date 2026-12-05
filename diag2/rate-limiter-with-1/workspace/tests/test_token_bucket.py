import threading
import unittest

from ratelimit import TokenBucket


class FakeClock:
    def __init__(self, now=100.0):
        self.now = now

    def __call__(self):
        return self.now


class ValidationTests(unittest.TestCase):
    def test_bad_rate(self):
        for rate in (0, -1, "1", None, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                TokenBucket(rate, 1)

    def test_bad_capacity(self):
        for cap in (0, -3, 1.5, "2", None, True):
            with self.assertRaises(ValueError):
                TokenBucket(1, cap)

    def test_bad_cost(self):
        b = TokenBucket(1, 5, FakeClock())
        for cost in (0, -1, 6):
            for fn in (b.allow, b.retry_after):
                with self.assertRaises(ValueError):
                    fn("k", cost)
        self.assertEqual(b.tokens("k"), 5)


class BehaviourTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.b = TokenBucket(2, 4, self.clock)

    def test_starts_full_and_drains(self):
        for _ in range(4):
            self.assertTrue(self.b.allow())
        self.assertFalse(self.b.allow())
        self.assertEqual(self.b.tokens(), 0)

    def test_refill(self):
        self.b.allow(cost=4)
        self.clock.now += 0.5
        self.assertAlmostEqual(self.b.tokens(), 1.0)
        self.assertTrue(self.b.allow())
        self.assertFalse(self.b.allow())

    def test_refill_capped(self):
        self.b.allow(cost=4)
        self.clock.now += 1000
        self.assertEqual(self.b.tokens(), 4)

    def test_denied_takes_nothing(self):
        self.b.allow(cost=3)
        self.assertFalse(self.b.allow(cost=2))
        self.assertEqual(self.b.tokens(), 1)

    def test_keys_independent(self):
        self.b.allow("a", 4)
        self.assertFalse(self.b.allow("a"))
        self.assertTrue(self.b.allow("b"))

    def test_retry_after(self):
        self.assertEqual(self.b.retry_after(), 0.0)
        self.b.allow(cost=4)
        self.assertAlmostEqual(self.b.retry_after(), 0.5)
        self.assertAlmostEqual(self.b.retry_after(cost=3), 1.5)
        self.assertEqual(self.b.tokens(), 0)  # nothing consumed
        self.clock.now += self.b.retry_after(cost=3)
        self.assertTrue(self.b.allow(cost=3))

    def test_backwards_clock(self):
        self.b.allow(cost=4)
        self.clock.now -= 50
        self.assertEqual(self.b.tokens(), 0)
        self.clock.now += 50.5  # only 0.5s past the original last use
        self.assertAlmostEqual(self.b.tokens(), 1.0)

    def test_reset(self):
        self.b.allow("a", 4)
        self.b.allow("b", 4)
        self.b.reset("a")
        self.assertEqual(self.b.tokens("a"), 4)
        self.assertEqual(self.b.tokens("b"), 0)
        self.b.reset()
        self.assertEqual(self.b.tokens("b"), 4)
        self.b.reset("missing")  # no error


class ConcurrencyTests(unittest.TestCase):
    def test_never_oversells(self):
        b = TokenBucket(0.001, 100, FakeClock())
        granted = []

        def worker():
            granted.append(sum(b.allow() for _ in range(100)))

        threads = [threading.Thread(target=worker) for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(granted), 100)


if __name__ == "__main__":
    unittest.main()
