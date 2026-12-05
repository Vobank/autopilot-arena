import random
import time
import unittest
from datetime import datetime, timedelta, timezone

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


def dt(*args):
    return datetime(*args)


class ParseTests(unittest.TestCase):
    def test_expansion_of_each_field(self):
        cron = Cron("*/15 5-20/10 1,15 jan,jul MON-FRI")
        self.assertEqual(cron.minutes, (0, 15, 30, 45))
        self.assertEqual(cron.hours, (5, 15))
        self.assertEqual(cron.days, (1, 15))
        self.assertEqual(cron.months, (1, 7))
        self.assertEqual(cron.weekdays, (1, 2, 3, 4, 5))

    def test_leading_zeros_and_n_slash_s(self):
        cron = Cron("05,010 00 1/10 MAR/2 *")
        self.assertEqual(cron.minutes, (5, 10))
        self.assertEqual(cron.hours, (0,))
        self.assertEqual(cron.days, (1, 11, 21, 31))
        self.assertEqual(cron.months, (3, 5, 7, 9, 11))

    def test_day_of_week_seven_is_sunday(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 0,7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, (0, 1, 2, 3, 4, 5, 6))

    def test_lone_star_and_star_step_in_day_of_week(self):
        self.assertEqual(Cron("0 0 * * *").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * */2").weekdays, (0, 2, 4, 6))
        self.assertEqual(Cron("0 0 * * 1/2").weekdays, (0, 1, 3, 5))  # 1,3,5,7 -> 1,3,5,0

    def test_names_are_case_insensitive(self):
        self.assertEqual(Cron("0 0 * Jan-mAr *").months, (1, 2, 3))
        self.assertEqual(Cron("0 0 * * mon,SAT").weekdays, (1, 6))

    def test_whitespace_rules(self):
        cron = Cron(" \t0 \t 0  *\t*  * \t ")
        self.assertEqual(str(cron), "0 \t 0  *\t*  *")
        self.assertEqual(cron, Cron("0 0 * * *"))
        self.assertEqual(Cron("\t@Daily \n"), Cron("0 0 * * *"))
        with self.assertRaises(CronError):
            Cron("0\n0 * * * *")
        with self.assertRaises(CronError):
            Cron("0 0 * *\n*")
        with self.assertRaises(CronError):
            Cron("0\r0 * * *")

    def test_str_is_expression_as_given_stripped(self):
        self.assertEqual(str(Cron("  */5 * * * *  ")), "*/5 * * * *")
        self.assertEqual(str(Cron(" @weekly ")), "@weekly")
        self.assertEqual(repr(Cron("@hourly")), "Cron('@hourly')")

    def test_macros(self):
        self.assertEqual(Cron("@YEARLY"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@annually"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@monthly"), Cron("0 0 1 * *"))
        self.assertEqual(Cron("@weekly"), Cron("0 0 * * 0"))
        self.assertEqual(Cron("@daily"), Cron("0 0 * * *"))
        self.assertEqual(Cron("@midnight"), Cron("0 0 * * *"))
        self.assertEqual(Cron("@hourly"), Cron("0 * * * *"))
        for bad in ("@reboot", "@daily 0", "@", "@every 5m"):
            with self.assertRaises(CronError, msg=bad):
                Cron(bad)

    def test_invalid_expressions_name_the_field(self):
        cases = [
            ("60 * * * *", "minute"),
            ("* 24 * * *", "hour"),
            ("* * 0 * *", "day of month"),
            ("* * 32 * *", "day of month"),
            ("* * * 13 *", "month"),
            ("* * * * 8", "day of week"),
            ("MON * * * *", "minute"),
            ("* * * * JAN", "day of week"),
            ("* * JAN * *", "day of month"),
            ("* * * MON *", "month"),
            ("1,,2 * * * *", "minute"),
            ("1,2, * * * *", "minute"),
            ("*/0 * * * *", "minute"),
            ("*/ * * * *", "minute"),
            ("*/-2 * * * *", "minute"),
            ("-1 * * * *", "minute"),
            ("1- * * * *", "minute"),
            ("5-3 * * * *", "minute"),
            ("1-2-3 * * * *", "minute"),
            ("1/2/3 * * * *", "minute"),
            ("* * * * 1-8", "day of week"),
            ("* * * * 5-SAT-1", "day of week"),
            ("x * * * *", "minute"),
            ("1.5 * * * *", "minute"),
            ("0 0 * *", "expected 5 fields"),
            ("0 0 * * * *", "expected 5 fields"),
        ]
        for expr, field in cases:
            with self.subTest(expr=expr):
                with self.assertRaises(CronError) as ctx:
                    Cron(expr)
                self.assertIn(field, str(ctx.exception))

    def test_cron_error_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))

    def test_non_string_rejected(self):
        with self.assertRaises(TypeError):
            Cron(None)


