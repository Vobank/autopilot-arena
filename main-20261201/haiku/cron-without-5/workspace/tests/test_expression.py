import unittest

from cronx import Cron, CronError


class ParseTests(unittest.TestCase):
    def test_expanded_values(self):
        c = Cron("*/15 0-5/2 1,15 jan,jul MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (0, 2, 4))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (1, 7))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_step_counts_from_range_start(self):
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("7/20 * * * *").minutes, (7, 27, 47))

    def test_leading_zeros(self):
        self.assertEqual(Cron("05 00 01 01 *").minutes, (5,))

    def test_names_are_case_insensitive(self):
        self.assertEqual(Cron("0 0 * mar/2 *").months, (3, 5, 7, 9, 11))
        self.assertEqual(Cron("0 0 * * sun-Sat").weekdays, tuple(range(7)))

    def test_dow_seven_is_sunday(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * 1/2").weekdays, (0, 1, 3, 5))
        self.assertEqual(Cron("0 0 * * 0,7").weekdays, (0,))

    def test_lone_star_dow_is_whole_week(self):
        self.assertEqual(Cron("0 0 * * *").weekdays, tuple(range(7)))

    def test_whitespace_rules(self):
        self.assertEqual(Cron("  0\t0 *   *  * \t ").minutes, (0,))
        self.assertEqual(str(Cron("  0 0 * * *  ")), "0 0 * * *")
        self.assertEqual(Cron("0 0 * * *\n").minutes, (0,))  # outer whitespace is ignored
        for bad in ["0\n0 * * *", "0 0 * *\n*", "0 0\r * * *", "0\v0 * * *"]:
            with self.subTest(bad=bad), self.assertRaises(CronError):
                Cron(bad)

    def test_field_count(self):
        for bad in ["", "   ", "* * * *", "* * * * * *"]:
            with self.subTest(bad=bad), self.assertRaises(CronError):
                Cron(bad)

    def test_out_of_range_names_the_field(self):
        cases = {
            "60 * * * *": "minute",
            "* 24 * * *": "hour",
            "* * 0 * *": "day of month",
            "* * 32 * *": "day of month",
            "* * * 13 *": "month",
            "* * * * 8": "day of week",
        }
        for expr, field in cases.items():
            with self.subTest(expr=expr), self.assertRaises(CronError) as ctx:
                Cron(expr)
            self.assertIn(field, str(ctx.exception))

    def test_malformed_items(self):
        bad = [
            "1,,2 * * * *",
            "1, * * * *",
            "*/0 * * * *",
            "*/ * * * *",
            "/5 * * * *",
            "1/2/3 * * * *",
            "*-5 * * * *",
            "-5 * * * *",
            "5-1 * * * *",
            "1-2-3 * * * *",
            "1.5 * * * *",
            "+1 * * * *",
            "a * * * *",
            "0 0 * * 1-",
            "*/-2 * * * *",
            "*/2.0 * * * *",
            "0 0 * * *\x00",
            "0 0 * * *#",
        ]
        for expr in bad:
            with self.subTest(expr=expr), self.assertRaises(CronError):
                Cron(expr)

    def test_names_only_in_their_field(self):
        bad = [
            "MON * * * *",
            "* * * * JAN",
            "* * * * FEB",
            "* * * * january",
            "* * * sun *",
            "* * * * MONDAY",
            "* * * * ME",
            "* * * * SUN-7x",
            "* * * * SAT-SUN",  # reversed range
        ]
        for expr in bad:
            with self.subTest(expr=expr), self.assertRaises(CronError):
                Cron(expr)

    def test_error_messages_name_field(self):
        with self.assertRaises(CronError) as ctx:
            Cron("* * * * FUNDAY")
        self.assertIn("day of week", str(ctx.exception))

    def test_cron_error_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))
        with self.assertRaises(ValueError):
            Cron("bogus")

    def test_non_string_rejected(self):
        with self.assertRaises(CronError):
            Cron(None)

    def test_macros(self):
        expected = {
            "@yearly": "0 0 1 1 *",
            "@annually": "0 0 1 1 *",
            "@monthly": "0 0 1 * *",
            "@weekly": "0 0 * * 0",
            "@daily": "0 0 * * *",
            "@midnight": "0 0 * * *",
            "@hourly": "0 * * * *",
        }
        for macro, fields in expected.items():
            with self.subTest(macro=macro):
                self.assertEqual(Cron(macro), Cron(fields))
                self.assertEqual(str(Cron(macro.upper())), macro.upper())
        self.assertEqual(Cron("@WEEKLY").weekdays, (0,))

    def test_unknown_macro_and_macro_inside_fields(self):
        for bad in ["@reboot", "@every", "@daily 0", "0 0 * * * @daily", "@ daily"]:
            with self.subTest(bad=bad), self.assertRaises(CronError):
                Cron(bad)

    def test_str_is_stripped_expression(self):
        self.assertEqual(str(Cron("\t*/15 * * * *  ")), "*/15 * * * *")
        self.assertEqual(str(Cron("@weekly")), "@weekly")


class EqualityTests(unittest.TestCase):
    def assertSame(self, a, b):
        self.assertEqual(Cron(a), Cron(b))
        self.assertEqual(hash(Cron(a)), hash(Cron(b)))

    def assertDifferent(self, a, b):
        self.assertNotEqual(Cron(a), Cron(b))

    def test_equal_expansions(self):
        self.assertSame("0 0 * * 7", "@weekly")
        self.assertSame("*/30 * * * *", "0,30 * * * *")
        self.assertSame("0 0 1-31 * *", "@daily")
        self.assertSame("0 0 * * SUN-SAT", "0 0 * * *")

    def test_different_day_rule(self):
        self.assertDifferent("0 0 13 * *", "0 0 13 * FRI")
        self.assertDifferent("0 0 * * MON", "0 0 */1 * MON")

    def test_restricted_star_equivalence(self):
        # */1 counts as a restriction, so it is an OR with Monday: every day fires.
        self.assertEqual(Cron("0 0 */1 * MON").days, tuple(range(1, 32)))
        self.assertDifferent("0 0 */1 * MON", "0 0 * * MON")
        self.assertSame("0 0 */1 * *", "0 0 * * *")

    def test_different_minutes_hours_months(self):
        self.assertDifferent("0 0 * * *", "1 0 * * *")
        self.assertDifferent("0 0 * * *", "0 1 * * *")
        self.assertDifferent("0 0 1 1 *", "0 0 1 2 *")

    def test_not_equal_to_other_types(self):
        self.assertNotEqual(Cron("@daily"), "0 0 * * *")

    def test_repr(self):
        self.assertEqual(repr(Cron("@daily")), "Cron('@daily')")


if __name__ == "__main__":
    unittest.main()
