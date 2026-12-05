import random
import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire

MINUTE = timedelta(minutes=1)


def dt(*args):
    return datetime(*args)


class NextFireTests(unittest.TestCase):
    def test_strictly_later(self):
        self.assertEqual(next_fire("0 0 * * *", dt(2026, 12, 1, 0, 0)), dt(2026, 12, 2))
        self.assertEqual(next_fire("0 0 * * *", dt(2026, 12, 1, 0, 0, 30)), dt(2026, 12, 2))
        self.assertEqual(next_fire("0 0 * * *", dt(2026, 12, 1, 23, 59, 59, 999999)), dt(2026, 12, 2))
        self.assertEqual(next_fire("0 0 * * *", dt(2026, 11, 30, 23, 59)), dt(2026, 12, 1))

    def test_seconds_are_dropped_from_result(self):
        result = next_fire("* * * * *", dt(2026, 12, 1, 10, 0, 30, 500))
        self.assertEqual(result, dt(2026, 12, 1, 10, 1))
        self.assertEqual((result.second, result.microsecond), (0, 0))

    def test_accepts_cron_object(self):
        self.assertEqual(next_fire(Cron("@hourly"), dt(2026, 12, 1, 10, 30)), dt(2026, 12, 1, 11))

    def test_sparse_fields(self):
        self.assertEqual(next_fire("30 4 1 1 *", dt(2026, 12, 1)), dt(2027, 1, 1, 4, 30))
        self.assertEqual(next_fire("59 23 31 12 *", dt(2026, 1, 1)), dt(2026, 12, 31, 23, 59))

    def test_leap_day(self):
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 2, 29)), dt(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2099, 3, 1)), dt(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2000, 1, 1)), dt(2000, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(1896, 3, 1)), dt(1904, 2, 29))

    def test_day_rule_or(self):
        # 13th OR Friday, December 2026 (Dec 1 is a Tuesday).
        fires = []
        t = dt(2026, 12, 1)
        for _ in range(4):
            t = next_fire("0 0 13 * FRI", t)
            fires.append(t.day)
        self.assertEqual(fires, [4, 11, 13, 18])

    def test_star_dom_uses_only_weekday(self):
        self.assertEqual(next_fire("0 0 * * MON", dt(2026, 12, 1)), dt(2026, 12, 7))

    def test_star_dow_uses_only_dom(self):
        self.assertEqual(next_fire("0 0 13 * *", dt(2026, 12, 1)), dt(2026, 12, 13))

    def test_restricted_star_is_a_restriction(self):
        self.assertEqual(next_fire("0 0 */1 * MON", dt(2026, 12, 1)), dt(2026, 12, 2))

    def test_weekend_names(self):
        self.assertEqual(next_fire("0 12 * * SAT,SUN", dt(2026, 12, 1)), dt(2026, 12, 5, 12))
        self.assertEqual(next_fire("0 12 * * 7", dt(2026, 12, 1)), dt(2026, 12, 6, 12))

    def test_impossible_expressions_raise(self):
        for expr in ["0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2 *"]:
            with self.subTest(expr=expr), self.assertRaises(CronError):
                next_fire(expr, dt(2026, 12, 1))

    def test_possible_with_weekday_or_rule(self):
        # Only February is allowed, and the first Monday of February 2027 is the 1st.
        self.assertEqual(next_fire("0 0 30 2 MON", dt(2026, 12, 1)), dt(2027, 2, 1))

    def test_invalid_expression_raises(self):
        with self.assertRaises(CronError):
            next_fire("0 0 * *", dt(2026, 12, 1))

    def test_timezone_aware_rejected(self):
        from datetime import timezone

        with self.assertRaises(ValueError):
            next_fire("* * * * *", datetime(2026, 12, 1, tzinfo=timezone.utc))

    def test_range_limits(self):
        self.assertEqual(next_fire("0 0 1 1 *", dt(9998, 6, 1)), dt(9999, 1, 1))
        self.assertEqual(next_fire("* * * * *", dt(9999, 12, 31, 23, 58, 30)), dt(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            next_fire("* * * * *", dt(9999, 12, 31, 23, 59, 30))
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", dt(9999, 6, 1))
        with self.assertRaises(CronError):
            next_fire("0 0 29 2 *", dt(9996, 3, 1))

    def test_many_lookups_stay_fast(self):
        cases = [
            ("0 0 29 2 *", dt(2096, 2, 29)),
            ("0 0 29 2 *", dt(9990, 1, 1)),
            ("59 23 31 12 *", dt(1, 1, 1)),
            ("0 0 31 1,3,5,7,8,10,12 *", dt(9998, 1, 1)),
            ("0 0 1 1 *", dt(9998, 12, 31, 23, 0)),
            ("0 0 29 2 1", dt(9000, 3, 1)),
        ]
        for expr, after in cases:
            with self.subTest(expr=expr, after=after):
                start = time.perf_counter()
                try:
                    next_fire(expr, after)
                except CronError:
                    pass
                elapsed = time.perf_counter() - start
                self.assertLess(elapsed, 0.05)


class PrevFireTests(unittest.TestCase):
    def test_strictly_earlier(self):
        self.assertEqual(prev_fire("0 0 * * *", dt(2026, 12, 1, 0, 0)), dt(2026, 11, 30))
        self.assertEqual(prev_fire("0 0 * * *", dt(2026, 12, 1, 0, 0, 1)), dt(2026, 12, 1))
        self.assertEqual(prev_fire("0 0 * * *", dt(2026, 12, 1, 0, 0, 0, 1)), dt(2026, 12, 1))
        self.assertEqual(prev_fire("0 0 * * *", dt(2026, 12, 1, 12)), dt(2026, 12, 1))

    def test_result_is_minute_aligned(self):
        result = prev_fire("* * * * *", dt(2026, 12, 1, 10, 0, 30))
        self.assertEqual(result, dt(2026, 12, 1, 10, 0))

    def test_leap_day(self):
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2104, 2, 29)), dt(2096, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2100, 3, 1)), dt(2096, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2000, 3, 1)), dt(2000, 2, 29))

    def test_day_rule_or(self):
        self.assertEqual(prev_fire("0 0 13 * FRI", dt(2026, 12, 13)), dt(2026, 12, 11))
        self.assertEqual(prev_fire("0 0 13 * FRI", dt(2026, 12, 4)), dt(2026, 11, 27))
        self.assertEqual(prev_fire("0 0 13 * FRI", dt(2026, 11, 14)), dt(2026, 11, 13))

    def test_impossible_expressions_raise(self):
        for expr in ["0 0 30 2 *", "0 0 31 4,6,9,11 *"]:
            with self.subTest(expr=expr), self.assertRaises(CronError):
                prev_fire(expr, dt(2026, 12, 1))

    def test_range_limits(self):
        self.assertEqual(prev_fire("* * * * *", dt(1, 1, 1, 0, 1)), dt(1, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", dt(1, 1, 1))
        self.assertEqual(prev_fire("0 0 1 1 *", dt(1, 1, 1, 0, 0, 30)), dt(1, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("0 0 1 1 *", dt(1, 1, 1))
        self.assertEqual(prev_fire("0 0 1 1 *", dt(9999, 12, 31)), dt(9999, 1, 1))

    def test_many_lookups_stay_fast(self):
        cases = [
            ("0 0 29 2 *", dt(2104, 2, 28)),
            ("0 0 29 2 *", dt(9999, 1, 1)),
            ("59 23 31 12 *", dt(9999, 12, 31)),
            ("0 0 31 1,3,5,7,8,10,12 *", dt(2, 1, 1)),
            ("0 0 1 1 *", dt(2, 12, 31, 23, 0)),
        ]
        for expr, before in cases:
            with self.subTest(expr=expr, before=before):
                start = time.perf_counter()
                try:
                    prev_fire(expr, before)
                except CronError:
                    pass
                elapsed = time.perf_counter() - start
                self.assertLess(elapsed, 0.05)


class FiresBetweenTests(unittest.TestCase):
    def test_half_open_interval(self):
        fires = fires_between("*/15 * * * *", dt(2026, 12, 1, 0, 0), dt(2026, 12, 1, 1, 0))
        self.assertEqual(fires, [dt(2026, 12, 1, h, m) for h in [0] for m in (0, 15, 30, 45)])

    def test_start_with_seconds_is_rounded_up(self):
        fires = fires_between("*/15 * * * *", dt(2026, 12, 1, 0, 0, 1), dt(2026, 12, 1, 0, 31))
        self.assertEqual(fires, [dt(2026, 12, 1, 0, 15), dt(2026, 12, 1, 0, 30)])

    def test_end_with_seconds(self):
        fires = fires_between("*/15 * * * *", dt(2026, 12, 1), dt(2026, 12, 1, 0, 30, 1))
        self.assertEqual(fires, [dt(2026, 12, 1, 0, 0), dt(2026, 12, 1, 0, 15), dt(2026, 12, 1, 0, 30)])

    def test_equal_bounds_is_empty(self):
        self.assertEqual(fires_between("* * * * *", dt(2026, 12, 1), dt(2026, 12, 1)), [])

    def test_reversed_bounds_raise(self):
        with self.assertRaises(ValueError):
            fires_between("* * * * *", dt(2026, 12, 2), dt(2026, 12, 1))

    def test_impossible_expression_is_empty(self):
        self.assertEqual(fires_between("0 0 30 2 *", dt(2000, 1, 1), dt(2100, 1, 1)), [])

    def test_leap_days_across_century(self):
        fires = fires_between("0 0 29 2 *", dt(2096, 1, 1), dt(2105, 1, 1))
        self.assertEqual(fires, [dt(2096, 2, 29), dt(2104, 2, 29)])

    def test_up_to_datetime_max(self):
        fires = fires_between("0 0 1 1 *", dt(9999, 1, 1), datetime.max)
        self.assertEqual(fires, [dt(9999, 1, 1)])

    def test_matches_next_fire_iteration(self):
        expr = "7,37 9-17/2 * * MON-FRI"
        start, end = dt(2026, 12, 1), dt(2026, 12, 15)
        expected = []
        t = start - MINUTE
        while True:
            t = next_fire(expr, t)
            if t >= end:
                break
            expected.append(t)
        self.assertEqual(fires_between(expr, start, end), expected)


def brute_matches(expr, cron, moment):
    """Independent check of one minute against an expression, straight from the rules."""
    if moment.minute not in cron.minutes or moment.hour not in cron.hours:
        return False
    if moment.month not in cron.months:
        return False
    dom_field, dow_field = expr.split()[2], expr.split()[4]
    dom_ok = moment.day in cron.days
    dow_ok = moment.isoweekday() % 7 in cron.weekdays
    if dom_field == "*" and dow_field == "*":
        return True
    if dom_field == "*":
        return dow_ok
    if dow_field == "*":
        return dom_ok
    return dom_ok or dow_ok


def brute_fires(expr, start, end):
    cron = Cron(expr)
    fires = []
    t = start
    while t < end:
        if brute_matches(expr, cron, t):
            fires.append(t)
        t += MINUTE
    return fires


MINUTE_CHOICES = ["*", "*/7", "0,30", "5-20/5", "59", "13", "0-59/20"]
HOUR_CHOICES = ["*", "*/6", "9-17", "0", "23", "1,13", "*/5"]
DOM_CHOICES = ["*", "*/5", "1-10", "13,29", "31", "15", "*/1", "2-30/9"]
MONTH_CHOICES = ["*", "*", "1-12/3", "2", "jan-jun", "7,8", "*/4"]
DOW_CHOICES = ["*", "MON-FRI", "0", "SAT,SUN", "2/2", "7", "*/3", "*", "5-7"]


class RandomisedAgreementTests(unittest.TestCase):
    """Compare the field-jumping search with a minute-by-minute scan over a short window."""

    def test_random_expressions_agree_with_brute_force(self):
        rng = random.Random(20261201)
        window = timedelta(days=2)
        for _ in range(60):
            expr = " ".join(
                rng.choice(choices)
                for choices in (MINUTE_CHOICES, HOUR_CHOICES, DOM_CHOICES, MONTH_CHOICES, DOW_CHOICES)
            )
            start = dt(2024, 1, 1) + timedelta(minutes=rng.randrange(60 * 24 * 800))
            if rng.random() < 0.3:
                start += timedelta(seconds=rng.randrange(60), microseconds=rng.randrange(10**6))
            end = start + window
            ceil_start = start if start.second == 0 and start.microsecond == 0 else (
                start.replace(second=0, microsecond=0) + MINUTE
            )
            expected = brute_fires(expr, ceil_start, end)
            with self.subTest(expr=expr, start=start):
                self.assertEqual(fires_between(expr, start, end), expected)
                if expected:
                    later = [t for t in expected if t > start]
                    if later:
                        self.assertEqual(next_fire(expr, start), later[0])
                    self.assertEqual(prev_fire(expr, end), expected[-1])


if __name__ == "__main__":
    unittest.main()
