import datetime as dt
import random
import time
import unittest

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


def at(*args):
    return dt.datetime(*args)


class ParseTests(unittest.TestCase):
    def test_fields_expand(self):
        c = Cron("*/15 0-5/2 1,15 JAN-MAR/2 MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (0, 2, 4))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (1, 3))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_steps_count_from_range_start(self):
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("1/15 * * * *").minutes, (1, 16, 31, 46))
        self.assertEqual(Cron("*/7 * * * *").minutes, tuple(range(0, 60, 7)))
        self.assertEqual(Cron("* * */10 * *").days, (1, 11, 21, 31))

    def test_leading_zeros(self):
        self.assertEqual(Cron("05 09 * * *").minutes, (5,))
        self.assertEqual(Cron("05 09 * * *").hours, (9,))

    def test_day_of_week_seven_is_sunday(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * 0-7").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, tuple(range(7)))

    def test_lone_star_in_day_of_week_is_zero_to_six(self):
        self.assertEqual(Cron("0 0 * * *").weekdays, tuple(range(7)))
        self.assertEqual(Cron("0 0 * * */7").weekdays, (0,))

    def test_names_are_case_insensitive(self):
        self.assertEqual(Cron("0 0 * jan,JUL *").months, (1, 7))
        self.assertEqual(Cron("0 0 * * mon-fri").weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(Cron("0 0 * MAR/2 *").months, (3, 5, 7, 9, 11))

    def test_whitespace_rules(self):
        c = Cron("  0\t0  * *\t*  ")
        self.assertEqual(str(c), "0\t0  * *\t*")
        self.assertEqual(c.hours, (0,))
        with self.assertRaises(CronError):
            Cron("0\n0 * * *")
        with self.assertRaises(CronError):
            Cron("0 0 * * *\n* ")

    def test_macros(self):
        self.assertEqual(Cron("@yearly"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@ANNUALLY"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@monthly"), Cron("0 0 1 * *"))
        self.assertEqual(Cron("@weekly"), Cron("0 0 * * 0"))
        self.assertEqual(Cron("@daily"), Cron("0 0 * * *"))
        self.assertEqual(Cron("@midnight"), Cron("0 0 * * *"))
        self.assertEqual(Cron("@hourly"), Cron("0 * * * *"))
        self.assertEqual(str(Cron("  @Hourly \n")), "@Hourly")

    def test_invalid_expressions(self):
        bad = [
            "",
            "* * * *",
            "* * * * * *",
            "1,,2 * * * *",
            ",1 * * * *",
            "*/0 * * * *",
            "*/ * * * *",
            "*/x * * * *",
            "-1 * * * *",
            "1- * * * *",
            "-5 * * * *",
            "1-2-3 * * * *",
            "5-1 * * * *",
            "60 * * * *",
            "0 24 * * *",
            "0 0 0 * *",
            "0 0 32 * *",
            "0 0 * 0 *",
            "0 0 * 13 *",
            "0 0 * * 8",
            "0 0 * * FRI-MON",
            "*5 * * * *",
            "1/2/3 * * * *",
            "a * * * *",
            "0 0 * * *x",
            "# 0 * * *",
            "@reboot",
            "@daily extra",
            "@ daily",
        ]
        for expr in bad:
            with self.subTest(expr=expr), self.assertRaises(CronError):
                Cron(expr)

    def test_names_in_wrong_field_are_errors(self):
        with self.assertRaisesRegex(CronError, "day of month"):
            Cron("0 0 MON * *")
        with self.assertRaisesRegex(CronError, "minute"):
            Cron("JAN * * * *")
        with self.assertRaisesRegex(CronError, "month"):
            Cron("0 0 * MON *")
        with self.assertRaisesRegex(CronError, "day of week"):
            Cron("0 0 * * JAN")
        with self.assertRaises(CronError):
            Cron("0 0 * * MONDAY")

    def test_error_messages_name_the_field(self):
        cases = {
            "minute": "60 * * * *",
            "hour": "0 24 * * *",
            "day of month": "0 0 0 * *",
            "month": "0 0 * 13 *",
            "day of week": "0 0 * * 8",
        }
        for field, expr in cases.items():
            with self.subTest(field=field), self.assertRaisesRegex(CronError, field):
                Cron(expr)

    def test_cron_error_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))

    def test_non_string_is_type_error(self):
        with self.assertRaises(TypeError):
            Cron(None)


