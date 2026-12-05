import random
import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire

D = datetime


class ParseTests(unittest.TestCase):
    def test_fields(self):
        c = Cron("*/15 5-20/10 1,2 MAR/2 MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 15))
        self.assertEqual(c.months, (3, 5, 7, 9, 11))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * sun-sat").weekdays, tuple(range(7)))
        self.assertEqual(Cron("05 0 * * *").minutes, (5,))
        self.assertEqual(Cron("50/5 0 * * *").minutes, (50, 55))

    def test_errors(self):
        bad = ["", "* * * *", "* * * * * *", "60 * * * *", "* 24 * * *",
               "* * 0 * *", "* * * 13 *", "* * * * 8", "1,,2 * * * *",
               "*/0 * * * *", "*/ * * * *", "-1 * * * *", "5-1 * * * *",
               "* * * MON *", "* * * * JAN", "@foo", "0 0\n* * *", "a * * * *",
               "1-2-3 * * * *", "* * * * SAT-SUN", "٣ * * * *"]
        for e in bad:
            with self.assertRaises(CronError, msg=e):
                Cron(e)
        with self.assertRaisesRegex(CronError, "day of month"):
            Cron("0 0 32 * *")

    def test_whitespace_macros(self):
        self.assertEqual(str(Cron("  @Daily \n")), "@Daily")
        self.assertEqual(Cron("0\t 0  * * *"), Cron("@midnight"))

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))


class SearchTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 10, 7, 30)),
                         D(2024, 1, 1, 10, 15))
        self.assertEqual(next_fire("0 0 * * *", D(2024, 1, 1)), D(2024, 1, 2))
        self.assertEqual(prev_fire("0 0 * * *", D(2024, 1, 1)), D(2023, 12, 31))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 10, 15, 1)),
                         D(2024, 1, 1, 10, 15))

    def test_day_rule(self):
        got = fires_between("0 0 13 * FRI", D(2024, 9, 1), D(2024, 10, 1))
        self.assertEqual([t.day for t in got], [6, 13, 20, 27])
        got = fires_between("0 0 */1 * MON", D(2024, 9, 1), D(2024, 9, 4))
        self.assertEqual(len(got), 3)

    def test_leap(self):
        self.assertEqual(next_fire("0 0 29 2 *", D(2096, 2, 29)), D(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(2000, 3, 1)), D(2004, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2104, 2, 29)), D(2096, 2, 29))

    def test_never(self):
        for e in ["0 0 30 2 *", "0 0 31 4,6,9,11 *"]:
            with self.assertRaises(CronError):
                next_fire(e, D(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(e, D(2024, 1, 1))
            self.assertEqual(fires_between(e, D(2000, 1, 1), D(3000, 1, 1)), [])

    def test_between(self):
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1), D(2024, 1, 1)), [])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", D(2024, 1, 2), D(2024, 1, 1))
        self.assertEqual(
            fires_between("* * * * *", D(2024, 1, 1, 0, 0, 1), D(2024, 1, 1, 0, 2)),
            [D(2024, 1, 1, 0, 1)])

    def test_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("* * * * *", D(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", D(1, 1, 1))
        self.assertEqual(next_fire("0 0 1 1 *", D(9998, 1, 1)), D(9999, 1, 1))
        self.assertEqual(
            fires_between("* * * * *", D(9999, 12, 31, 23, 58), D(9999, 12, 31, 23, 59)),
            [D(9999, 12, 31, 23, 58)])

    def test_speed(self):
        start = time.perf_counter()
        for e in ["0 0 29 2 MON", "59 23 31 12 *", "0 0 29 2 *"]:
            next_fire(e, D(2097, 1, 1))
            prev_fire(e, D(2103, 1, 1))
            next_fire(e, D(1, 1, 1))
            prev_fire(e, D(9998, 12, 31))
        self.assertLess((time.perf_counter() - start) / 12, 0.05)

    def test_bruteforce(self):
        rng = random.Random(1)
        exprs = ["*/7 */5 * * *", "0 0 13 * FRI", "30 4 1,15 * *", "0 0 29 2 *",
                 "15 10 * 1-3 MON-WED", "5 5 31 * *", "0 0 * * 7"]
        start = D(2023, 12, 1)
        minutes = [start + timedelta(minutes=i) for i in range(60 * 24 * 800)]
        for e in exprs:
            c = Cron(e)
            truth = [t for t in minutes if self._match(c, t)]
            self.assertEqual(fires_between(c, start, minutes[-1]), truth, e)
            for _ in range(30):
                t = start + timedelta(minutes=rng.randrange(60 * 24 * 700),
                                      seconds=rng.randrange(60))
                later = [x for x in truth if x > t]
                earlier = [x for x in truth if x < t]
                if later:
                    self.assertEqual(next_fire(c, t), later[0], e)
                if earlier:
                    self.assertEqual(prev_fire(c, t), earlier[-1], e)

    @staticmethod
    def _match(c, t):
        if t.minute not in c.minutes or t.hour not in c.hours or t.month not in c.months:
            return False
        return c._day_ok(t.day, (t.weekday() + 1) % 7)


if __name__ == "__main__":
    unittest.main()
