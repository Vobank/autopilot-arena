import time
import unittest
from datetime import datetime, timedelta

import cronx
from cronx import Cron, CronError, fires_between, next_fire, prev_fire


def dt(*args):
    return datetime(*args)


class ParseTests(unittest.TestCase):
    def test_expansion_basics(self):
        c = Cron("*/15 9-17 1,15 jan,jul MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, tuple(range(9, 18)))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (1, 7))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_steps_count_from_range_start(self):
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("N/20 * * * *".replace("N", "7")).minutes, (7, 27, 47))
        self.assertEqual(Cron("0 0 * MAR/2 *").months, (3, 5, 7, 9, 11))

    def test_leading_zeros(self):
        self.assertEqual(Cron("05 007 * * *").minutes, (5,))
        self.assertEqual(Cron("05 007 * * *").hours, (7,))

    def test_sunday_seven_and_ranges(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("0 0 * * FRI-SUN").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * 0,7").weekdays, (0,))

    def test_sunday_range_starting_on_sunday(self):
        # A range that starts on Sunday stays Sunday-only; SUN is 7 only as the end of a later start.
        self.assertEqual(Cron("0 0 * * SUN-SUN").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 0-SUN").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 0-7").weekdays, tuple(range(7)))

    def test_huge_numbers_are_cron_errors(self):
        for expr in ("1" * 5000 + " * * * *", "* * * * */" + "1" * 5000):
            with self.subTest(expr=expr[:20]):
                with self.assertRaises(CronError):
                    Cron(expr)
        self.assertEqual(Cron("0000000000005 * * * *").minutes, (5,))

    def test_sunday_as_range_end_by_name(self):
        # Decision D-1: SUN as the end of a day-of-week range means Sunday = 7.
        self.assertEqual(Cron("0 0 * * MON-SUN").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * FRI-SUN").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN").weekdays, (0,))

    def test_lone_star_dow_and_step_star_dow(self):
        self.assertEqual(Cron("0 0 * * *").weekdays, tuple(range(7)))
        self.assertEqual(Cron("0 0 * * */2").weekdays, (0, 2, 4, 6))

    def test_names_case_insensitive(self):
        self.assertEqual(Cron("0 0 * jAn,Jul *").months, (1, 7))
        self.assertEqual(Cron("0 0 * * mon-fri").weekdays, (1, 2, 3, 4, 5))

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
            "", "* * * *", "* * * * * *", "60 * * * *", "* 24 * * *", "* * 0 * *", "* * 32 * *",
            "* * * 0 *", "* * * 13 *", "* * * * 8", "1,,2 * * * *", "*/0 * * * *", "*/ * * * *",
            "-1 * * * *", "1- * * * *", "5-1 * * * *", "1/2/3 * * * *", "* * * * FOO",
            "JAN * * * *", "* * MON * *", "JANU * * * *", "1x * * * *", "1.5 * * * *",
            "0\n0 * * * *", "0 0 * * *\n*", "@foo", "@daily extra", "*-5 * * * *",
            "* * * * SUNDAY", "5-60 * * * *", "0 0 * * 8-9", "1,2 3,4 5,6 7,8 9,10", "1-5/x * * * *",
            "+1 * * * *", "0x1 * * * *",
        ]
        for expr in bad:
            with self.subTest(expr=expr):
                with self.assertRaises(CronError):
                    Cron(expr)

    def test_error_names_field(self):
        for expr, field in [
            ("60 * * * *", "minute"), ("* 24 * * *", "hour"), ("* * 0 * *", "day of month"),
            ("* * * 13 *", "month"), ("* * * * 8", "day of week"), ("JAN * * * *", "minute"),
        ]:
            with self.subTest(expr=expr):
                with self.assertRaisesRegex(CronError, field):
                    Cron(expr)

    def test_cron_error_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))

    def test_whitespace(self):
        self.assertEqual(str(Cron("  \t0 \t 0  *  * *\t \n")), "0 \t 0  *  * *")
        self.assertEqual(Cron("  @daily\n"), Cron("0 0 * * *"))
        self.assertEqual(Cron("0\t0 * * *").minutes, (0,))

    def test_non_string_input_is_cron_error(self):
        for value in (None, 5, ["0 0 * * *"]):
            with self.subTest(value=value):
                with self.assertRaises(CronError):
                    Cron(value)

    def test_tab_separated_fields(self):
        self.assertEqual(Cron("0	12	*	*	1-5"), Cron("0 12 * * MON-FRI"))

    def test_str_keeps_text(self):
        self.assertEqual(str(Cron("  */30 * * * *  ")), "*/30 * * * *")


