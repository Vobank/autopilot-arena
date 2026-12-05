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
        self.tb = TokenBucket(2, 5, clock=self.clock)

    def test_invalid_args(self):
        for rate in (0, -1, "x", None, True, float("nan")):
            with self.assertRaises(ValueError):
                TokenBucket(rate, 5)
        for cap in (0, -1, 1.5, "3", True):
            with self.assertRaises(ValueError):
                TokenBucket(1, cap)

    def test_invalid_cost(self):
        for cost in (0, -1, 6):
            with self.assertRaises(ValueError):
                self.tb.allow(cost=cost)
            with self.assertRaises(ValueError):
                self.tb.retry_after(cost=cost)

    def test_starts_full_and_drains(self):
        self.assertEqual(self.tb.tokens(), 5)
        for _ in range(5):
            self.assertTrue(self.tb.allow())
        self.assertFalse(self.tb.allow())

    def test_denied_takes_nothing(self):
        self.assertTrue(self.tb.allow(cost=4))
        self.assertFalse(self.tb.allow(cost=2))
        self.assertEqual(self.tb.tokens(), 1)

    def test_refill_and_cap(self):
        self.tb.allow(cost=5)
        self.clock.now += 1
        self.assertEqual(self.tb.tokens(), 2)
        self.clock.now += 1000
        self.assertEqual(self.tb.tokens(), 5)

    def test_backwards_clock(self):
        self.tb.allow(cost=5)
        self.clock.now -= 50
        self.assertEqual(self.tb.tokens(), 0)
        self.clock.now += 50  # back to the original time: still no gain
        self.assertEqual(self.tb.tokens(), 0)
        self.clock.now += 1
        self.assertEqual(self.tb.tokens(), 2)

    def test_retry_after(self):
        self.assertEqual(self.tb.retry_after(), 0.0)
        self.tb.allow(cost=5)
        self.assertEqual(self.tb.retry_after(), 0.5)
        self.assertEqual(self.tb.retry_after(cost=5), 2.5)
        self.assertEqual(self.tb.tokens(), 0)  # not consumed
        self.clock.now += 0.5
        self.assertEqual(self.tb.retry_after(), 0.0)
        self.assertTrue(self.tb.allow())

    def test_keys_independent_and_reset(self):
        self.tb.allow("a", 5)
        self.assertEqual(self.tb.tokens("b"), 5)
        self.tb.allow("b", 3)
        self.tb.reset("a")
        self.assertEqual(self.tb.tokens("a"), 5)
        self.assertEqual(self.tb.tokens("b"), 2)
        self.tb.reset()
        self.assertEqual(self.tb.tokens("b"), 5)

    def test_thread_safety(self):
        tb = TokenBucket(1, 100, clock=self.clock)
        granted = []

        def worker():
            granted.append(sum(tb.allow() for _ in range(50)))

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(granted), 100)


if __name__ == "__main__":
    unittest.main()
