import random
import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


def dt(*args):
    return datetime(*args)


class ParseTests(unittest.TestCase):
    def test_basic_fields(self):
        c = Cron("*/15 9-17 1,15 JAN-MAR MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, tuple(range(9, 18)))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (1, 2, 3))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_steps_count_from_start_of_range(self):
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("3/20 * * * *").minutes, (3, 23, 43))
        self.assertEqual(Cron("* * * MAR/2 *").months, (3, 5, 7, 9, 11))

    def test_leading_zeros_and_lone_star_in_dow(self):
        self.assertEqual(Cron("05 00 * * *").minutes, (5,))
        self.assertEqual(Cron("* * * * *").weekdays, tuple(range(7)))
        self.assertEqual(Cron("* * * * */2").weekdays, (0, 2, 4, 6))

    def test_dow_seven_is_sunday(self):
        self.assertEqual(Cron("* * * * 7").weekdays, (0,))
        self.assertEqual(Cron("* * * * 0,7").weekdays, (0,))
        self.assertEqual(Cron("* * * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("* * * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("* * * * 7/3").weekdays, (0,))

    def test_names_case_insensitive(self):
        self.assertEqual(Cron("* * * jan,JUL *").months, (1, 7))
        self.assertEqual(Cron("* * * * mon-Fri").weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(Cron("* * * MAR/2 *").months, (3, 5, 7, 9, 11))

    def test_str_strips_whitespace(self):
        self.assertEqual(str(Cron("  \t0 0 * * *\t ")), "0 0 * * *")
        self.assertEqual(str(Cron("\n@daily\n")), "@daily")

    def test_tabs_and_multiple_spaces_separate_fields(self):
        self.assertEqual(Cron("0\t0  *\t\t*   *").hours, (0,))

    def test_macros(self):
        self.assertEqual(Cron("@YEARLY"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@annually"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@monthly"), Cron("0 0 1 * *"))
        self.assertEqual(Cron("@weekly"), Cron("0 0 * * 0"))
        self.assertEqual(Cron("@daily"), Cron("0 0 * * *"))
        self.assertEqual(Cron("@midnight"), Cron("0 0 * * *"))
        self.assertEqual(Cron("@hourly"), Cron("0 * * * *"))

    def test_invalid_expressions(self):
        bad = [
            "",
            "   ",
            "* * * *",
            "* * * * * *",
            "0\n0 * * *",
            "0\r0 * * * *",
            "1,,2 * * * *",
            ",1 * * * *",
            "1, * * * *",
            "*/0 * * * *",
            "*/ * * * *",
            "*/-1 * * * *",
            "1/ * * * *",
            "1/2/3 * * * *",
            "5-3 * * * *",
            "-5 * * * *",
            "1- * * * *",
            "1-2-3 * * * *",
            "60 * * * *",
            "* 24 * * *",
            "* * 0 * *",
            "* * 32 * *",
            "* * * 0 *",
            "* * * 13 *",
            "* * * * 8",
            "* * * * 9-10",
            "* * * * 2-9",
            "+5 * * * *",
            "1.5 * * * *",
            "? * * * *",
            "L * * * *",
            "@sometimes",
            "@",
            "@daily extra",
            "@reboot",
            "0 0 * * MONDAY",
            "0 0 JAN * *",
            "0 0 * * SUN-",
            "0 0 SAT-SUN * *",
            "0 0 * * FRI-MON",
            "* * * FOO *",
            "* * * jaN-FEB,JAN-",
            "0 0 * * 0 0",
        ]
        for expr in bad:
            with self.subTest(expr=expr):
                with self.assertRaises(CronError):
                    Cron(expr)

    def test_error_names_field(self):
        cases = {
            "60 * * * *": "minute",
            "* 24 * * *": "hour",
            "* * 0 * *": "day of month",
            "* * * 13 *": "month",
            "* * * * 8": "day of week",
            "* * * * MON-": "day of week",
        }
        for expr, field in cases.items():
            with self.subTest(expr=expr):
                with self.assertRaisesRegex(CronError, field):
                    Cron(expr)

    def test_cronerror_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))
        with self.assertRaises(ValueError):
            Cron("bogus")

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertNotEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * MON"))
        self.assertNotEqual(Cron("0 0 * * *"), Cron("0 1 * * *"))
        self.assertNotEqual(Cron("0 0 * * *"), "0 0 * * *")

    def test_not_equal_when_fire_days_differ_only_by_month(self):
        self.assertNotEqual(Cron("0 0 * 1 *"), Cron("0 0 * 2 *"))


