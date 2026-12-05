import random
import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


def brute_matches(cron, t):
    """Independent check of one minute against the expanded fields (no search code involved)."""
    return (
        t.second == 0
        and t.microsecond == 0
        and t.minute in cron.minutes
        and t.hour in cron.hours
        and t.month in cron.months
        and cron.day_matches(t.day, (t.weekday() + 1) % 7)
    )


class NextPrevTests(unittest.TestCase):
    def test_next_is_strictly_later(self):
        self.assertEqual(next_fire("*/15 * * * *", datetime(2026, 5, 1, 10, 0)), datetime(2026, 5, 1, 10, 15))
        self.assertEqual(next_fire("*/15 * * * *", datetime(2026, 5, 1, 10, 0, 0, 1)), datetime(2026, 5, 1, 10, 15))
        self.assertEqual(next_fire("* * * * *", datetime(2026, 5, 1, 10, 0, 30)), datetime(2026, 5, 1, 10, 1))
        self.assertEqual(next_fire("0 0 * * *", datetime(2026, 5, 1, 23, 59, 59)), datetime(2026, 5, 2))

    def test_prev_is_strictly_earlier(self):
        self.assertEqual(prev_fire("*/15 * * * *", datetime(2026, 5, 1, 10, 15)), datetime(2026, 5, 1, 10, 0))
        self.assertEqual(prev_fire("*/15 * * * *", datetime(2026, 5, 1, 10, 0, 30)), datetime(2026, 5, 1, 10, 0))
        self.assertEqual(prev_fire("*/15 * * * *", datetime(2026, 5, 1, 10, 0, 0, 1)), datetime(2026, 5, 1, 10, 0))
        self.assertEqual(prev_fire("0 0 * * *", datetime(2026, 5, 2)), datetime(2026, 5, 1))

    def test_result_is_aligned_to_minute(self):
        r = next_fire("* * * * *", datetime(2026, 1, 1, 0, 0, 59, 999999))
        self.assertEqual((r.second, r.microsecond), (0, 0))

    def test_accepts_cron_object(self):
        c = Cron("@hourly")
        self.assertEqual(next_fire(c, datetime(2026, 1, 1, 0, 30)), datetime(2026, 1, 1, 1))

    def test_day_rule_or(self):
        # Fires on the 13th and on every Friday.
        r = next_fire("0 0 13 * FRI", datetime(2026, 12, 1))
        self.assertTrue(r.day == 13 or r.weekday() == 4)
        fires = fires_between("0 0 13 * FRI", datetime(2026, 12, 1), datetime(2027, 1, 1))
        self.assertEqual(fires, [t for t in fires if t.day == 13 or t.weekday() == 4])
        self.assertIn(datetime(2026, 12, 13), fires)
        self.assertIn(datetime(2026, 12, 4), fires)

    def test_star_with_restricted_weekday_is_every_day_when_full(self):
        fires = fires_between("0 0 */1 * MON", datetime(2026, 12, 1), datetime(2026, 12, 8))
        self.assertEqual(len(fires), 7)

    def test_leap_day(self):
        self.assertEqual(next_fire("0 0 29 2 *", datetime(2096, 2, 29)), datetime(2104, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", datetime(2104, 2, 29)), datetime(2096, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", datetime(2000, 1, 1)), datetime(2000, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", datetime(1896, 3, 1)), datetime(1904, 2, 29))

    def test_never_firing(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2 *"):
            with self.subTest(expr=expr):
                start = time.perf_counter()
                with self.assertRaises(CronError):
                    next_fire(expr, datetime(2026, 1, 1))
                with self.assertRaises(CronError):
                    prev_fire(expr, datetime(2026, 1, 1))
                self.assertEqual(fires_between(expr, datetime(2026, 1, 1), datetime(2030, 1, 1)), [])
                self.assertLess(time.perf_counter() - start, 1.0)

    def test_never_firing_is_not_an_error_with_weekday(self):
        # An OR with a weekday always fires.
        self.assertEqual(next_fire("0 0 31 2 MON", datetime(2026, 1, 1)).weekday(), 0)

    def test_datetime_range_limits(self):
        self.assertEqual(next_fire("0 0 1 1 *", datetime(9998, 6, 1)), datetime(9999, 1, 1))
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", datetime(9999, 6, 1))
        with self.assertRaises(CronError):
            next_fire("* * * * *", datetime(9999, 12, 31, 23, 59, 30))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", datetime(1, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("0 0 29 2 *", datetime(4, 1, 1))
        self.assertEqual(prev_fire("0 0 29 2 *", datetime(1896, 2, 29)), datetime(1892, 2, 29))
        self.assertEqual(
            fires_between("* * * * *", datetime(9999, 12, 31, 23, 58), datetime(9999, 12, 31, 23, 59, 59)),
            [datetime(9999, 12, 31, 23, 58), datetime(9999, 12, 31, 23, 59)],
        )
        self.assertEqual(next_fire("* * * * *", datetime(9999, 12, 31, 23, 58, 30)), datetime(9999, 12, 31, 23, 59))
        self.assertEqual(prev_fire("* * * * *", datetime(1, 1, 1, 0, 1)), datetime(1, 1, 1, 0, 0))
        # Last minute of the range: prev_fire must not step past `before` and overflow.
        self.assertEqual(prev_fire("* * * * *", datetime.max), datetime(9999, 12, 31, 23, 59))
        self.assertEqual(prev_fire("* * * * *", datetime(9999, 12, 31, 23, 59, 30)), datetime(9999, 12, 31, 23, 59))
        self.assertEqual(prev_fire("* * * * *", datetime(9999, 12, 31, 23, 59)), datetime(9999, 12, 31, 23, 58))
        self.assertEqual(prev_fire("0 0 31 12 *", datetime.max), datetime(9999, 12, 31))

    def test_speed(self):
        cases = [
            ("0 0 29 2 *", datetime(2097, 3, 1)),
            ("0 0 29 2 *", datetime(1, 1, 1)),
            ("0 0 29 2 *", datetime(9990, 1, 1)),
            ("0 0 13 * FRI", datetime(1, 1, 1)),
            ("59 23 31 12 *", datetime(1, 1, 1)),
            ("0 0 31 1,3,5,7,8,10,12 *", datetime(9998, 1, 1)),
        ]
        for expr, when in cases:
            with self.subTest(expr=expr, when=when):
                start = time.perf_counter()
                try:
                    next_fire(expr, when)
                except CronError:
                    pass
                try:
                    prev_fire(expr, when)
                except CronError:
                    pass
                self.assertLess(time.perf_counter() - start, 0.05)


class FiresBetweenTests(unittest.TestCase):
    def test_half_open_interval(self):
        got = fires_between("0 * * * *", datetime(2026, 1, 1, 10), datetime(2026, 1, 1, 12))
        self.assertEqual(got, [datetime(2026, 1, 1, 10), datetime(2026, 1, 1, 11)])

    def test_start_with_seconds(self):
        got = fires_between("0 * * * *", datetime(2026, 1, 1, 10, 0, 1), datetime(2026, 1, 1, 12))
        self.assertEqual(got, [datetime(2026, 1, 1, 11)])

    def test_empty_and_errors(self):
        t = datetime(2026, 1, 1)
        self.assertEqual(fires_between("* * * * *", t, t), [])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", t, t - timedelta(seconds=1))

    def test_year_span(self):
        got = fires_between("0 0 1 * *", datetime(2026, 1, 1), datetime(2027, 1, 1))
        self.assertEqual(len(got), 12)
        self.assertEqual(got, sorted(got))

    def test_nonfiring_is_empty(self):
        self.assertEqual(fires_between("0 0 30 2 *", datetime(1, 1, 1), datetime(9999, 1, 1)), [])


class BruteForceTests(unittest.TestCase):
    """Cross-check the jump search against a minute-by-minute scan over a short window."""

    MINUTES = ["*", "*/15", "0", "5,40", "10-20/5", "59", "*/7"]
    HOURS = ["*", "0", "12", "3-5", "*/6", "23", "9,17"]
    DAYS = ["*", "1", "13", "29", "1-10", "31", "*/10"]
    MONTHS = ["*", "2", "12", "2,3", "*/5", "jan-feb", "7-9"]
    WEEKDAYS = ["*", "0", "MON", "FRI", "1-5", "6,0", "SUN-SAT", "5-7"]

    def random_expression(self, rng):
        fields = [rng.choice(self.MINUTES), rng.choice(self.HOURS), rng.choice(self.DAYS),
                  rng.choice(self.MONTHS), rng.choice(self.WEEKDAYS)]
        return " ".join(fields)

    def test_random_expressions_against_brute_force(self):
        rng = random.Random(20261201)
        window_start = datetime(2026, 3, 14, 7, 31)
        window_end = window_start + timedelta(days=2)
        scan = [window_start + timedelta(minutes=i) for i in range(2 * 24 * 60)]
        checked = 0
        for _ in range(60):
            expr = self.random_expression(rng)
            cron = Cron(expr)
            matches = [t for t in scan if brute_matches(cron, t)]
            with self.subTest(expr=expr):
                self.assertEqual(fires_between(cron, window_start, window_end), matches)
                later = [t for t in matches if t > window_start]
                if later:
                    self.assertEqual(next_fire(cron, window_start), later[0])
                    checked += 1
                else:
                    self.assertGreaterEqual(next_fire(cron, window_start), window_end)
                if matches:
                    self.assertEqual(prev_fire(cron, window_end), matches[-1])
        self.assertGreater(checked, 5)

    def test_prev_next_round_trip(self):
        rng = random.Random(7)
        checked = 0
        for _ in range(40):
            expr = self.random_expression(rng)
            base = datetime(2030, 6, 1, 12, 0)
            try:
                n = next_fire(expr, base)
            except CronError:
                continue
            checked += 1
            with self.subTest(expr=expr):
                p = prev_fire(expr, n)
                self.assertLess(p, n)
                self.assertEqual(next_fire(expr, p), n)
        self.assertGreater(checked, 10)


if __name__ == "__main__":
    unittest.main()