class EqualityTests(unittest.TestCase):
    def test_equal_pairs(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("@daily"))

    def test_unequal_pairs(self):
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertNotEqual(Cron("0 0 * * *"), Cron("0 1 * * *"))
        self.assertNotEqual(Cron("0 0 * * 1"), Cron("0 0 * * 2"))

    def test_not_equal_to_other_types(self):
        self.assertNotEqual(Cron("@daily"), "@daily")


class DayRuleTests(unittest.TestCase):
    def test_or_when_both_restricted(self):
        fires = fires_between("0 0 13 * FRI", dt(2026, 12, 1), dt(2027, 1, 1))
        self.assertEqual(
            fires,
            [dt(2026, 12, 4), dt(2026, 12, 11), dt(2026, 12, 13), dt(2026, 12, 18), dt(2026, 12, 25)],
        )

    def test_dow_only_when_dom_is_star(self):
        fires = fires_between("0 0 * * MON", dt(2026, 12, 1), dt(2026, 12, 15))
        self.assertEqual(fires, [dt(2026, 12, 7), dt(2026, 12, 14)])

    def test_dom_only_when_dow_is_star(self):
        self.assertEqual(fires_between("0 0 1 * *", dt(2026, 1, 1), dt(2026, 4, 1)),
                         [dt(2026, 1, 1), dt(2026, 2, 1), dt(2026, 3, 1)])

    def test_step_star_dom_is_restriction(self):
        # */1 restricts the day of month, so the rule is OR: every day fires.
        fires = fires_between("0 0 */1 * MON", dt(2026, 12, 1), dt(2026, 12, 5))
        self.assertEqual(len(fires), 4)

    def test_weekend_sunday(self):
        self.assertEqual(next_fire("0 0 * * 7", dt(2026, 12, 1)), dt(2026, 12, 6))


