"""Tests for cronx. Run from the repository root: python -m unittest"""

import random
import time
import unittest
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


def dt(*args):
    return datetime(*args)


class ParseTests(unittest.TestCase):
    def test_expanded_values(self):
        c = Cron("*/15 5-20/10 1,15 jan,jul MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 15))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (1, 7))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_leading_zeros_and_steps_from_range_start(self):
        self.assertEqual(Cron("05 0 * * *").minutes, (5,))
        self.assertEqual(Cron("0 0 * * *").hours, (0,))
        self.assertEqual(Cron("0 0 * MAR/2 *").months, (3, 5, 7, 9, 11))
        self.assertEqual(Cron("0 0 * * 1/3").weekdays, (0, 1, 4))  # 1-7/3 = 1,4,7 -> 0

    def test_sunday_seven_and_full_week(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * *").weekdays, (0, 1, 2, 3, 4, 5, 6))

    def test_names_case_insensitive(self):
        self.assertEqual(Cron("0 0 * Jan,JUL *").months, (1, 7))
        self.assertEqual(Cron("0 0 * * fri").weekdays, (5,))

    def test_whitespace_rules(self):
        self.assertEqual(str(Cron("  0\t0 * * *\t ")), "0\t0 * * *")
        self.assertEqual(Cron("0  0   * *  *").days, tuple(range(1, 32)))
        with self.assertRaises(CronError):
            Cron("0\n0 * * *")
        with self.assertRaises(CronError):
            Cron("0 0 * * *")

    def test_macros(self):
        self.assertEqual(Cron("  @WEEKLY ").minutes, (0,))
        self.assertEqual(str(Cron("  @WEEKLY ")), "@WEEKLY")
        self.assertEqual(Cron("@annually"), Cron("@yearly"))
        self.assertEqual(Cron("@midnight"), Cron("@daily"))
        for bad in ("@reboot", "@", "@ daily", "@every 5m"):
            with self.assertRaises(CronError, msg=bad):
                Cron(bad)

    def test_errors_name_field(self):
        cases = {
            "60 * * * *": "minute",
            "* 24 * * *": "hour",
            "* * 0 * *": "day of month",
            "* * * 13 *": "month",
            "* * * * 8": "day of week",
            "* * * * MON-FRI/0": "day of week",
        }
        for expr, label in cases.items():
            with self.assertRaises(CronError, msg=expr) as ctx:
                Cron(expr)
            self.assertIn(label, str(ctx.exception))

    def test_invalid_expressions(self):
        bad = [
            "",
            "* * * *",
            "* * * * * *",
            "1,,2 * * * *",
            ", * * * *",
            "*/ * * * *",
            "*/0 * * * *",
            "5-3 * * * *",
            "-1 * * * *",
            "1- * * * *",
            "1-2-3 * * * *",
            "a * * * *",
            "* * * JAN * *",
            "* * * * JAN",
            "* * * * MONDAY",
            "* * * * SUN-7-1",
            "* * * FOO *",
            "1.5 * * * *",
            "*/5x * * * *",
            "0 0 * * 5-SUN",
            "1/ * * * *",
            "/5 * * * *",
            "* * * * 0 extra",
        ]
        for expr in bad:
            with self.assertRaises(CronError, msg=repr(expr)):
                Cron(expr)

    def test_huge_numbers_are_cron_error_not_value_error(self):
        with self.assertRaises(CronError):
            Cron("9" * 5000 + " * * * *")
        # A step larger than the range only keeps the range start.
        self.assertEqual(Cron("0 0 * * */" + "9" * 5000).weekdays, (0,))
        self.assertEqual(Cron("000 0 * * *").minutes, (0,))

    def test_non_string_is_cron_error(self):
        with self.assertRaises(CronError):
            Cron(None)

    def test_cron_error_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))


class EqualityTests(unittest.TestCase):
    def test_equivalent_expressions(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))

    def test_different_day_rules(self):
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * *"))

    def test_str_and_repr(self):
        self.assertEqual(str(Cron(" 0 0 * * 7 ")), "0 0 * * 7")
        self.assertEqual(repr(Cron("@weekly")), "Cron('@weekly')")