class DayRuleTests(unittest.TestCase):
    def test_dom_or_dow_when_both_restricted(self):
        # 2026-12-13 is a Sunday; 2026-12-04 is a Friday.
        fires = fires_between("0 0 13 * FRI", dt(2026, 12, 1), dt(2026, 12, 15))
        self.assertEqual(fires, [dt(2026, 12, 4), dt(2026, 12, 11), dt(2026, 12, 13)])

    def test_star_dom_means_dow_only(self):
        fires = fires_between("0 0 * * FRI", dt(2026, 12, 1), dt(2026, 12, 15))
        self.assertEqual(fires, [dt(2026, 12, 4), dt(2026, 12, 11)])

    def test_star_dow_means_dom_only(self):
        fires = fires_between("0 0 13 * *", dt(2026, 12, 1), dt(2027, 1, 15))
        self.assertEqual(fires, [dt(2026, 12, 13), dt(2027, 1, 13)])

    def test_star_slash_one_counts_as_restriction(self):
        fires = fires_between("0 0 */1 * MON", dt(2026, 12, 1), dt(2026, 12, 5))
        self.assertEqual(
            fires,
            [dt(2026, 12, 1), dt(2026, 12, 2), dt(2026, 12, 3), dt(2026, 12, 4)],
        )

    def test_range_1_31_is_restriction_but_covers_all(self):
        self.assertEqual(
            fires_between("0 0 1-31 * MON", dt(2026, 12, 1), dt(2026, 12, 3)),
            fires_between("0 0 * * *", dt(2026, 12, 1), dt(2026, 12, 3)),
        )