class EqualityTests(unittest.TestCase):
    def test_equal_expansions(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertEqual(hash(Cron("0 0 1-31 * *")), hash(Cron("@daily")))

    def test_day_rule_makes_difference(self):
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))

    def test_star_or_full_range_day_of_month_with_weekday(self):
        # "1-31" is a restriction, so MON is OR-ed in, but every day is covered anyway.
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("@daily"))
        self.assertEqual(Cron("0 0 * * 0-6"), Cron("@daily"))

    def test_different_expressions_differ(self):
        self.assertNotEqual(Cron("0 0 * * *"), Cron("0 1 * * *"))
        self.assertNotEqual(Cron("0 0 * * *"), Cron("0 0 * 1 *"))
        self.assertNotEqual(Cron("0 0 1 * *"), Cron("0 0 2 * *"))
        self.assertNotEqual(Cron("0 0 * * *"), "0 0 * * *")


class DayRuleTests(unittest.TestCase):
    def test_restricted_both_fields_uses_or(self):
        fires = fires_between("0 12 13 * FRI", dt(2026, 12, 1), dt(2027, 1, 1))
        days = [f.day for f in fires]
        # Fridays in Dec 2026: 4, 11, 18, 25; plus the 13th.
        self.assertEqual(days, [4, 11, 13, 18, 25])

    def test_star_day_of_week_means_only_day_of_month_decides(self):
        fires = fires_between("0 0 13 * *", dt(2026, 12, 1), dt(2027, 1, 1))
        self.assertEqual([f.day for f in fires], [13])

    def test_star_day_of_month_means_only_weekday_decides(self):
        fires = fires_between("0 0 * * MON", dt(2026, 12, 1), dt(2026, 12, 15))
        self.assertEqual([f.day for f in fires], [7, 14])

    def test_weekly_macro_uses_weekday_only(self):
        fires = fires_between("@weekly", dt(2026, 12, 1), dt(2026, 12, 15))
        self.assertEqual([f.day for f in fires], [6, 13])