class EqualityTests(unittest.TestCase):
    def test_equivalent_expressions(self):
        pairs = [
            ("0 0 * * 7", "@weekly"),
            ("*/30 * * * *", "0,30 * * * *"),
            ("0 0 1-31 * *", "@daily"),
            ("0 0 */1 * MON", "@daily"),
            ("0 0 * * 0-7", "0 0 * * *"),
        ]
        for a, b in pairs:
            with self.subTest(a=a, b=b):
                self.assertEqual(Cron(a), Cron(b))
                self.assertEqual(hash(Cron(a)), hash(Cron(b)))

    def test_different_expressions(self):
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertNotEqual(Cron("0 0 * * *"), Cron("0 1 * * *"))
        self.assertNotEqual(Cron("0 0 * * 1"), Cron("0 0 * * 2"))

    def test_not_equal_to_other_types(self):
        self.assertNotEqual(Cron("@daily"), "0 0 * * *")

    def test_repr(self):
        self.assertEqual(repr(Cron("@daily")), "Cron('@daily')")


class DayRuleTests(unittest.TestCase):
    def test_both_restricted_is_or(self):
        # January 2024: the 13th is a Saturday, Fridays are the 5th, 12th, 19th, 26th.
        fires = fires_between("0 0 13 * FRI", at(2024, 1, 1), at(2024, 2, 1))
        self.assertEqual([f.day for f in fires], [5, 12, 13, 19, 26])

    def test_star_day_of_week_means_day_of_month_decides(self):
        fires = fires_between("0 0 13 * *", at(2024, 1, 1), at(2024, 4, 1))
        self.assertEqual([f.month for f in fires], [1, 2, 3])

    def test_star_day_of_month_means_day_of_week_decides(self):
        fires = fires_between("0 12 * * 7", at(2024, 1, 1), at(2024, 2, 1))
        self.assertEqual([f.day for f in fires], [7, 14, 21, 28])

    def test_star_slash_one_is_a_restriction_covering_everything(self):
        fires = fires_between("0 0 */1 * MON", at(2024, 1, 1), at(2024, 1, 11))
        self.assertEqual(len(fires), 10)


