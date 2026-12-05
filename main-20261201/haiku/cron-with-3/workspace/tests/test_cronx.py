import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


def dt(*args):
    return datetime(*args)


class ParseTests(unittest.TestCase):
    def test_expanded_values(self):
        cron = Cron("*/15 5-20/10 1,15 jan,JUL MON-FRI")
        self.assertEqual(cron.minutes, (0, 15, 30, 45))
        self.assertEqual(cron.hours, (5, 15))
        self.assertEqual(cron.days, (1, 15))
        self.assertEqual(cron.months, (1, 7))
        self.assertEqual(cron.weekdays, (1, 2, 3, 4, 5))

    def test_sunday_is_zero_and_seven(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * */2").weekdays, (0, 2, 4, 6))

    def test_names_and_leading_zeros(self):
        cron = Cron("05 * * MAR/2 *")
        self.assertEqual(cron.minutes, (5,))
        self.assertEqual(cron.months, (3, 5, 7, 9, 11))
        self.assertEqual(Cron("0 0 * * Mon").weekdays, (1,))
        self.assertEqual(Cron("0 0 * * 0").weekdays, (0,))

    def test_steps_count_from_range_start(self):
        self.assertEqual(Cron("*/15 * * * *").minutes, (0, 15, 30, 45))
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("50/5 * * * *").minutes, (50, 55))

    def test_whitespace_and_macros(self):
        self.assertEqual(str(Cron("  0\t0 * * *  ")), "0\t0 * * *")
        self.assertEqual(str(Cron(" \t@Weekly \n")), "@Weekly")
        self.assertEqual(Cron("1 2 3 4 5\n"), Cron("1 2 3 4 5"))
        self.assertEqual(Cron("  @hourly  ").minutes, (0,))

    def test_macros(self):
        self.assertEqual(Cron("@yearly"), Cron("@annually"))
        self.assertEqual(Cron("@yearly").months, (1,))
        self.assertEqual(Cron("@monthly").days, (1,))
        self.assertEqual(Cron("@WEEKLY"), Cron("0 0 * * 0"))
        self.assertEqual(Cron("@midnight"), Cron("@daily"))

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertNotEqual(Cron("0 0 * * *"), Cron("0 0 * * 1"))

    def test_day_rule_in_equality(self):
        # "*/1" in the day-of-month field is a restriction: with a weekday it is OR, so every day fires.
        self.assertEqual(Cron("0 0 */1 * MON").days, tuple(range(1, 32)))
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("0 0 */1 * *"))
        self.assertNotEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * MON"))

    def test_str_and_repr(self):
        self.assertEqual(str(Cron(" 1 2 3 4 5 ")), "1 2 3 4 5")
        self.assertEqual(repr(Cron("1 2 3 4 5")), "Cron('1 2 3 4 5')")

    def invalid(self, expr, field=None):
        with self.assertRaises(CronError) as context:
            Cron(expr)
        if field is not None:
            self.assertIn(field, str(context.exception))
        return context.exception

    def test_errors_name_the_field(self):
        self.invalid("60 * * * *", "minute")
        self.invalid("* 24 * * *", "hour")
        self.invalid("* * 0 * *", "day of month")
        self.invalid("* * * 13 *", "month")
        self.invalid("* * * * 8", "day of week")
        self.invalid("* * * FRI *", "month")
        self.invalid("* * * * JAN", "day of week")

    def test_syntax_errors(self):
        for expr in [
            "", "1 2 3 4", "1 2 3 4 5 6", "1,,2 * * * *", "*/0 * * * *", "*/ * * * *",
            "-1 * * * *", "5-3 * * * *", "1/2/3 * * * *", "* * * * MONDAY", "? * * * *",
            "1\n2 * * * *", "1 2\n3 4 5", "* * * * */x", "*-5 * * * *", "L * * * *",
            "@sometimes", "@reboot", "1 2 3 4 5 #", "0 0 * * 1,", "1\t\v2 * * * *",
        ]:
            with self.subTest(expr=expr):
                self.assertRaises(CronError, Cron, expr)

    def test_acceptance_matrix(self):
        valid = [
            "*/60 * * * *", "0 0 * * 0-7", "0 0 * * */2", "0 0 29 2 *", "1/2 * * * *",
            "0 0 * * SUN-SAT", "0 0 * * 5-7", "0 0 * * 7", "@Midnight", "0\t0\t*\t*\t*",
            "0 0 */1 * MON", "0 0 1-31 * *", "00 00 * * 07", "0 0 * JAN *", "0 0 * * * ",
        ]
        for expr in valid:
            with self.subTest(expr=expr):
                Cron(expr)

    def test_rejection_matrix(self):
        invalid = [
            "1-2/0 * * * *", "*/ * * * *", "*/0 * * * *", "0 0 * * 8", "0 0 * * SAT-SUN",
            "0 0 * * MONDAY", "0 0 * FRI *", "1,,2 * * * *", "60 * * * *", "0 0 0 * *",
            "@reboot", "0 0 * * 1-", "0 0 * *", " ", "0 0 * * 5 extra", "+1 * * * *", "1.5 * * * *",
        ]
        for expr in invalid:
            with self.subTest(expr=expr):
                self.assertRaises(CronError, Cron, expr)

    def test_cron_error_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))
        self.assertRaises(ValueError, Cron, "bad")


