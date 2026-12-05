import unittest

from cronx import Cron, CronError


class ParseTests(unittest.TestCase):
    def test_expansion_of_steps_and_ranges(self):
        self.assertEqual(Cron("*/15 * * * *").minutes, (0, 15, 30, 45))
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("0,30 0-2,22 * * *").hours, (0, 1, 2, 22))
        self.assertEqual(Cron("05 * * * *").minutes, (5,))

    def test_day_of_week_seven_is_sunday(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 0,7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * *").weekdays, tuple(range(7)))
        self.assertEqual(Cron("0 0 * * */2").weekdays, (0, 2, 4, 6))

    def test_names(self):
        self.assertEqual(Cron("0 0 * jan,jul *").months, (1, 7))
        self.assertEqual(Cron("0 0 * MAR/2 *").months, (3, 5, 7, 9, 11))
        self.assertEqual(Cron("0 0 * * mon-fri").weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(Cron("0 0 * * Fri").weekdays, (5,))

    def test_bounds_of_fields(self):
        self.assertEqual(Cron("59 23 31 12 6").minutes, (59,))
        self.assertEqual(Cron("0 0 1 1 0").months, (1,))
        self.assertEqual(Cron("0 0 1-31 * *").days, tuple(range(1, 32)))

    def test_whitespace_and_str(self):
        self.assertEqual(str(Cron("  0\t0 * *  * \t ")), "0\t0 * *  *")
        self.assertEqual(Cron("0 0 * * *\t").hours, (0,))
        self.assertEqual(str(Cron("\t@daily \n")), "@daily")

    def test_macros(self):
        self.assertEqual(Cron("@yearly").months, (1,))
        self.assertEqual(Cron("@HOURLY").minutes, (0,))
        self.assertEqual(Cron("@midnight").hours, (0,))
        self.assertEqual(Cron("@weekly").weekdays, (0,))
        self.assertEqual(Cron("@monthly").days, (1,))

    def test_invalid_expressions(self):
        cases = {
            "60 * * * *": "minute",
            "* 24 * * *": "hour",
            "* * 0 * *": "day of month",
            "* * 32 * *": "day of month",
            "* * * 13 *": "month",
            "* * * 0 *": "month",
            "* * * * 8": "day of week",
            "1,,2 * * * *": "minute",
            "*/0 * * * *": "minute",
            "*/ * * * *": "minute",
            "-1 * * * *": "minute",
            "5-1 * * * *": "minute",
            "1-/2 * * * *": "minute",
            "0 0 MON * *": "day of month",
            "0 0 * * JAN": "day of week",
            "0 0 * JAN-FEB/x *": "month",
            "0 0 * * MONDAY": "day of week",
            "0 0 * * FOO": "day of week",
            "* * * *": "",
            "* * * * * *": "",
            "0 0 * * *?": "day of week",
            "# * * * *": "minute",
            "0\n0 * * * *": "minute",
            "@foo": "macro",
            "@yearly now": "macro",
            "@": "macro",
            "   ": "empty",
            "": "empty",
        }
        for expr, field in cases.items():
            with self.subTest(expr=expr):
                with self.assertRaises(CronError) as caught:
                    Cron(expr)
                if field:
                    self.assertIn(field, str(caught.exception))

    def test_cron_error_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))
        with self.assertRaises(ValueError):
            Cron("bad")

    def test_non_string_rejected(self):
        with self.assertRaises(TypeError):
            Cron(None)


class EqualityTests(unittest.TestCase):
    def test_equal_spellings(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("@annually"), Cron("0 0 1 1 *"))

    def test_day_rule_distinguishes_restrictions(self):
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertEqual(Cron("0 0 * * *"), Cron("0 0 */1 * MON"))  # fires every day
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("0 0 1-31 * MON"))

    def test_different_values_are_not_equal(self):
        self.assertNotEqual(Cron("0 0 * * *"), Cron("0 1 * * *"))
        self.assertNotEqual(Cron("* * * * *"), "* * * * *")

    def test_day_zero_does_not_affect_equality(self):
        # 1-31 with a weekday restriction fires every day under the OR rule.
        self.assertEqual(Cron("0 0 1-31 * 1"), Cron("0 0 * * *"))
        self.assertEqual(Cron("0 0 1-31 * 1"), Cron("0 0 1-31 * MON"))
        self.assertNotEqual(Cron("0 0 * * 1"), Cron("0 0 * * 2"))

    def test_immutable(self):
        cron = Cron("0 0 * * *")
        with self.assertRaises(AttributeError):
            cron.minutes = (5,)
        with self.assertRaises(AttributeError):
            del cron.minutes

    def test_usable_as_dict_key(self):
        table = {Cron("@daily"): "daily"}
        self.assertEqual(table[Cron("0 0 1-31 * *")], "daily")


if __name__ == "__main__":
    unittest.main()