class SearchTests(unittest.TestCase):
    def test_next_is_strictly_later(self):
        self.assertEqual(next_fire("0 * * * *", dt(2026, 12, 1, 10, 0)), dt(2026, 12, 1, 11, 0))
        self.assertEqual(next_fire("0 * * * *", dt(2026, 12, 1, 10, 0, 30)), dt(2026, 12, 1, 11, 0))
        self.assertEqual(next_fire("0 * * * *", dt(2026, 12, 1, 10, 0, 0, 1)), dt(2026, 12, 1, 11, 0))
        result = next_fire("*/7 * * * *", dt(2026, 12, 1, 10, 3, 45, 999))
        self.assertEqual((result.second, result.microsecond), (0, 0))
        self.assertEqual(result, dt(2026, 12, 1, 10, 7))

    def test_prev_is_strictly_earlier(self):
        self.assertEqual(prev_fire("0 * * * *", dt(2026, 12, 1, 10, 0)), dt(2026, 12, 1, 9, 0))
        self.assertEqual(prev_fire("0 * * * *", dt(2026, 12, 1, 10, 0, 30)), dt(2026, 12, 1, 10, 0))
        self.assertEqual(prev_fire("0 * * * *", dt(2026, 12, 1, 10, 0, 0, 1)), dt(2026, 12, 1, 10, 0))
        self.assertEqual(prev_fire("@daily", dt(2026, 12, 1, 0, 0)), dt(2026, 11, 30))

    def test_leap_day(self):
        self.assertEqual(next_fire("0 0 29 2 *", dt(2026, 12, 1)), dt(2028, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 2, 29)), dt(2104, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2104, 2, 29)), dt(2096, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(1896, 3, 1)), dt(1904, 2, 29))

    def test_month_end_and_year_rollover(self):
        self.assertEqual(next_fire("0 0 31 * *", dt(2026, 12, 31, 0, 0)), dt(2027, 1, 31))
        self.assertEqual(prev_fire("0 0 31 * *", dt(2027, 1, 1)), dt(2026, 12, 31))

    def test_impossible_expressions(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2 *"):
            with self.subTest(expr=expr):
                with self.assertRaises(CronError):
                    next_fire(expr, dt(2026, 1, 1))
                with self.assertRaises(CronError):
                    prev_fire(expr, dt(2026, 1, 1))
                self.assertEqual(fires_between(expr, dt(2000, 1, 1), dt(2100, 1, 1)), [])

    def test_impossible_is_raised_for_cron_objects_too(self):
        with self.assertRaises(CronError):
            next_fire(Cron("0 0 30 2 *"), dt(2026, 1, 1))

    def test_range_overflow_raises(self):
        with self.assertRaises(CronError):
            next_fire("0 0 * * *", dt(9999, 12, 31, 23, 59, 59))
        with self.assertRaises(CronError):
            prev_fire("0 0 * * *", dt(1, 1, 1))
        self.assertEqual(next_fire("0 0 * * *", dt(9998, 12, 31)), dt(9999, 1, 1))
        self.assertEqual(next_fire("59 23 31 12 *", dt(9998, 12, 1)), dt(9998, 12, 31, 23, 59))
        self.assertEqual(prev_fire("0 0 1 1 *", dt(9999, 1, 1)), dt(9998, 1, 1))

    def test_fires_between_bounds(self):
        fires = fires_between("0 * * * *", dt(2026, 12, 1, 10), dt(2026, 12, 1, 13))
        self.assertEqual(fires, [dt(2026, 12, 1, 10), dt(2026, 12, 1, 11), dt(2026, 12, 1, 12)])
        self.assertEqual(fires_between("0 * * * *", dt(2026, 12, 1, 10), dt(2026, 12, 1, 10)), [])
        self.assertEqual(
            fires_between("0 * * * *", dt(2026, 12, 1, 10, 0, 1), dt(2026, 12, 1, 12)),
            [dt(2026, 12, 1, 11)],
        )

    def test_fires_between_rejects_reversed(self):
        with self.assertRaises(ValueError):
            fires_between("@daily", dt(2026, 1, 2), dt(2026, 1, 1))

    def test_fires_between_at_datetime_max(self):
        self.assertEqual(
            fires_between("59 23 31 12 *", dt(9999, 12, 1), dt(9999, 12, 31, 23, 59, 59)), [dt(9999, 12, 31, 23, 59)]
        )
        self.assertEqual(fires_between("59 23 31 12 *", dt(9999, 12, 1), dt(9999, 12, 31, 23, 59)), [])
        self.assertEqual(
            fires_between("59 23 31 12 *", dt(9999, 12, 31, 23, 58), datetime.max), [dt(9999, 12, 31, 23, 59)]
        )

    def test_matches_brute_force(self):
        exprs = ["*/17 3-5,22 */3 2-9 MON-THU", "0 12 13 * FRI", "30 0 1,15 * 5-7", "0 0 * * 0/2"]
        start = dt(2026, 1, 1)
        end = dt(2026, 4, 1)
        for expr in exprs:
            with self.subTest(expr=expr):
                c = Cron(expr)
                expected = []
                t = start
                while t < end:
                    if (
                        t.minute in c.minutes and t.hour in c.hours and t.month in c.months
                        and c._day_matches(t.day, (t.isoweekday() % 7))
                    ):
                        expected.append(t)
                    t += timedelta(minutes=1)
                self.assertEqual(fires_between(expr, start, end), expected)
                self.assertEqual(prev_fire(expr, end), expected[-1])


class PerformanceTests(unittest.TestCase):
    def test_searches_are_fast(self):
        cases = [
            ("0 0 29 2 *", dt(2096, 3, 1)),
            ("0 0 29 2 *", dt(1, 1, 1)),
            ("0 0 29 2 MON", dt(9998, 1, 1)),
            ("59 23 31 12 *", dt(1, 1, 1)),
            ("0 0 31 1,3,5,7,8,10,12 *", dt(9998, 1, 1)),
            ("0 0 13 * FRI", dt(9998, 12, 14)),
        ]
        for expr, after in cases:
            with self.subTest(expr=expr, after=after):
                started = time.perf_counter()
                try:
                    next_fire(expr, after)
                except CronError:
                    pass
                try:
                    prev_fire(expr, after)
                except CronError:
                    pass
                self.assertLess(time.perf_counter() - started, 0.05)


class ApiTests(unittest.TestCase):
    def test_exports(self):
        for name in ("Cron", "next_fire", "prev_fire", "fires_between", "CronError"):
            self.assertTrue(hasattr(cronx, name))

    def test_accepts_cron_objects(self):
        c = Cron("@hourly")
        self.assertEqual(next_fire(c, dt(2026, 1, 1, 0, 30)), dt(2026, 1, 1, 1, 0))


if __name__ == "__main__":
    unittest.main()