class DayRuleTests(unittest.TestCase):
    def test_dom_or_weekday_when_both_restricted(self):
        fires = fires_between("0 0 13 * FRI", dt(2026, 12, 1), dt(2027, 1, 1))
        self.assertEqual(
            fires,
            [dt(2026, 12, 4), dt(2026, 12, 11), dt(2026, 12, 13), dt(2026, 12, 18), dt(2026, 12, 25)],
        )

    def test_only_weekday_when_dom_is_star(self):
        fires = fires_between("0 0 * * 0", dt(2026, 12, 1), dt(2026, 12, 15))
        self.assertEqual(fires, [dt(2026, 12, 6), dt(2026, 12, 13)])

    def test_only_dom_when_weekday_is_star(self):
        fires = fires_between("0 0 1,15 * *", dt(2026, 12, 1), dt(2027, 1, 1))
        self.assertEqual(fires, [dt(2026, 12, 1), dt(2026, 12, 15)])


class SearchTests(unittest.TestCase):
    def test_next_is_strict(self):
        self.assertEqual(next_fire("0 * * * *", dt(2026, 5, 3, 10, 0)), dt(2026, 5, 3, 11, 0))
        self.assertEqual(next_fire("0 * * * *", dt(2026, 5, 3, 10, 0, 1)), dt(2026, 5, 3, 11, 0))
        self.assertEqual(next_fire("*/15 * * * *", dt(2026, 5, 3, 10, 7, 30, 5)), dt(2026, 5, 3, 10, 15))

    def test_prev_is_strict(self):
        self.assertEqual(prev_fire("0 * * * *", dt(2026, 5, 3, 10, 0)), dt(2026, 5, 3, 9, 0))
        self.assertEqual(prev_fire("0 * * * *", dt(2026, 5, 3, 10, 0, 1)), dt(2026, 5, 3, 10, 0))
        self.assertEqual(prev_fire("0 0 1 1 *", dt(2026, 1, 1)), dt(2025, 1, 1))

    def test_accepts_cron_objects(self):
        self.assertEqual(next_fire(Cron("@daily"), dt(2026, 5, 3, 1)), dt(2026, 5, 4))

    def test_result_has_zero_seconds(self):
        result = next_fire("* * * * *", dt(2026, 5, 3, 10, 0, 59, 999999))
        self.assertEqual((result.second, result.microsecond), (0, 0))
        self.assertEqual(result, dt(2026, 5, 3, 10, 1))

    def test_leap_day_gregorian_rule(self):
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 2, 29)), dt(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(1999, 3, 1)), dt(2000, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2104, 2, 29)), dt(2096, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2100, 3, 1)), dt(2096, 2, 29))

    def test_never_firing_expressions(self):
        for expr in ["0 0 30 2 *", "0 0 31 4,6,9,11 *"]:
            with self.subTest(expr=expr):
                started = time.perf_counter()
                with self.assertRaises(CronError):
                    next_fire(expr, dt(2026, 1, 1))
                with self.assertRaises(CronError):
                    prev_fire(expr, dt(2026, 1, 1))
                self.assertEqual(fires_between(expr, dt(2026, 1, 1), dt(2030, 1, 1)), [])
                self.assertLess(time.perf_counter() - started, 1.0)

    def test_datetime_range_limits(self):
        self.assertRaises(CronError, next_fire, "0 0 * * *", dt(9999, 12, 31, 23, 59))
        self.assertRaises(CronError, prev_fire, "0 0 * * *", dt(1, 1, 1))
        self.assertRaises(CronError, next_fire, "0 0 29 2 *", dt(9998, 1, 1))
        self.assertEqual(next_fire("0 0 * * *", dt(9999, 12, 30)), dt(9999, 12, 31))

    def test_fast_for_far_dates(self):
        cases = [
            ("0 0 29 2 *", dt(1, 1, 1)),
            ("0 0 29 2 *", dt(9996, 3, 1)),
            ("59 23 31 12 *", dt(5000, 6, 1)),
            ("0 0 13 * FRI", dt(9998, 12, 1)),
            ("0 0 31 1,3,5,7,8,10,12 *", dt(9000, 1, 1)),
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

    def test_fires_between(self):
        fires = fires_between("*/15 * * * *", dt(2026, 5, 3, 10, 0), dt(2026, 5, 3, 11, 0))
        self.assertEqual([f.minute for f in fires], [0, 15, 30, 45])
        self.assertEqual(fires_between("0 * * * *", dt(2026, 5, 3, 10, 0), dt(2026, 5, 3, 10, 0)), [])
        # end is exclusive: 11:00 is not included, and 10:00 is before the start.
        self.assertEqual(fires_between("0 * * * *", dt(2026, 5, 3, 10, 0, 1), dt(2026, 5, 3, 11, 0)), [])
        self.assertEqual(fires_between("0 * * * *", dt(2026, 5, 3, 10, 0, 1), dt(2026, 5, 3, 11, 0, 1)), [dt(2026, 5, 3, 11)])
        self.assertEqual(fires_between("0 * * * *", dt(2026, 5, 3, 10, 0), dt(2026, 5, 3, 11, 0)), [dt(2026, 5, 3, 10)])
        with self.assertRaises(ValueError):
            fires_between("0 * * * *", dt(2026, 5, 3, 11), dt(2026, 5, 3, 10))

    def test_fires_between_matches_next_fire(self):
        expr = "5-20/5 */3 * * MON-FRI"
        start, end = dt(2026, 2, 27, 12, 0, 30), dt(2026, 3, 9, 12)
        # Walk with next_fire alone; fires_between must return exactly the same list.
        walked = []
        fire = next_fire(expr, start - timedelta(seconds=1))
        while fire < end:
            walked.append(fire)
            fire = next_fire(expr, fire)
        self.assertTrue(walked)
        self.assertEqual(fires_between(expr, start, end), walked)


class RoundTripTests(unittest.TestCase):
    def test_next_and_prev_are_consistent(self):
        for expr in ["0 9 * * 1-5", "*/7 3 2,9 * *", "30 4 1 */2 *", "@monthly", "15 12 * * SUN"]:
            with self.subTest(expr=expr):
                moment = dt(2026, 6, 15, 8, 33, 12)
                forward = next_fire(expr, moment)
                self.assertGreater(forward, moment)
                backward = prev_fire(expr, forward)
                self.assertLessEqual(backward, moment)
                self.assertEqual(next_fire(expr, backward), forward)


if __name__ == "__main__":
    unittest.main()
