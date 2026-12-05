import random
import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


def dt(*args):
    return datetime(*args)


class NextFireTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(next_fire("*/15 * * * *", dt(2026, 1, 1, 10, 7, 30)), dt(2026, 1, 1, 10, 15))

    def test_strictly_later(self):
        self.assertEqual(next_fire("*/15 * * * *", dt(2026, 1, 1, 10, 15)), dt(2026, 1, 1, 10, 30))
        self.assertEqual(next_fire("*/15 * * * *", dt(2026, 1, 1, 10, 15, 0, 1)), dt(2026, 1, 1, 10, 30))

    def test_seconds_are_dropped_from_result(self):
        result = next_fire("* * * * *", dt(2026, 1, 1, 10, 0, 59, 999999))
        self.assertEqual(result, dt(2026, 1, 1, 10, 1))
        self.assertEqual((result.second, result.microsecond), (0, 0))

    def test_accepts_cron_object(self):
        self.assertEqual(next_fire(Cron("@hourly"), dt(2026, 1, 1, 10, 30)), dt(2026, 1, 1, 11))

    def test_crosses_month_and_year(self):
        self.assertEqual(next_fire("0 0 * * *", dt(2026, 12, 31, 12)), dt(2027, 1, 1))

    def test_day_rule_or(self):
        # Every 13th and every Friday.
        fires = fires_between("0 0 13 * FRI", dt(2026, 12, 1), dt(2027, 1, 1))
        self.assertEqual(
            [f.day for f in fires], [4, 11, 13, 18, 25]
        )

    def test_day_rule_and_when_one_side_is_wildcard(self):
        fires = fires_between("0 0 13 * *", dt(2026, 12, 1), dt(2027, 1, 1))
        self.assertEqual([f.day for f in fires], [13])
        fires = fires_between("0 0 * * FRI", dt(2026, 12, 1), dt(2026, 12, 15))
        self.assertEqual([f.day for f in fires], [4, 11])

    def test_wildcard_star_slash_one_is_a_restriction(self):
        # "*/1" covers every day, and it is restricted, so OR applies: fires daily.
        fires = fires_between("0 0 */1 * MON", dt(2026, 12, 1), dt(2026, 12, 8))
        self.assertEqual(len(fires), 7)

    def test_weekday_seven_is_sunday(self):
        self.assertEqual(next_fire("0 0 * * 7", dt(2026, 12, 1)), dt(2026, 12, 6))
        self.assertEqual(next_fire("0 0 * * 0", dt(2026, 12, 1)), dt(2026, 12, 6))

    def test_leap_day(self):
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 2, 28, 23, 59)), dt(2096, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 2, 29)), dt(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2099, 3, 1)), dt(2104, 2, 29))
        self.assertEqual(
            fires_between("0 0 29 2 *", dt(2000, 2, 1), dt(2000, 3, 1)), [dt(2000, 2, 29)]
        )

    def test_end_of_datetime_range(self):
        self.assertEqual(next_fire("59 23 * * *", dt(9999, 12, 31, 23, 58)), dt(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            next_fire("0 0 * * *", dt(9999, 12, 31, 12))
        with self.assertRaises(CronError):
            next_fire("0 0 29 2 *", dt(9996, 3, 1))

    def test_impossible_expressions(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2 *"):
            with self.subTest(expr=expr):
                with self.assertRaises(CronError):
                    next_fire(expr, dt(2026, 1, 1))
                with self.assertRaises(CronError):
                    prev_fire(expr, dt(2026, 1, 1))
                self.assertEqual(fires_between(expr, dt(2000, 1, 1), dt(2030, 1, 1)), [])

    def test_impossible_day_of_month_with_weekday_is_possible(self):
        # The OR rule means the Mondays of February still fire.
        self.assertEqual(next_fire("0 0 30 2 MON", dt(2026, 1, 1)), dt(2026, 2, 2))
        self.assertEqual(prev_fire("0 0 30 2 MON", dt(2026, 3, 1)), dt(2026, 2, 23))


class PrevFireTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(prev_fire("*/15 * * * *", dt(2026, 1, 1, 10, 7, 30)), dt(2026, 1, 1, 10, 0))

    def test_strictly_earlier(self):
        self.assertEqual(prev_fire("*/15 * * * *", dt(2026, 1, 1, 10, 15)), dt(2026, 1, 1, 10, 0))
        self.assertEqual(prev_fire("*/15 * * * *", dt(2026, 1, 1, 10, 15, 30)), dt(2026, 1, 1, 10, 15))
        self.assertEqual(prev_fire("*/15 * * * *", dt(2026, 1, 1, 10, 15, 0, 1)), dt(2026, 1, 1, 10, 15))

    def test_crosses_month_and_year(self):
        self.assertEqual(prev_fire("0 0 * * *", dt(2027, 1, 1)), dt(2026, 12, 31))
        self.assertEqual(prev_fire("0 0 1 * *", dt(2026, 3, 1)), dt(2026, 2, 1))

    def test_day_rule_or(self):
        self.assertEqual(prev_fire("0 0 13 * FRI", dt(2026, 12, 1)), dt(2026, 11, 27))

    def test_leap_day(self):
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2104, 2, 29)), dt(2096, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2104, 3, 1)), dt(2104, 2, 29))

    def test_start_of_datetime_range(self):
        self.assertEqual(prev_fire("0 0 * * *", dt(1, 1, 2)), dt(1, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("0 0 * * *", dt(1, 1, 1))
        # Year 4 is the first leap year, so the search from 0004-02-29 has nothing earlier.
        self.assertEqual(prev_fire("0 0 29 2 *", dt(4, 3, 1)), dt(4, 2, 29))
        with self.assertRaises(CronError):
            prev_fire("0 0 29 2 *", dt(4, 2, 29))

    def test_result_has_no_seconds(self):
        result = prev_fire("* * * * *", dt(2026, 1, 1, 10, 0, 30, 5))
        self.assertEqual(result, dt(2026, 1, 1, 10, 0))
        self.assertEqual((result.second, result.microsecond), (0, 0))


class FiresBetweenTests(unittest.TestCase):
    def test_half_open_interval(self):
        self.assertEqual(
            fires_between("0 * * * *", dt(2026, 1, 1, 10), dt(2026, 1, 1, 12)),
            [dt(2026, 1, 1, 10), dt(2026, 1, 1, 11)],
        )

    def test_start_is_inclusive_when_aligned(self):
        self.assertEqual(
            fires_between("0 * * * *", dt(2026, 1, 1, 10), dt(2026, 1, 1, 10, 0, 1)),
            [dt(2026, 1, 1, 10)],
        )

    def test_unaligned_start_skips_earlier_fire(self):
        self.assertEqual(
            fires_between("0 * * * *", dt(2026, 1, 1, 10, 0, 1), dt(2026, 1, 1, 12)),
            [dt(2026, 1, 1, 11)],
        )

    def test_end_is_exclusive(self):
        self.assertEqual(fires_between("0 * * * *", dt(2026, 1, 1, 10), dt(2026, 1, 1, 10)), [])

    def test_end_before_start_raises(self):
        with self.assertRaises(ValueError):
            fires_between("0 * * * *", dt(2026, 1, 1, 10), dt(2026, 1, 1, 9))

    def test_empty_when_no_fires(self):
        self.assertEqual(fires_between("0 0 1 1 *", dt(2026, 1, 2), dt(2026, 12, 31)), [])

    def test_ends_at_datetime_maximum(self):
        self.assertEqual(
            fires_between("59 23 31 12 *", dt(9999, 12, 31), dt(9999, 12, 31, 23, 59, 59)),
            [dt(9999, 12, 31, 23, 59)],
        )


class PerformanceTests(unittest.TestCase):
    EXPRESSIONS = [
        "0 0 29 2 *",
        "0 0 31 1 *",
        "59 23 31 12 *",
        "0 0 13 * FRI",
        "*/7 */5 1 */5 *",
        "0 0 * * 0",
        "1 2 3 4 5",
    ]
    AFTERS = [
        dt(1, 1, 1),
        dt(1, 12, 31, 23, 59, 59),
        dt(1999, 6, 15, 12, 0),
        dt(2096, 2, 29),
        dt(2100, 3, 1),
        dt(9998, 1, 1),
        dt(9998, 12, 31, 23, 59, 59),
    ]

    def test_searches_are_fast(self):
        for expr in self.EXPRESSIONS:
            for after in self.AFTERS:
                for search in (next_fire, prev_fire):
                    with self.subTest(expr=expr, after=after, search=search.__name__):
                        started = time.perf_counter()
                        try:
                            search(expr, after)
                        except CronError:
                            pass
                        elapsed = time.perf_counter() - started
                        self.assertLess(elapsed, 0.05)


class BruteForceTests(unittest.TestCase):
    """Compare the searches against a minute-by-minute scan over a short window."""

    WINDOW = timedelta(days=3)

    @staticmethod
    def random_field(rng, low, high, star_high):
        """Return (text, allowed values) for a random field, with 7 meaning Sunday in dow."""
        if rng.random() < 0.3:
            return "*", set(range(low, star_high + 1))
        items, values = [], set()
        for _ in range(rng.randint(1, 3)):
            kind = rng.random()
            if kind < 0.4:
                n = rng.randint(low, high)
                items.append(str(n))
                values.add(n)
            elif kind < 0.7:
                a = rng.randint(low, high)
                b = rng.randint(a, high)
                items.append(f"{a}-{b}")
                values.update(range(a, b + 1))
            else:
                step = rng.randint(1, 6)
                a = rng.randint(low, high)
                b = rng.randint(a, high)
                items.append(f"{a}-{b}/{step}")
                values.update(range(a, b + 1, step))
        return ",".join(items), values

    def random_expression(self, rng):
        minute, minute_values = self.random_field(rng, 0, 59, 59)
        hour, hour_values = self.random_field(rng, 0, 23, 23)
        dom, dom_values = self.random_field(rng, 1, 31, 31)
        month, month_values = self.random_field(rng, 1, 12, 12)
        dow, dow_values = self.random_field(rng, 0, 7, 6)
        expr = " ".join((minute, hour, dom, month, dow))
        dow_days = {v % 7 for v in dow_values}
        return expr, minute_values, hour_values, dom_values, dow, month_values, dow_days

    @staticmethod
    def matches(moment, minutes, hours, doms, months, dow_days, dom_restricted, dow_restricted):
        if moment.minute not in minutes or moment.hour not in hours or moment.month not in months:
            return False
        in_dom = moment.day in doms
        in_dow = moment.isoweekday() % 7 in dow_days
        if dom_restricted and dow_restricted:
            return in_dom or in_dow
        return in_dom and in_dow

    def test_random_expressions_match_brute_force(self):
        rng = random.Random(20261201)
        checked = 0
        for _ in range(150):
            (expr, minutes, hours, doms, dow, months, dow_days) = self.random_expression(rng)
            dom_text = expr.split()[2]
            dom_restricted = dom_text != "*"
            dow_restricted = dow != "*"
            after = dt(2025, 1, 1) + timedelta(minutes=rng.randint(0, 2 * 365 * 24 * 60))
            args = (minutes, hours, doms, months, dow_days, dom_restricted, dow_restricted)

            # Forward: scan minutes after `after`.
            expected = None
            moment = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
            limit = after + self.WINDOW
            while moment <= limit:
                if self.matches(moment, *args):
                    expected = moment
                    break
                moment += timedelta(minutes=1)
            try:
                actual = next_fire(expr, after)
            except CronError:
                actual = None
            if expected is None:
                self.assertTrue(actual is None or actual > limit, msg=expr)
            else:
                self.assertEqual(actual, expected, msg=f"{expr} after {after}")
                checked += 1

            # Backward: scan minutes before `before`.
            before = after
            expected = None
            moment = before.replace(second=0, microsecond=0)
            if moment == before:
                moment -= timedelta(minutes=1)
            floor_limit = before - self.WINDOW
            while moment >= floor_limit:
                if self.matches(moment, *args):
                    expected = moment
                    break
                moment -= timedelta(minutes=1)
            try:
                actual = prev_fire(expr, before)
            except CronError:
                actual = None
            if expected is None:
                self.assertTrue(actual is None or actual < floor_limit, msg=expr)
            else:
                self.assertEqual(actual, expected, msg=f"{expr} before {before}")
                checked += 1
        self.assertGreater(checked, 100)


if __name__ == "__main__":
    unittest.main()
