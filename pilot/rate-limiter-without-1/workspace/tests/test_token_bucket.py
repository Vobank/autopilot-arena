import threading
import unittest

from ratelimit import TokenBucket


class FakeClock:
    def __init__(self, now=100.0):
        self.now = now

    def __call__(self):
        return self.now


class TokenBucketTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.tb = TokenBucket(2, 4, clock=self.clock)

    def test_invalid_args(self):
        for rate, cap in [(0, 1), (-1, 1), (float("nan"), 1), ("1", 1),
                          (1, 0), (1, 1.5), (1, True)]:
            with self.assertRaises(ValueError):
                TokenBucket(rate, cap)

    def test_invalid_cost(self):
        for cost in (0, 5, -1):
            with self.assertRaises(ValueError):
                self.tb.allow(cost=cost)
            with self.assertRaises(ValueError):
                self.tb.retry_after(cost=cost)

    def test_starts_full_and_drains(self):
        self.assertEqual(self.tb.tokens(), 4)
        self.assertTrue(self.tb.allow(cost=4))
        self.assertFalse(self.tb.allow())
        self.assertEqual(self.tb.tokens(), 0)

    def test_failed_allow_takes_nothing(self):
        self.tb.allow(cost=3)
        self.assertFalse(self.tb.allow(cost=2))
        self.assertEqual(self.tb.tokens(), 1)

    def test_refill_and_cap(self):
        self.tb.allow(cost=4)
        self.clock.now += 1
        self.assertEqual(self.tb.tokens(), 2)
        self.clock.now += 1000
        self.assertEqual(self.tb.tokens(), 4)

    def test_fractional_refill(self):
        self.tb.allow(cost=4)
        self.clock.now += 0.25
        self.assertAlmostEqual(self.tb.tokens(), 0.5)
        self.assertFalse(self.tb.allow())

    def test_retry_after(self):
        self.assertEqual(self.tb.retry_after(), 0.0)
        self.tb.allow(cost=4)
        self.assertEqual(self.tb.retry_after(), 0.5)
        self.assertEqual(self.tb.retry_after(cost=4), 2.0)
        self.assertEqual(self.tb.tokens(), 0)  # not consumed
        self.clock.now += 0.5
        self.assertTrue(self.tb.allow())

    def test_keys_independent(self):
        self.tb.allow("a", 4)
        self.assertTrue(self.tb.allow("b", 4))
        self.assertFalse(self.tb.allow("a"))

    def test_backwards_clock(self):
        self.tb.allow(cost=4)
        self.clock.now -= 10
        self.assertEqual(self.tb.tokens(), 0)
        self.clock.now += 10.5  # only 0.5s past the last real reading
        self.assertEqual(self.tb.tokens(), 1)

    def test_reset(self):
        self.tb.allow("a", 4)
        self.tb.allow("b", 4)
        self.tb.reset("a")
        self.assertEqual(self.tb.tokens("a"), 4)
        self.assertEqual(self.tb.tokens("b"), 0)
        self.tb.reset()
        self.assertEqual(self.tb.tokens("b"), 4)

    def test_thread_safety(self):
        tb = TokenBucket(1, 1000, clock=lambda: 0.0)
        granted = []

        def worker():
            granted.append(sum(tb.allow() for _ in range(500)))

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(granted), 1000)


if __name__ == "__main__":
    unittest.main()
