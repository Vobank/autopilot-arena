import time
import unittest
from datetime import datetime as dt, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


class Parsing(unittest.TestCase):
    def test_fields(self):
        c = Cron("*/15 5-7 1,15 MAR/2 mon-fri")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 6, 7))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (3, 5, 7, 9, 11))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(Cron("5-20/10 05 * * 5-7").minutes, (5, 15))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("10/20 * * * *").minutes, (10, 30, 50))

    def test_whitespace_and_str(self):
        self.assertEqual(str(Cron("  @Daily \t")), "@Daily")
        Cron("*\t*  * * *")
        for bad in ("*\n* * * *", "* * * *", "* * * * * *", ""):
            with self.assertRaises(CronError):
                Cron(bad)

    def test_errors(self):
        for bad in ("60 * * * *", "* 24 * * *", "* * 0 * *", "* * * 13 *",
                    "* * * * 8", "1,,2 * * * *", "*/0 * * * *", "*/ * * * *",
                    "-1 * * * *", "5-1 * * * *", "* * * MON *", "* * * * JAN",
                    "@foo", "a * * * *", "1-2-3 * * * *", "1/2/3 * * * *",
                    "١ * * * *"):
            with self.assertRaises(CronError, msg=bad):
                Cron(bad)
        with self.assertRaisesRegex(CronError, "day of month"):
            Cron("0 0 32 * *")
        self.assertTrue(issubclass(CronError, ValueError))

    def test_dow_step_and_names(self):
        self.assertEqual(Cron("* * * * 1/2").weekdays, (0, 1, 3, 5))
        self.assertEqual(Cron("* * * jan,JUL *").months, (1, 7))
        self.assertEqual(Cron("0 0 * * */2").weekdays, (0, 2, 4, 6))
        for e in ("0 0 31 2,4 *", "0 0 30-31 2 *"):
            with self.assertRaises(CronError):
                next_fire(e, dt(2024, 1, 1))

    def test_huge_numbers(self):
        for e in ("1" * 5000 + " * * * *", "*/" + "1" * 5000 + " * * * *"):
            with self.assertRaises(CronError):
                Cron(e)

    def test_macros(self):
        self.assertEqual(Cron("@weekly"), Cron("0 0 * * 7"))
        self.assertEqual(Cron("@annually"), Cron("@yearly"))
        self.assertEqual(Cron("@midnight"), Cron("@daily"))

    def test_equality(self):
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertEqual(hash(Cron("@weekly")), hash(Cron("0 0 * * 7")))


class Search(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(next_fire("*/15 * * * *", dt(2024, 1, 1, 10, 15, 30, 5)),
                         dt(2024, 1, 1, 10, 30))
        self.assertEqual(next_fire("*/15 * * * *", dt(2024, 1, 1, 10, 15)),
                         dt(2024, 1, 1, 10, 30))
        self.assertEqual(prev_fire("*/15 * * * *", dt(2024, 1, 1, 10, 15)),
                         dt(2024, 1, 1, 10, 0))
        self.assertEqual(prev_fire("*/15 * * * *", dt(2024, 1, 1, 10, 15, 1)),
                         dt(2024, 1, 1, 10, 15))
        self.assertEqual(prev_fire("30 10 * * *", dt(2024, 1, 1, 10, 0)),
                         dt(2023, 12, 31, 10, 30))
        self.assertEqual(next_fire("59 23 * * *", dt(2024, 12, 31, 23, 58)),
                         dt(2024, 12, 31, 23, 59))
        self.assertEqual(next_fire("0 0 * * *", dt(2024, 12, 31, 23, 59)),
                         dt(2025, 1, 1))

    def test_leap(self):
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 2, 29)), dt(2104, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", dt(2104, 2, 29)), dt(2096, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(1999, 3, 1)), dt(2000, 2, 29))

    def test_day_rule(self):
        got = fires_between("0 0 13 * FRI", dt(2024, 9, 1), dt(2024, 10, 1))
        self.assertEqual([d.day for d in got], [6, 13, 20, 27])
        got = fires_between("0 0 */1 * MON", dt(2024, 9, 1), dt(2024, 9, 4))
        self.assertEqual(len(got), 3)
        got = fires_between("0 0 13 * *", dt(2024, 9, 1), dt(2024, 12, 1))
        self.assertEqual([d.day for d in got], [13, 13, 13])

    def test_never(self):
        for e in ("0 0 30 2 *", "0 0 31 4,6,9,11 *"):
            t = time.time()
            with self.assertRaises(CronError):
                next_fire(e, dt(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(e, dt(2024, 1, 1))
            self.assertEqual(fires_between(e, dt(2024, 1, 1), dt(2030, 1, 1)), [])
            self.assertLess(time.time() - t, 1)

    def test_between(self):
        self.assertEqual(fires_between("@hourly", dt(2024, 1, 1), dt(2024, 1, 1)), [])
        with self.assertRaises(ValueError):
            fires_between("@hourly", dt(2024, 1, 2), dt(2024, 1, 1))
        got = fires_between("@hourly", dt(2024, 1, 1, 0, 0, 1), dt(2024, 1, 1, 3))
        self.assertEqual(got, [dt(2024, 1, 1, 1), dt(2024, 1, 1, 2)])
        self.assertEqual(fires_between("@hourly", dt(2024, 1, 1), dt(2024, 1, 1, 1)),
                         [dt(2024, 1, 1)])
        self.assertEqual(fires_between("0 0 * * *", dt(9999, 12, 30), dt.max),
                         [dt(9999, 12, 30), dt(9999, 12, 31)])

    def test_between_at_range_end(self):
        got = fires_between("* * * * *", dt(9999, 12, 31, 23, 58), dt.max)
        self.assertEqual(len(got), 2)
        self.assertEqual(fires_between("* * * * *", dt(9999, 12, 31, 23, 59, 30), dt.max), [])

    def test_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("* * * * *", dt.max)
        with self.assertRaises(CronError):
            prev_fire("* * * * *", dt.min)
        with self.assertRaises(CronError):
            next_fire("0 0 29 2 *", dt(9996, 3, 1))
        with self.assertRaises(CronError):
            prev_fire("0 0 29 2 *", dt(4, 2, 1))
        self.assertEqual(next_fire("0 0 1 1 *", dt(1, 1, 1)), dt(2, 1, 1))
        self.assertEqual(prev_fire("0 0 1 1 *", dt(9999, 1, 1)), dt(9998, 1, 1))

    def test_speed(self):
        for e in ["0 0 29 2 MON", "59 23 31 12 *", "0 0 29 2 *", "7 3 */9 */5 1-3"]:
            t = time.time()
            for y in (1, 2097, 5000, 9990):
                try:
                    next_fire(e, dt(y, 3, 3, 3, 3))
                    prev_fire(e, dt(y, 3, 3, 3, 3))
                except CronError:
                    pass
            self.assertLess((time.time() - t) / 8, 0.05)

    def test_bruteforce(self):
        for e in ("*/7 3,4 * 2 mon", "0 0 29 2 *", "5 5 13 * FRI"):
            c = Cron(e)
            start, end = dt(2023, 12, 30), dt(2025, 3, 5)
            slow, t = [], start
            while t < end:
                if (t.minute in c.minutes and t.hour in c.hours
                        and c.date_matches(t.year, t.month, t.day)):
                    slow.append(t)
                t += timedelta(minutes=1)
            self.assertEqual(fires_between(c, start, end), slow)
            self.assertEqual(prev_fire(c, end), slow[-1])


if __name__ == "__main__":
    unittest.main()
