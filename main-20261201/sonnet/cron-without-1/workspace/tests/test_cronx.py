import time
import unittest
from datetime import datetime as D

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


class ParseTests(unittest.TestCase):
    def test_fields(self):
        c = Cron("*/15 5-7 1,15 MAR/3 mon-fri")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 6, 7))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (3, 6, 9, 12))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(Cron("5-20/10 0 1 1 5-7").minutes, (5, 15))
        self.assertEqual(Cron("05 0 1 1 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("50/5 0 1 1 *").minutes, (50, 55))

    def test_invalid(self):
        for e in ["", "* * * *", "* * * * * *", "60 * * * *", "1,,2 * * * *",
                  "*/0 * * * *", "*/ * * * *", "-1 * * * *", "5-1 * * * *",
                  "* * * JAN-X *", "* * * MON * *", "* * * * JAN", "@bogus",
                  "*\n* * * *", "0 0 0 * *", "* * * 13 *", "* * * * 8",
                  "a * * * *"]:
            with self.assertRaises(CronError, msg=e):
                Cron(e)
        with self.assertRaises(CronError) as cm:
            Cron("0 0 * * 9")
        self.assertIn("day of week", str(cm.exception))

    def test_macros_and_str(self):
        self.assertEqual(str(Cron("  @DAILY\n")), "@DAILY")
        self.assertEqual(Cron("\t0  0\t* * *"), Cron("@midnight"))

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))


class SearchTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 0, 0)), D(2024, 1, 1, 0, 15))
        self.assertEqual(next_fire("0 0 * * *", D(2024, 12, 31, 0, 0, 30)), D(2025, 1, 1))
        self.assertEqual(prev_fire("0 0 * * *", D(2024, 1, 1)), D(2023, 12, 31))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 0, 20, 5)), D(2024, 1, 1, 0, 15))
        self.assertEqual(prev_fire("30 10 * * *", D(2024, 1, 1, 9)), D(2023, 12, 31, 10, 30))

    def test_day_rule(self):
        # 2024-09-13 is a Friday: the 13th plus every Friday
        got = fires_between("0 0 13 * FRI", D(2024, 9, 1), D(2024, 10, 1))
        self.assertEqual([t.day for t in got], [6, 13, 20, 27])
        got = fires_between("0 0 */1 * MON", D(2024, 9, 1), D(2024, 9, 4))
        self.assertEqual(len(got), 3)

    def test_leap(self):
        self.assertEqual(next_fire("0 0 29 2 *", D(2096, 2, 29)), D(2104, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2104, 2, 29)), D(2096, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(1999, 1, 1)), D(2000, 2, 29))

    def test_never(self):
        for e in ["0 0 30 2 *", "0 0 31 4,6,9,11 *"]:
            t = time.time()
            with self.assertRaises(CronError):
                next_fire(e, D(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(e, D(2024, 1, 1))
            self.assertEqual(fires_between(e, D(2024, 1, 1), D(2030, 1, 1)), [])
            self.assertLess(time.time() - t, 1)

    def test_between(self):
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1), D(2024, 1, 1)), [])
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1, 0, 0, 1), D(2024, 1, 1, 0, 3)),
                         [D(2024, 1, 1, 0, 1), D(2024, 1, 1, 0, 2)])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", D(2024, 1, 2), D(2024, 1, 1))

    def test_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("* * * * *", D.max)
        with self.assertRaises(CronError):
            prev_fire("* * * * *", D.min)
        self.assertEqual(next_fire("* * * * *", D(1, 1, 1)), D(1, 1, 1, 0, 1))
        self.assertEqual(prev_fire("0 0 1 1 *", D(9999, 12, 31)), D(9999, 1, 1))

    def test_speed(self):
        t = time.time()
        for e in ["0 0 29 2 MON", "0 0 29 2 *", "59 23 31 12 *"]:
            for y in (1, 2097, 9990):
                for f in (next_fire, prev_fire):
                    try:
                        f(e, D(y, 3, 1))
                    except CronError:  # e.g. nothing before year 1
                        pass
        self.assertLess((time.time() - t) / 18, 0.05)


if __name__ == "__main__":
    unittest.main()
