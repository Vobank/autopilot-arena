import time
import unittest
from datetime import datetime as D, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


class Parse(unittest.TestCase):
    def test_fields(self):
        c = Cron("*/15 5-7 1,2 MAR/2 mon-fri")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 6, 7))
        self.assertEqual(c.months, (3, 5, 7, 9, 11))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(Cron("5-20/10 * * * 5-7").minutes, (5, 15))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("05 0 * * *").minutes, (5,))
        self.assertEqual(Cron("50/5 0 * * *").minutes, (50, 55))

    def test_bad(self):
        for e in ["", "* * * *", "* * * * * *", "60 * * * *", "1,,2 * * * *",
                  "*/0 * * * *", "*/ * * * *", "-1 * * * *", "5-1 * * * *",
                  "* * * JAN *x", "* * * * JAN", "* * * * 8", "@foo",
                  "* * *\n* *", "a * * * *", "* * 0 * *", "* * * 13 *"]:
            with self.assertRaises(CronError, msg=e):
                Cron(e)
        with self.assertRaisesRegex(CronError, "day of month"):
            Cron("* * 32 * *")

    def test_macros_str_eq(self):
        self.assertEqual(str(Cron("  @Daily ")), "@Daily")
        self.assertEqual(Cron("\t0  0\t* * 7"), Cron("@weekly"))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))


class Search(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 0, 59, 30)),
                         D(2024, 1, 1, 1, 0))
        self.assertEqual(next_fire("0 0 * * *", D(2024, 12, 31, 0, 0)),
                         D(2025, 1, 1))
        self.assertEqual(prev_fire("0 0 * * *", D(2024, 1, 1, 0, 0)),
                         D(2023, 12, 31))
        self.assertEqual(prev_fire("0 0 * * *", D(2024, 1, 1, 0, 0, 5)),
                         D(2024, 1, 1))

    def test_day_rule(self):
        self.assertEqual(next_fire("0 0 13 * FRI", D(2024, 9, 1)),
                         D(2024, 9, 6))
        self.assertEqual(next_fire("0 0 13 * FRI", D(2024, 9, 12)),
                         D(2024, 9, 13))
        self.assertEqual(next_fire("0 0 */1 * MON", D(2024, 9, 1)),
                         D(2024, 9, 2))

    def test_leap(self):
        self.assertEqual(next_fire("0 0 29 2 *", D(2096, 2, 29)),
                         D(2104, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2104, 2, 29)),
                         D(2096, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(2000, 1, 1)),
                         D(2000, 2, 29))

    def test_never(self):
        t = time.time()
        for e in ["0 0 30 2 *", "0 0 31 4,6,9,11 *"]:
            with self.assertRaises(CronError):
                next_fire(e, D(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(e, D(2024, 1, 1))
            self.assertEqual(fires_between(e, D(2024, 1, 1), D(2030, 1, 1)), [])
        self.assertLess(time.time() - t, 1)

    def test_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("* * * * *", D(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", D(1, 1, 1))
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", D(9999, 1, 2))
        self.assertEqual(prev_fire("* * * * *", D(1, 1, 1, 0, 1)), D(1, 1, 1))

    def test_between(self):
        r = fires_between("0 * * * *", D(2024, 1, 1, 0, 0), D(2024, 1, 1, 3, 0))
        self.assertEqual(r, [D(2024, 1, 1, h) for h in range(3)])
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1),
                                       D(2024, 1, 1)), [])
        self.assertEqual(len(fires_between("* * * * *", D(2024, 1, 1, 0, 0, 1),
                                           D(2024, 1, 1, 0, 3))), 2)
        with self.assertRaises(ValueError):
            fires_between("* * * * *", D(2024, 1, 2), D(2024, 1, 1))

    def test_fast(self):
        t = time.time()
        next_fire("0 0 29 2 MON", D(2097, 3, 1))
        prev_fire("59 23 31 12 *", D(9998, 1, 1))
        self.assertLess(time.time() - t, 0.1)

    def test_bruteforce(self):
        c = Cron("7,40 3,15 13,20 */3 FRI")
        start, end = D(2023, 1, 1), D(2024, 6, 1)
        brute, t = [], start
        while t < end:
            if (t.minute in c.minutes and t.hour in c.hours
                    and t.month in c.months
                    and (t.day in c.days
                         or (t.weekday() + 1) % 7 in c.weekdays)):
                brute.append(t)
            t += timedelta(minutes=1)
        self.assertEqual(fires_between(c, start, end), brute)
        for a, b in zip(brute, brute[1:]):
            self.assertEqual(prev_fire(c, b), a)


if __name__ == "__main__":
    unittest.main()
