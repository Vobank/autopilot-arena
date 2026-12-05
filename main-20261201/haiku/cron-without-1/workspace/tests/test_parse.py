import unittest

from cronx import Cron, CronError


class ParseTests(unittest.TestCase):
    def test_fields_expand(self):
        cron = Cron("*/15 0-5,10 1 jan,jul MON-FRI")
        self.assertEqual(cron.minutes, (0, 15, 30, 45))
        self.assertEqual(cron.hours, (0, 1, 2, 3, 4, 5, 10))
        self.assertEqual(cron.days, (1,))
        self.assertEqual(cron.months, (1, 7))
        self.assertEqual(cron.weekdays, (1, 2, 3, 4, 5))

    def test_steps_count_from_start_of_range(self):
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("7/1 * * * *").minutes, tuple(range(7, 60)))
        self.assertEqual(Cron("0 0 * MAR/2 *").months, (3, 5, 7, 9, 11))
        self.assertEqual(Cron("* * * * */3").weekdays, (0, 3, 6))

    def test_single_number_with_step_runs_to_field_max(self):
        self.assertEqual(Cron("0 0 */10 * *").days, (1, 11, 21, 31))
        self.assertEqual(Cron("0 0 * 11 *").months, (11,))
        self.assertEqual(Cron("0 0 * 2/5 *").months, (2, 7, 12))

    def test_leading_zeros(self):
        self.assertEqual(Cron("05 00 01 01 00").minutes, (5,))
        self.assertEqual(Cron("05 00 01 01 00").weekdays, (0,))

    def test_names_are_case_insensitive(self):
        self.assertEqual(Cron("0 0 * Jan-mAR sun").months, (1, 2, 3))
        self.assertEqual(Cron("0 0 * * sat,Mon").weekdays, (1, 6))

    def test_day_of_week_seven_is_sunday(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 0,7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * */1").weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(Cron("0 0 * * 0-7").weekdays, (0, 1, 2, 3, 4, 5, 6))

    def test_whitespace(self):
        cron = Cron("  0\t 0  \t* * *\t ")
        self.assertEqual(str(cron), "0\t 0  \t* * *")
        self.assertEqual(cron.hours, (0,))

    def test_str_returns_stripped_expression(self):
        self.assertEqual(str(Cron("  @Weekly  ")), "@Weekly")
        self.assertEqual(repr(Cron("0 0 * * *")), "Cron('0 0 * * *')")

    def test_macros(self):
        expansions = {
            "@yearly": "0 0 1 1 *",
            "@ANNUALLY": "0 0 1 1 *",
            "@monthly": "0 0 1 * *",
            "@weekly": "0 0 * * 0",
            "@daily": "0 0 * * *",
            "@midnight": "0 0 * * *",
            "@hourly": "0 * * * *",
        }
        for macro, expanded in expansions.items():
            with self.subTest(macro=macro):
                self.assertEqual(Cron(macro), Cron(expanded))
                self.assertEqual(Cron(macro).minutes, Cron(expanded).minutes)
                self.assertEqual(Cron(macro).days, Cron(expanded).days)

    def test_equality_examples_from_spec(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))

    def test_equality_hash_consistent(self):
        self.assertEqual(hash(Cron("*/30 * * * *")), hash(Cron("0,30 * * * *")))
        self.assertEqual(len({Cron("@daily"), Cron("0 0 * * *"), Cron("0 1 * * *")}), 2)

    def test_equality_with_other_types(self):
        self.assertNotEqual(Cron("@daily"), "0 0 * * *")

    def test_day_rule_affects_equality(self):
        # "*/1" is a restriction, so "*/1 MON" fires every day, unlike "* MON".
        self.assertNotEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * MON"))
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * *"))

    def test_macro_counts_as_wildcard_for_day_rule(self):
        self.assertEqual(Cron("@weekly"), Cron("0 0 * * 0"))
        # "1-31" is a restriction, so the OR rule applies and every day fires.
        self.assertNotEqual(Cron("@weekly"), Cron("0 0 1-31 * 0"))
        self.assertEqual(Cron("0 0 1-31 * 0"), Cron("0 0 * * *"))


class ParseErrorTests(unittest.TestCase):
    def assertInvalid(self, expr, field=None):
        with self.assertRaises(CronError, msg=repr(expr)) as ctx:
            Cron(expr)
        if field is not None:
            self.assertIn(field, str(ctx.exception))

    def test_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))

    def test_out_of_range_names_field(self):
        self.assertInvalid("60 * * * *", "minute")
        self.assertInvalid("* 24 * * *", "hour")
        self.assertInvalid("* * 0 * *", "day of month")
        self.assertInvalid("* * 32 * *", "day of month")
        self.assertInvalid("* * * 0 *", "month")
        self.assertInvalid("* * * 13 *", "month")
        self.assertInvalid("* * * * 8", "day of week")

    def test_reversed_range(self):
        self.assertInvalid("5-4 * * * *", "minute")
        self.assertInvalid("* * * * FRI-MON", "day of week")

    def test_empty_items(self):
        self.assertInvalid("1,,2 * * * *", "minute")
        self.assertInvalid("1, 2 * * *", "minute")
        self.assertInvalid(",1 * * * *", "minute")
        self.assertInvalid("1,", "expected 5 fields")  # count check runs before field parsing

    def test_bad_steps(self):
        self.assertInvalid("*/0 * * * *", "minute")
        self.assertInvalid("*/ * * * *", "minute")
        self.assertInvalid("*/-1 * * * *", "minute")
        self.assertInvalid("*/1/2 * * * *", "minute")
        self.assertInvalid("1/x * * * *", "minute")

    def test_negative_and_garbage_characters(self):
        self.assertInvalid("-1 * * * *", "minute")
        self.assertInvalid("1- * * * *", "minute")
        self.assertInvalid("1-2-3 * * * *", "minute")
        self.assertInvalid("+5 * * * *", "minute")
        self.assertInvalid("1.5 * * * *", "minute")
        self.assertInvalid("L * * * *", "minute")
        self.assertInvalid("?? * * * *")
        self.assertInvalid("0 0 * * 1#2")

    def test_field_count(self):
        self.assertInvalid("* * * *")
        self.assertInvalid("* * * * * *")
        self.assertInvalid("")
        self.assertInvalid("   ")

    def test_other_whitespace_is_an_error(self):
        self.assertInvalid("0\n0 * * *")
        self.assertInvalid("0 0 * *\n*")
        self.assertInvalid("0\r0 * * *")
        self.assertInvalid("0\v0 * * *")

    def test_names_in_wrong_field(self):
        self.assertInvalid("JAN * * * *", "minute")
        self.assertInvalid("* * * MON *", "month")
        self.assertInvalid("* * * * JAN", "day of week")
        self.assertInvalid("* * SUN * *", "day of month")

    def test_bad_names(self):
        self.assertInvalid("* * * JANU *", "month")
        self.assertInvalid("* * * Ja *", "month")
        self.assertInvalid("* * * * MONDAY", "day of week")
        self.assertInvalid("* * * * TUES", "day of week")

    def test_macros(self):
        self.assertInvalid("@reboot", None)
        self.assertInvalid("@every", None)
        self.assertInvalid("@daily extra", None)
        self.assertInvalid("@", None)
        self.assertInvalid("0 0 * * * @daily", None)

    def test_type_error_for_non_strings(self):
        with self.assertRaises(TypeError):
            Cron(None)
        with self.assertRaises(TypeError):
            Cron(["0", "0", "*", "*", "*"])


if __name__ == "__main__":
    unittest.main()