class NextPrevTests(unittest.TestCase):
    def test_next_is_strictly_after(self):
        self.assertEqual(next_fire("0 * * * *", dt(2026, 1, 1, 10, 0)), dt(2026, 1, 1, 11, 0))
        self.assertEqual(next_fire("0 * * * *", dt(2026, 1, 1, 10, 0, 30)), dt(2026, 1, 1, 11, 0))
        self.assertEqual(next_fire("0 * * * *", dt(2026, 1, 1, 10, 59, 59, 999999)), dt(2026, 1, 1, 11, 0))

    def test_prev_is_strictly_before(self):
        self.assertEqual(prev_fire("0 * * * *", dt(2026, 1, 1, 10, 0)), dt(2026, 1, 1, 9, 0))
        self.assertEqual(prev_fire("0 * * * *", dt(2026, 1, 1, 10, 0, 1)), dt(2026, 1, 1, 10, 0))
        self.assertEqual(prev_fire("0 * * * *", dt(2026, 1, 1, 10, 0, 0, 1)), dt(2026, 1, 1, 10, 0))

    def test_accepts_cron_objects(self):
        c = Cron("@daily")
        self.assertEqual(next_fire(c, dt(2026, 3, 1, 5)), dt(2026, 3, 2))
        self.assertEqual(prev_fire(c, dt(2026, 3, 1, 5)), dt(2026, 3, 1))

    def test_results_have_zero_seconds(self):
        r = next_fire("* * * * *", dt(2026, 1, 1, 0, 0, 33, 4))
        self.assertEqual((r.second, r.microsecond), (0, 0))
        r = prev_fire("* * * * *", dt(2026, 1, 1, 0, 0, 33, 4))
        self.assertEqual((r.second, r.microsecond), (0, 0))

    def test_month_rollover_and_year_rollover(self):
        self.assertEqual(next_fire("0 0 1 * *", dt(2026, 12, 31, 23, 59)), dt(2027, 1, 1))
        self.assertEqual(prev_fire("0 0 1 * *", dt(2027, 1, 1)), dt(2026, 12, 1))

    def test_leap_day(self):
        self.assertEqual(next_fire("0 0 29 2 *", dt(2026, 1, 1)), dt(2028, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 2, 29)), dt(2104, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2104, 1, 1)), dt(2096, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2000, 3, 1)), dt(2000, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2100, 3, 1)), dt(2096, 2, 29))

    def test_impossible_expressions_raise(self):
        for expr in ["0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2 *"]:
            with self.subTest(expr=expr):
                start = time.perf_counter()
                with self.assertRaises(CronError):
                    next_fire(expr, dt(2026, 1, 1))
                with self.assertRaises(CronError):
                    prev_fire(expr, dt(2026, 1, 1))
                self.assertLess(time.perf_counter() - start, 1.0)
                self.assertEqual(fires_between(expr, dt(2026, 1, 1), dt(9999, 12, 31)), [])

    def test_impossible_only_by_dom_and_month_still_possible_with_dow(self):
        # "31st of April, or any Monday in April" fires on Mondays.
        self.assertEqual(next_fire("0 0 31 4 MON", dt(2026, 1, 1)), dt(2026, 4, 6))

    def test_datetime_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("* * * * *", dt(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", dt(9999, 6, 1))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", dt(1, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("0 0 1 1 *", dt(1, 1, 1))
        self.assertEqual(prev_fire("0 0 1 1 *", dt(1, 6, 1)), dt(1, 1, 1))
        self.assertEqual(prev_fire("* * * * *", dt(1, 1, 1, 0, 0, 1)), dt(1, 1, 1, 0, 0))
        self.assertEqual(next_fire("0 0 1 1 *", dt(9998, 6, 1)), dt(9999, 1, 1))

    def test_result_at_end_of_range_is_reachable(self):
        self.assertEqual(
            fires_between("* * * * *", dt(9999, 12, 31, 23, 58), datetime.max),
            [dt(9999, 12, 31, 23, 58), dt(9999, 12, 31, 23, 59)],
        )

    def test_aware_datetimes_rejected(self):
        from datetime import timezone

        aware = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            next_fire("* * * * *", aware)
        with self.assertRaises(ValueError):
            fires_between("* * * * *", dt(2026, 1, 1), aware)

    def test_searches_are_fast(self):
        cases = [
            ("0 0 29 2 *", dt(2097, 3, 1)),
            ("0 0 29 2 *", dt(1, 1, 1)),
            ("0 0 * 2 MON", dt(1, 1, 1)),
            ("0 0 13 * FRI", dt(9998, 12, 1)),
            ("59 23 31 12 *", dt(1, 1, 1)),
            ("0 0 29 2 MON", dt(2100, 1, 1)),
        ]
        for expr, after in cases:
            with self.subTest(expr=expr, after=after):
                start = time.perf_counter()
                next_fire(expr, after)
                prev_fire(expr, dt(9998, 12, 31))
                self.assertLess(time.perf_counter() - start, 0.05)


class FiresBetweenTests(unittest.TestCase):
    def test_half_open_interval(self):
        fires = fires_between("0 * * * *", dt(2026, 1, 1, 10), dt(2026, 1, 1, 12))
        self.assertEqual(fires, [dt(2026, 1, 1, 10), dt(2026, 1, 1, 11)])

    def test_start_not_aligned(self):
        fires = fires_between("0 * * * *", dt(2026, 1, 1, 10, 0, 1), dt(2026, 1, 1, 12, 0, 1))
        self.assertEqual(fires, [dt(2026, 1, 1, 11), dt(2026, 1, 1, 12)])

    def test_empty_and_errors(self):
        self.assertEqual(fires_between("* * * * *", dt(2026, 1, 1), dt(2026, 1, 1)), [])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", dt(2026, 1, 2), dt(2026, 1, 1))

    def test_multi_year_leap_days(self):
        fires = fires_between("0 0 29 2 *", dt(1990, 1, 1), dt(2010, 1, 1))
        self.assertEqual(fires, [dt(1992, 2, 29), dt(1996, 2, 29), dt(2000, 2, 29), dt(2004, 2, 29), dt(2008, 2, 29)])

    def test_matches_next_fire_iteration(self):
        expr = "*/20 8-10 * * MON-FRI"
        start, end = dt(2026, 5, 1), dt(2026, 5, 15)
        expected = []
        t = start - timedelta(minutes=1)
        while True:
            t = next_fire(expr, t)
            if t >= end:
                break
            expected.append(t)
        self.assertEqual(fires_between(expr, start, end), expected)
        self.assertGreater(len(expected), 0)


def _oracle_matches(c, restricted, t):
    if t.minute not in c.minutes or t.hour not in c.hours or t.month not in c.months:
        return False
    dom_ok = t.day in c.days
    dow_ok = (t.isoweekday() % 7) in c.weekdays
    dom_r, dow_r = restricted
    if dom_r and dow_r:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


_TEXTS = {
    "minute": ["*", "*/15", "0,30", "5-20/10", "7", "59", "*/7"],
    "hour": ["*", "9-17", "*/6", "0", "23", "12-14,22"],
    "dom": ["*", "1,15", "13", "*/1", "29", "31", "1-31/5"],
    "month": ["*", "1-6", "2", "JAN,JUL", "*/4", "APR-JUN"],
    "dow": ["*", "MON-FRI", "5", "7", "0,6", "*/2", "SUN-SAT", "1-3,7"],
}


class OracleTests(unittest.TestCase):
    """Compare the fast search with a minute-by-minute scan on random expressions."""

    WINDOW = 60 * 24 * 3  # minutes scanned per query

    def test_random_expressions_against_minute_scan(self):
        rng = random.Random(20261201)
        for _ in range(60):
            parts = [rng.choice(_TEXTS[k]) for k in ("minute", "hour", "dom", "month", "dow")]
            expr = " ".join(parts)
            c = Cron(expr)
            restricted = (parts[2] != "*", parts[4] != "*")
            base = dt(2024, 1, 1) + timedelta(minutes=rng.randrange(0, 60 * 24 * 800))
            base = base.replace(second=rng.choice([0, 17]))

            # next_fire: scan forward over the window. "Never" is reported as CronError.
            expected = None
            t = base.replace(second=0, microsecond=0)
            for _i in range(self.WINDOW):
                t += timedelta(minutes=1)
                if _oracle_matches(c, restricted, t):
                    expected = t
                    break
            try:
                found = next_fire(expr, base)
            except CronError:
                found = None
            if expected is not None:
                self.assertEqual(found, expected, expr)
            else:
                self.assertTrue(found is None or found > base + timedelta(minutes=self.WINDOW), expr)

            # prev_fire: scan backward over the window.
            expected = None
            t = base.replace(second=0, microsecond=0)
            if t == base:
                t -= timedelta(minutes=1)
            for _i in range(self.WINDOW):
                if _oracle_matches(c, restricted, t):
                    expected = t
                    break
                t -= timedelta(minutes=1)
            try:
                found = prev_fire(expr, base)
            except CronError:
                found = None
            if expected is not None:
                self.assertEqual(found, expected, expr)
            else:
                self.assertTrue(found is None or found < base - timedelta(minutes=self.WINDOW), expr)


if __name__ == "__main__":
    unittest.main()
