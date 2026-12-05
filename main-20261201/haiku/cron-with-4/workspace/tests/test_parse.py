import unittest

from cronx import Cron, CronError


class ParseTests(unittest.TestCase):
    def test_expanded_values(self):
        c = Cron("*/15 5-20/10 1,15 MAR/2 MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 15))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (3, 5, 7, 9, 11))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_leading_zeros_and_names(self):
        c = Cron("05 00 01 jan,JUL sun")
        self.assertEqual(c.minutes, (5,))
        self.assertEqual(c.months, (1, 7))
        self.assertEqual(c.weekdays, (0,))

    def test_seven_is_sunday(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * *").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * 0,7").weekdays, (0,))

    def test_day_of_week_steps_and_sunday(self):
        self.assertEqual(Cron("0 0 * * */3").weekdays, (0, 3, 6))
        self.assertEqual(Cron("0 0 * * 1/2").weekdays, (0, 1, 3, 5))
        self.assertEqual(Cron("0 0 * * 7/2").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * SUN-SAT/2").weekdays, (0, 2, 4, 6))
        self.assertEqual(Cron("0 0 * * 0-7").weekdays, (0, 1, 2, 3, 4, 5, 6))
        with self.assertRaises(CronError):
            Cron("0 0 * * SAT-SUN")

    def test_huge_step_is_valid(self):
        self.assertEqual(Cron("*/10000000000 * * * *").minutes, (0,))
        self.assertEqual(Cron("0 0 * * *").minutes, (0,))

    def test_non_ascii_look_alikes_are_rejected(self):
        for bad in ("0 0 * * ſun", "0 0 * * frı", "0 0 * * sun".replace("s", "ſ")):
            with self.subTest(bad=bad), self.assertRaises(CronError):
                Cron(bad)
        with self.assertRaises(CronError):
            Cron("@weeKly")

    def test_whitespace(self):
        self.assertEqual(Cron("  0\t0 * \t* *  ").minutes, (0,))
        self.assertEqual(str(Cron("  0 0 * * *\t")), "0 0 * * *")
        for bad in ("0\n0 * * *", "0 0 * * *\n0", "0 0\r* * *", "0 0 * * * ;"):
            with self.subTest(bad=bad), self.assertRaises(CronError):
                Cron(bad)

    def test_macros(self):
        self.assertEqual(Cron("@yearly"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@Annually"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron(" @MONTHLY "), Cron("0 0 1 * *"))
        self.assertEqual(Cron("@weekly"), Cron("0 0 * * 0"))
        self.assertEqual(Cron("@midnight"), Cron("@daily"))
        self.assertEqual(Cron("@hourly").minutes, (0,))
        self.assertEqual(Cron("@hourly").hours, tuple(range(24)))
        for bad in ("@reboot", "@daily x", "@", "@@daily"):
            with self.subTest(bad=bad), self.assertRaises(CronError):
                Cron(bad)

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * *"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertNotEqual(Cron("0 0 * * *"), Cron("0 1 * * *"))
        self.assertNotEqual(Cron("0 0 * * *"), "0 0 * * *")

    def test_str_keeps_expression(self):
        self.assertEqual(str(Cron("  @daily  ")), "@daily")
        self.assertEqual(repr(Cron("0 0 * * *")), "Cron('0 0 * * *')")


class ErrorTests(unittest.TestCase):
    def assertInvalid(self, expr, field=None):
        with self.assertRaises(CronError) as ctx:
            Cron(expr)
        if field is not None:
            self.assertIn(field, str(ctx.exception))

    def test_field_named_in_message(self):
        self.assertInvalid("60 * * * *", "minute")
        self.assertInvalid("0 24 * * *", "hour")
        self.assertInvalid("0 0 0 * *", "day of month")
        self.assertInvalid("0 0 32 * *", "day of month")
        self.assertInvalid("0 0 * 0 *", "month")
        self.assertInvalid("0 0 * 13 *", "month")
        self.assertInvalid("0 0 * * 8", "day of week")
        self.assertInvalid("JAN 0 * * *", "minute")
        self.assertInvalid("0 0 * MON *", "month")
        self.assertInvalid("0 0 * * JAN", "day of week")

    def test_malformed_items(self):
        for bad in ("1,,2", ",1", "1,", "*/0", "*/", "*/-1", "1/", "/5", "-1", "5-", "-5",
                    "1-2-3", "3-1", "1/2/3", "1.5", "*x", "0x1", "+1", "١", "5 *", "MONDAY"):
            with self.subTest(bad=bad):
                self.assertInvalid(f"{bad} * * * *")

    def test_field_count(self):
        for bad in ("", "   ", "* * * *", "* * * * * *", "0 0 * * * *"):
            with self.subTest(bad=bad), self.assertRaises(CronError):
                Cron(bad)

    def test_bad_type(self):
        with self.assertRaises(TypeError):
            Cron(None)

    def test_error_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))

    def test_very_long_number_is_an_error_not_a_crash(self):
        self.assertInvalid("9" * 5000 + " * * * *")
        self.assertEqual(Cron("000000000000000000000000000000000001 * * * *").minutes, (1,))
        self.assertInvalid("1234567890123 * * * *", "minute")


if __name__ == "__main__":
    unittest.main()