class NextPrevTests(unittest.TestCase):
    def test_next_fire_is_strictly_later(self):
        expr = "*/15 * * * *"
        self.assertEqual(next_fire(expr, at(2024, 3, 10, 10, 0, 0)), at(2024, 3, 10, 10, 15))
        self.assertEqual(next_fire(expr, at(2024, 3, 10, 10, 14, 30)), at(2024, 3, 10, 10, 15))
        self.assertEqual(next_fire(expr, at(2024, 3, 10, 10, 15, 0)), at(2024, 3, 10, 10, 30))
        self.assertEqual(next_fire(expr, at(2024, 3, 10, 10, 15, 0, 1)), at(2024, 3, 10, 10, 30))

    def test_next_fire_result_has_zero_seconds(self):
        result = next_fire("* * * * *", at(2024, 1, 1, 0, 0, 59, 999999))
        self.assertEqual(result, at(2024, 1, 1, 0, 1))
        self.assertEqual((result.second, result.microsecond), (0, 0))

    def test_next_fire_rolls_over_days_months_years(self):
        self.assertEqual(next_fire("0 0 * * *", at(2024, 12, 31, 12)), at(2025, 1, 1))
        self.assertEqual(next_fire("@yearly", at(2024, 1, 1)), at(2025, 1, 1))
        self.assertEqual(next_fire("@monthly", at(2024, 1, 31, 23, 59)), at(2024, 2, 1))

    def test_prev_fire_is_strictly_earlier(self):
        expr = "*/15 * * * *"
        self.assertEqual(prev_fire(expr, at(2024, 3, 10, 10, 15, 0)), at(2024, 3, 10, 10, 0))
        self.assertEqual(prev_fire(expr, at(2024, 3, 10, 10, 15, 1)), at(2024, 3, 10, 10, 15))
        self.assertEqual(prev_fire(expr, at(2024, 3, 10, 10, 0, 0, 1)), at(2024, 3, 10, 10, 0))
        self.assertEqual(prev_fire(expr, at(2024, 3, 10, 0, 0)), at(2024, 3, 9, 23, 45))

    def test_prev_fire_result_has_zero_seconds(self):
        result = prev_fire("* * * * *", at(2024, 1, 1, 0, 5, 30))
        self.assertEqual(result, at(2024, 1, 1, 0, 5))

    def test_accepts_cron_objects(self):
        c = Cron("@hourly")
        self.assertEqual(next_fire(c, at(2024, 1, 1, 0, 30)), at(2024, 1, 1, 1))
        self.assertEqual(prev_fire(c, at(2024, 1, 1, 0, 30)), at(2024, 1, 1, 0))

    def test_leap_day(self):
        expr = "0 0 29 2 *"
        self.assertEqual(next_fire(expr, at(2096, 2, 29)), at(2104, 2, 29))
        self.assertEqual(next_fire(expr, at(2100, 1, 1)), at(2104, 2, 29))
        self.assertEqual(next_fire(expr, at(1999, 12, 31)), at(2000, 2, 29))
        self.assertEqual(prev_fire(expr, at(2100, 1, 1)), at(2096, 2, 29))
        self.assertEqual(prev_fire(expr, at(2104, 2, 29)), at(2096, 2, 29))

    def test_impossible_expressions_raise(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2 *"):
            with self.subTest(expr=expr):
                with self.assertRaises(CronError):
                    next_fire(expr, at(2024, 1, 1))
                with self.assertRaises(CronError):
                    prev_fire(expr, at(2024, 1, 1))
                self.assertEqual(fires_between(expr, at(2000, 1, 1), at(2100, 1, 1)), [])

    def test_search_across_the_whole_range_is_fast(self):
        expressions = ["0 0 29 2 *", "0 0 31 1,3,5,7,8,10,12 *", "59 23 31 12 0", "@weekly", "0 0 29 2 1"]
        starts = [at(1, 1, 1), at(1999, 2, 28), at(2100, 3, 1), at(9998, 12, 31, 23, 59)]
        for expr in expressions:
            for start in starts:
                with self.subTest(expr=expr, start=start):
                    began = time.perf_counter()
                    for search in (
                        lambda: next_fire(expr, start),
                        lambda: prev_fire(expr, start),
                    ):
                        try:
                            search()
                        except CronError:
                            pass
                    self.assertLess(time.perf_counter() - began, 0.05)

    def test_never_firing_search_is_fast(self):
        began = time.perf_counter()
        with self.assertRaises(CronError):
            next_fire("0 0 31 4,6,9,11 *", at(1, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("0 0 31 4,6,9,11 *", at(9998, 12, 31))
        self.assertLess(time.perf_counter() - began, 1.0)

    def test_range_limits_raise(self):
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", at(9999, 1, 1))
        with self.assertRaises(CronError):
            next_fire("* * * * *", at(9999, 12, 31, 23, 59, 30))
        with self.assertRaises(CronError):
            prev_fire("0 0 1 1 *", at(1, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", at(1, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", dt.datetime.min)

    def test_last_representable_fire(self):
        self.assertEqual(next_fire("59 23 31 12 *", at(9999, 12, 30)), at(9999, 12, 31, 23, 59))
        self.assertEqual(prev_fire("0 0 1 1 *", at(9999, 12, 31)), at(9999, 1, 1))


class FiresBetweenTests(unittest.TestCase):
    def test_end_is_exclusive_and_start_inclusive(self):
        fires = fires_between("0 * * * *", at(2024, 1, 1, 10), at(2024, 1, 1, 12))
        self.assertEqual(fires, [at(2024, 1, 1, 10), at(2024, 1, 1, 11)])

    def test_start_with_seconds_rounds_up(self):
        fires = fires_between("0 * * * *", at(2024, 1, 1, 10, 0, 30), at(2024, 1, 1, 12))
        self.assertEqual(fires, [at(2024, 1, 1, 11)])

    def test_empty_when_start_equals_end(self):
        self.assertEqual(fires_between("* * * * *", at(2024, 1, 1), at(2024, 1, 1)), [])

    def test_end_before_start_is_value_error(self):
        with self.assertRaises(ValueError):
            fires_between("* * * * *", at(2024, 1, 2), at(2024, 1, 1))

    def test_weekly_count(self):
        fires = fires_between("@weekly", at(2024, 1, 1), at(2024, 2, 1))
        self.assertEqual(len(fires), 4)
        self.assertTrue(all(f.weekday() == 6 for f in fires))

    def test_up_to_year_9999(self):
        fires = fires_between("0 0 1 1 *", at(9998, 1, 1), dt.datetime.max)
        self.assertEqual(fires, [at(9998, 1, 1), at(9999, 1, 1)])

    def test_fires_are_ascending_and_exact(self):
        fires = fires_between("*/20 9-10 * * *", at(2024, 5, 5), at(2024, 5, 6))
        self.assertEqual(fires, [
            at(2024, 5, 5, 9, 0), at(2024, 5, 5, 9, 20), at(2024, 5, 5, 9, 40),
            at(2024, 5, 5, 10, 0), at(2024, 5, 5, 10, 20), at(2024, 5, 5, 10, 40),
        ])


class BruteForceTests(unittest.TestCase):
    """Cross-check the search against a day-by-day reference over two years."""

    WINDOW_START = at(2024, 1, 1)
    WINDOW_END = at(2026, 1, 1)

    FIELD_POOL = {
        "minute": ["0", "*/15", "5,35", "10-20/5", "59", "*/7"],
        "hour": ["0", "*", "9-11", "*/6", "23", "12,13"],
        "dom": ["*", "1", "13", "29", "1-7", "*/10", "31", "2,3"],
        "month": ["*", "2", "JAN,JUL", "3-6", "*/4", "12"],
        "dow": ["*", "0", "FRI", "MON-WED", "7", "1,4"],
    }

    def reference_fires(self, expr):
        minute, hour, dom, month, dow = expr.split()
        cron = Cron(expr)
        dom_r = dom != "*"
        dow_r = dow != "*"
        out = []
        day = self.WINDOW_START.date()
        while day < self.WINDOW_END.date():
            weekday = day.isoweekday() % 7
            dom_ok = day.day in cron.days
            dow_ok = weekday in cron.weekdays
            if day.month in cron.months and (
                (dom_ok or dow_ok) if (dom_r and dow_r) else (dom_ok and dow_ok)
            ):
                for hour_value in cron.hours:
                    for minute_value in cron.minutes:
                        out.append(dt.datetime.combine(day, dt.time(hour_value, minute_value)))
            day += dt.timedelta(days=1)
        return out

    def test_random_expressions(self):
        rng = random.Random(20261201)
        for _ in range(60):
            fields = [
                rng.choice(self.FIELD_POOL[key])
                for key in ("minute", "hour", "dom", "month", "dow")
            ]
            expr = " ".join(fields)
            expected = self.reference_fires(expr)
            if not expected:
                continue
            with self.subTest(expr=expr):
                for _ in range(10):
                    probe = self.WINDOW_START + dt.timedelta(
                        minutes=rng.randrange(0, int((self.WINDOW_END - self.WINDOW_START).total_seconds() // 60))
                    ) + dt.timedelta(seconds=rng.randrange(60))
                    later = [t for t in expected if t > probe]
                    earlier = [t for t in expected if t < probe]
                    if later:
                        self.assertEqual(next_fire(expr, probe), later[0])
                    if earlier:
                        self.assertEqual(prev_fire(expr, probe), earlier[-1])
                self.assertEqual(
                    fires_between(expr, self.WINDOW_START, self.WINDOW_END),
                    expected,
                )


if __name__ == "__main__":
    unittest.main()
