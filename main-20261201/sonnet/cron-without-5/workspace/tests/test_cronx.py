import time
import unittest
from datetime import datetime as D

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


class ParseTests(unittest.TestCase):
    def test_fields(self):
        c = Cron("*/15 5-7 1,2 MAR/2 MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 6, 7))
        self.assertEqual(c.months, (3, 5, 7, 9, 11))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("05 * * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("* * * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("* * * * 0,7").weekdays, (0,))
        self.assertEqual(Cron("50/5 * * * *").minutes, (50, 55))

    def test_errors(self):
        bad = ["", "* * * *", "* * * * * *", "60 * * * *", "* 24 * * *", "* * 0 * *",
               "* * * 13 *", "* * * * 8", "1,,2 * * * *", "*/0 * * * *", "*/ * * * *",
               "-1 * * * *", "5-2 * * * *", "* * * MON *", "* * * * JAN", "@foo",
               "*\n* * * *", "a * * * *", "1-2-3 * * * *", "*/-1 * * * *",
               "@daily x", "1 2 3 4\n5", "* * * * MONDAY"]
        for expr in bad:
            with self.assertRaises(CronError, msg=expr):
                Cron(expr)
        self.assertTrue(issubclass(CronError, ValueError))

    def test_error_names_field(self):
        for expr, name in [("60 * * * *", "minute"), ("* 24 * * *", "hour"),
                           ("* * 32 * *", "day of month"), ("* * * 13 *", "month"),
                           ("* * * * 8", "day of week")]:
            with self.assertRaises(CronError) as cm:
                Cron(expr)
            self.assertIn(name, str(cm.exception))

    def test_whitespace_and_macros(self):
        self.assertEqual(str(Cron("  0\t5  * * *\n")), "0\t5  * * *")
        self.assertEqual(Cron(" @DAILY ").hours, (0,))
        self.assertEqual(Cron("@hourly").minutes, (0,))

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))


class SearchTests(unittest.TestCase):
    def test_next_prev(self):
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 0, 0, 30)), D(2024, 1, 1, 0, 15))
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 0, 15)), D(2024, 1, 1, 0, 30))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 0, 15)), D(2024, 1, 1, 0))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 0, 15, 1)), D(2024, 1, 1, 0, 15))
        self.assertEqual(next_fire("@yearly", D(2024, 12, 31, 23, 59)), D(2025, 1, 1))
        self.assertEqual(prev_fire("@yearly", D(2025, 1, 1)), D(2024, 1, 1))

    def test_day_rule(self):
        # 2024-09-13 is a Friday
        self.assertEqual(next_fire("0 0 13 * FRI", D(2024, 9, 6, 0, 0)), D(2024, 9, 13))
        self.assertEqual(next_fire("0 0 13 * FRI", D(2024, 9, 7)), D(2024, 9, 13))
        self.assertEqual(next_fire("0 0 13 * FRI", D(2024, 9, 1)), D(2024, 9, 6))
        self.assertEqual(next_fire("0 0 */1 * MON", D(2024, 9, 3)), D(2024, 9, 4))
        self.assertEqual(next_fire("0 0 * * MON", D(2024, 9, 3)), D(2024, 9, 9))

    def test_leap(self):
        self.assertEqual(next_fire("0 0 29 2 *", D(2096, 2, 29)), D(2104, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2104, 2, 29)), D(2096, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(1999, 1, 1)), D(2000, 2, 29))

    def test_never(self):
        for expr in ["0 0 30 2 *", "0 0 31 4,6,9,11 *"]:
            start = time.time()
            with self.assertRaises(CronError):
                next_fire(expr, D(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(expr, D(2024, 1, 1))
            self.assertEqual(fires_between(expr, D(2024, 1, 1), D(2030, 1, 1)), [])
            self.assertLess(time.time() - start, 1)

    def test_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("* * * * *", D.max.replace(second=0, microsecond=0))
        with self.assertRaises(CronError):
            next_fire("0 0 29 2 *", D(9996, 3, 1))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", D.min)
        self.assertEqual(next_fire("@yearly", D(9998, 6, 1)), D(9999, 1, 1))
        self.assertEqual(prev_fire("@yearly", D(5, 1, 1)), D(4, 1, 1))

    def test_between(self):
        r = fires_between("0 */6 * * *", D(2024, 1, 1, 0, 0), D(2024, 1, 2, 0, 0))
        self.assertEqual(r, [D(2024, 1, 1, h) for h in (0, 6, 12, 18)])
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1), D(2024, 1, 1)), [])
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1, 0, 0, 1), D(2024, 1, 1, 0, 2)),
                         [D(2024, 1, 1, 0, 1)])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", D(2024, 1, 2), D(2024, 1, 1))

    def test_fast(self):
        c = Cron("59 23 29 2 SUN")
        start = time.time()
        for y in range(1, 9990, 37):
            next_fire(c, D(y, 3, 1))
            prev_fire(c, D(y, 3, 1)) if y > 10 else None
        self.assertLess((time.time() - start) / 270, 0.05)


if __name__ == "__main__":
    unittest.main()