class SearchTests(unittest.TestCase):
    def test_next_fire_is_strictly_later(self):
        expr = "*/15 * * * *"
        self.assertEqual(next_fire(expr, dt(2026, 12, 1, 10, 7, 30)), dt(2026, 12, 1, 10, 15))
        self.assertEqual(next_fire(expr, dt(2026, 12, 1, 10, 15)), dt(2026, 12, 1, 10, 30))
        self.assertEqual(next_fire(expr, dt(2026, 12, 1, 10, 15, 0, 1)), dt(2026, 12, 1, 10, 30))
        self.assertEqual(next_fire(expr, dt(2026, 12, 1, 10, 14, 59, 999999)), dt(2026, 12, 1, 10, 15))

    def test_prev_fire_is_strictly_earlier(self):
        expr = "*/15 * * * *"
        self.assertEqual(prev_fire(expr, dt(2026, 12, 1, 10, 15)), dt(2026, 12, 1, 10, 0))
        self.assertEqual(prev_fire(expr, dt(2026, 12, 1, 10, 15, 0, 1)), dt(2026, 12, 1, 10, 15))
        self.assertEqual(prev_fire(expr, dt(2026, 12, 1, 10, 15, 30)), dt(2026, 12, 1, 10, 15))
        self.assertEqual(prev_fire(expr, dt(2026, 12, 1, 0, 0)), dt(2026, 11, 30, 23, 45))

    def test_next_and_prev_accept_cron_objects(self):
        cron = Cron("@hourly")
        self.assertEqual(next_fire(cron, dt(2026, 12, 1, 10, 0)), dt(2026, 12, 1, 11, 0))
        self.assertEqual(prev_fire(cron, dt(2026, 12, 1, 10, 0)), dt(2026, 12, 1, 9, 0))

    def test_next_fire_crosses_month_and_year(self):
        self.assertEqual(next_fire("0 0 1 1 *", dt(2026, 12, 31, 23, 59)), dt(2027, 1, 1))

    def test_leap_day_gregorian_rule(self):
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 2, 29, 0, 0)), dt(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 3, 1)), dt(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(1999, 3, 1)), dt(2000, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2104, 2, 29)), dt(2096, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2000, 2, 29)), dt(1996, 2, 29))

    def test_never_firing_expressions_raise(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2 *"):
            with self.subTest(expr=expr):
                with self.assertRaises(CronError):
                    next_fire(expr, dt(2026, 1, 1))
                with self.assertRaises(CronError):
                    prev_fire(expr, dt(2026, 1, 1))
                self.assertEqual(fires_between(expr, dt(2000, 1, 1), dt(2100, 1, 1)), [])

    def test_fires_between_half_open(self):
        fires = fires_between("0 * * * *", dt(2026, 12, 1, 10, 0), dt(2026, 12, 1, 13, 0))
        self.assertEqual(fires, [dt(2026, 12, 1, 10), dt(2026, 12, 1, 11), dt(2026, 12, 1, 12)])

    def test_fires_between_partial_start_minute(self):
        fires = fires_between("0 * * * *", dt(2026, 12, 1, 10, 0, 1), dt(2026, 12, 1, 12, 0))
        self.assertEqual(fires, [dt(2026, 12, 1, 11)])
        fires = fires_between("0 * * * *", dt(2026, 12, 1, 10, 0), dt(2026, 12, 1, 10, 0, 1))
        self.assertEqual(fires, [dt(2026, 12, 1, 10)])

    def test_fires_between_empty_and_errors(self):
        self.assertEqual(fires_between("* * * * *", dt(2026, 1, 1), dt(2026, 1, 1)), [])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", dt(2026, 1, 2), dt(2026, 1, 1))
        with self.assertRaises(TypeError):
            next_fire("* * * * *", "2026-01-01")
        with self.assertRaises(ValueError):
            next_fire("* * * * *", dt(2026, 1, 1).replace(tzinfo=timezone.utc))

    def test_range_limits(self):
        self.assertEqual(next_fire("* * * * *", dt(9999, 12, 31, 23, 58)), dt(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            next_fire("* * * * *", dt(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", dt(9999, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", dt(1, 1, 1, 0, 0))
        self.assertEqual(prev_fire("* * * * *", dt(1, 1, 1, 0, 1)), dt(1, 1, 1, 0, 0))
        with self.assertRaises(CronError):
            prev_fire("0 0 1 1 *", dt(1, 1, 1))

    def test_searches_are_fast(self):
        cases = [
            ("0 0 30 2 *", dt(1, 1, 1), "next"),
            ("0 0 30 2 *", dt(9998, 12, 31, 23, 59), "prev"),
            ("0 0 31 4,6,9,11 *", dt(9998, 1, 1), "next"),
            ("0 0 31 4,6,9,11 *", dt(9998, 12, 31), "prev"),
            ("0 0 29 2 *", dt(2096, 2, 29), "next"),
            ("0 0 29 2 *", dt(9998, 12, 31), "prev"),
            ("59 23 31 12 FRI", dt(1, 1, 1), "next"),
            ("0 0 29 2 MON", dt(9998, 1, 1), "prev"),
        ]
        for expr, when, kind in cases:
            with self.subTest(expr=expr, when=when, kind=kind):
                started = time.perf_counter()
                try:
                    (next_fire if kind == "next" else prev_fire)(expr, when)
                except CronError:
                    pass
                elapsed = time.perf_counter() - started
                self.assertLess(elapsed, 0.05)


def _reference_fires(expr, start, end):
    """Brute-force day-level reference over a small window, written independently of cronx's search."""
    cron = Cron(expr)
    raw_dom_restricted = expr.split()[2] != "*"
    raw_dow_restricted = expr.split()[4] != "*"
    fires = []
    day = start.date()
    while day <= end.date():
        dom_hit = day.day in cron.days
        dow_hit = day.isoweekday() % 7 in cron.weekdays
        if raw_dom_restricted and raw_dow_restricted:
            ok = dom_hit or dow_hit
        elif raw_dom_restricted:
            ok = dom_hit
        elif raw_dow_restricted:
            ok = dow_hit
        else:
            ok = True
        if ok and day.month in cron.months:
            for h in cron.hours:
                for m in cron.minutes:
                    t = datetime(day.year, day.month, day.day, h, m)
                    if start <= t < end:
                        fires.append(t)
        day += timedelta(days=1)
    return fires


class CrossCheckTests(unittest.TestCase):
    def test_random_expressions_match_reference(self):
        rng = random.Random(20261201)
        minute_choices = ["*", "*/15", "0", "5-20/5", "30", "0,30", "*/7"]
        hour_choices = ["*", "0", "9-17", "*/6", "23", "1,13"]
        dom_choices = ["*", "1", "13", "*/10", "29-31", "2-4/2", "15"]
        month_choices = ["*", "12", "1-3", "*/5", "FEB,DEC", "7/2"]
        dow_choices = ["*", "FRI", "SUN,MON", "1-5", "*/3", "0", "5-7"]
        start = dt(2026, 11, 20, 3, 0)
        end = dt(2027, 6, 1)
        for _ in range(60):
            expr = " ".join(
                rng.choice(choices)
                for choices in (minute_choices, hour_choices, dom_choices, month_choices, dow_choices)
            )
            with self.subTest(expr=expr):
                expected = _reference_fires(expr, start, end)
                self.assertEqual(fires_between(expr, start, end), expected)
                if expected:
                    self.assertEqual(next_fire(expr, start - timedelta(seconds=1)), expected[0])
                    self.assertEqual(prev_fire(expr, end), expected[-1])
                    # Walking forward from each fire gives the next one (sampled, dense expressions are long).
                    for previous, current in list(zip(expected, expected[1:]))[:40]:
                        self.assertEqual(next_fire(expr, previous), current)
                        self.assertEqual(prev_fire(expr, current), previous)


if __name__ == "__main__":
    unittest.main()