class DayRuleTests(unittest.TestCase):
    def test_either_restricted_day_matches(self):
        # 2026-12-13 is a Sunday and the 13th; 2026-12-04 is a Friday; 2026-12-11 is a Friday.
        fires = fires_between("0 0 13 * FRI", dt(2026, 12, 1), dt(2026, 12, 20))
        self.assertEqual(fires, [dt(2026, 12, 4, 0, 0), dt(2026, 12, 11), dt(2026, 12, 13), dt(2026, 12, 18)])

    def test_star_day_of_month_uses_weekday_only(self):
        fires = fires_between("0 0 * * MON", dt(2026, 12, 1), dt(2026, 12, 9))
        self.assertEqual(fires, [dt(2026, 12, 7)])

    def test_star_weekday_uses_day_of_month_only(self):
        self.assertEqual(
            fires_between("0 0 1,2 * *", dt(2026, 12, 1), dt(2026, 12, 4)),
            [dt(2026, 12, 1), dt(2026, 12, 2)],
        )

    def test_step_one_counts_as_restriction(self):
        fires = fires_between("0 0 */1 * MON", dt(2026, 12, 1), dt(2026, 12, 4))
        self.assertEqual(len(fires), 3)


class SearchTests(unittest.TestCase):
    def test_next_fire_strictly_later(self):
        self.assertEqual(next_fire("*/15 * * * *", dt(2026, 1, 1, 10, 0)), dt(2026, 1, 1, 10, 15))
        self.assertEqual(next_fire("*/15 * * * *", dt(2026, 1, 1, 10, 0, 30)), dt(2026, 1, 1, 10, 15))
        self.assertEqual(next_fire("0 * * * *", dt(2026, 1, 1, 23, 59, 59, 999999)), dt(2026, 1, 2, 0, 0))

    def test_prev_fire_strictly_earlier(self):
        self.assertEqual(prev_fire("*/15 * * * *", dt(2026, 1, 1, 10, 15)), dt(2026, 1, 1, 10, 0))
        self.assertEqual(prev_fire("*/15 * * * *", dt(2026, 1, 1, 10, 15, 1)), dt(2026, 1, 1, 10, 15))
        self.assertEqual(prev_fire("0 0 * * *", dt(2026, 1, 1, 0, 0)), dt(2025, 12, 31, 0, 0))

    def test_next_and_prev_across_months_and_years(self):
        self.assertEqual(next_fire("0 0 1 1 *", dt(2026, 6, 1)), dt(2027, 1, 1))
        self.assertEqual(prev_fire("0 0 1 1 *", dt(2026, 1, 1)), dt(2025, 1, 1))
        self.assertEqual(prev_fire("0 0 1 1 *", dt(2026, 1, 1, 0, 0, 1)), dt(2026, 1, 1))

    def test_leap_day(self):
        self.assertEqual(next_fire("0 0 29 2 *", dt(2026, 1, 1)), dt(2028, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2000, 2, 29)), dt(2004, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 2, 29)), dt(2104, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2104, 2, 29)), dt(2096, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2100, 3, 1)), dt(2096, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2096, 2, 29)), dt(2092, 2, 29))

    def test_never_firing_raises_quickly(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *"):
            start = time.perf_counter()
            with self.assertRaises(CronError):
                next_fire(expr, dt(2026, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(expr, dt(2026, 1, 1))
            self.assertEqual(fires_between(expr, dt(2026, 1, 1), dt(2030, 1, 1)), [])
            self.assertLess(time.perf_counter() - start, 1.0)

    def test_datetime_range_edges(self):
        self.assertEqual(next_fire("0 0 1 1 *", dt(9998, 6, 1)), dt(9999, 1, 1))
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", dt(9999, 6, 1))
        with self.assertRaises(CronError):
            next_fire("* * * * *", dt(9999, 12, 31, 23, 59, 30))
        with self.assertRaises(CronError):
            prev_fire("0 0 1 1 *", dt(1, 1, 1))
        self.assertEqual(fires_between("0 0 1 1 *", dt(9999, 6, 1), dt(9999, 12, 31, 23, 59)), [])

    def test_searches_are_fast(self):
        cases = [
            ("0 0 29 2 *", dt(2097, 3, 1)),
            ("0 0 29 2 MON", dt(1, 1, 1)),
            ("59 23 31 12 *", dt(1, 1, 1)),
            ("0 0 * 2 *", dt(9998, 1, 1)),
        ]
        for expr, when in cases:
            start = time.perf_counter()
            next_fire(expr, when)
            prev_fire(expr, dt(9999, 12, 31, 23, 59))
            self.assertLess(time.perf_counter() - start, 0.05, expr)

    def test_fires_between(self):
        self.assertEqual(
            fires_between("0 12 * * *", dt(2026, 1, 1), dt(2026, 1, 4)),
            [dt(2026, 1, 1, 12), dt(2026, 1, 2, 12), dt(2026, 1, 3, 12)],
        )
        # start inclusive, end exclusive, seconds in start are rounded up
        self.assertEqual(
            fires_between("0 12 * * *", dt(2026, 1, 1, 12), dt(2026, 1, 2, 12)),
            [dt(2026, 1, 1, 12)],
        )
        self.assertEqual(fires_between("0 12 * * *", dt(2026, 1, 1, 12, 0, 1), dt(2026, 1, 2, 12)), [])
        self.assertEqual(fires_between("0 12 * * *", dt(2026, 1, 1), dt(2026, 1, 1)), [])

    def test_fires_between_rejects_reversed_range(self):
        with self.assertRaises(ValueError):
            fires_between("* * * * *", dt(2026, 1, 2), dt(2026, 1, 1))

    def test_accepts_cron_objects(self):
        c = Cron("@hourly")
        self.assertEqual(next_fire(c, dt(2026, 1, 1, 0, 30)), dt(2026, 1, 1, 1))

    def test_results_have_zero_seconds(self):
        result = next_fire("* * * * *", dt(2026, 1, 1, 0, 0, 5, 7))
        self.assertEqual((result.second, result.microsecond), (0, 0))

    def test_fires_between_matches_brute_force(self):
        expr = "*/7 3-5 1,15 * MON-WED"
        c = Cron(expr)
        start, end = dt(2026, 2, 1), dt(2026, 3, 1)
        brute = []
        t = start
        while t < end:
            if (
                t.minute in c.minutes
                and t.hour in c.hours
                and t.month in c.months
                and c._matches_day(t.day, (t.weekday() + 1) % 7)
            ):
                brute.append(t)
            t += timedelta(minutes=1)
        self.assertEqual(fires_between(expr, start, end), brute)

class DifferentialTests(unittest.TestCase):
    """Random expressions: the search agrees with a day-by-day brute force over two years."""

    def test_random_expressions_match_brute_force(self):
        rng = random.Random(7)

        def field(low, high):
            items = []
            for _ in range(rng.randint(1, 3)):
                roll = rng.random()
                if roll < 0.3:
                    item = "*"
                elif roll < 0.5:
                    a = rng.randint(low, high)
                    item = f"{a}-{rng.randint(a, high)}"
                else:
                    item = str(rng.randint(low, high))
                if rng.random() < 0.25:
                    item += f"/{rng.randint(1, 5)}"
                items.append(item)
            return ",".join(items)

        start, end = dt(2026, 1, 1), dt(2027, 1, 1)
        for _ in range(25):
            expr = " ".join([field(0, 59), field(0, 23), field(1, 31), field(1, 12), field(0, 7)])
            cron = Cron(expr)
            brute = []
            day = start
            while day < end:
                if day.month in cron.months and cron._matches_day(day.day, (day.weekday() + 1) % 7):
                    brute.extend(day.replace(hour=h, minute=m) for h in cron.hours for m in cron.minutes)
                day += timedelta(days=1)
            self.assertEqual(fires_between(expr, start, end), brute, expr)
            if brute:
                probe = brute[len(brute) // 2] - timedelta(seconds=rng.randint(0, 59))
                after = bisect_right(brute, probe)
                before = bisect_left(brute, probe)
                self.assertEqual(next_fire(expr, probe), brute[after], expr)
                if before > 0:
                    self.assertEqual(prev_fire(expr, probe), brute[before - 1], expr)


class RandomSpeedTests(unittest.TestCase):
    def test_random_expressions_search_fast_across_all_years(self):
        rng = random.Random(3)

        def field(low, high):
            items = []
            for _ in range(rng.randint(1, 2)):
                roll = rng.random()
                if roll < 0.3:
                    item = "*"
                elif roll < 0.5:
                    a = rng.randint(low, high)
                    item = f"{a}-{rng.randint(a, high)}"
                else:
                    item = str(rng.randint(low, high))
                if rng.random() < 0.2:
                    item += f"/{rng.randint(1, 7)}"
                items.append(item)
            return ",".join(items)

        for _ in range(100):
            expr = " ".join([field(0, 59), field(0, 23), field(1, 31), field(1, 12), field(0, 7)])
            after = dt(rng.randint(1, 9998), rng.randint(1, 12), rng.randint(1, 28), rng.randint(0, 23))
            for search in (next_fire, prev_fire):
                start = time.perf_counter()
                try:
                    search(expr, after)
                except CronError:
                    pass
                self.assertLess(time.perf_counter() - start, 0.05, expr)


if __name__ == "__main__":
    unittest.main()
