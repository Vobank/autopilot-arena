import random
import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire

D = datetime


class ParsingTests(unittest.TestCase):
    def test_basic_expansion(self):
        c = Cron("*/15 5-7 1,15 mar/3 MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 6, 7))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (3, 6, 9, 12))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_steps_and_leading_zeros(self):
        self.assertEqual(Cron("5-20/10 05 * * *").minutes, (5, 15))
        self.assertEqual(Cron("5-20/10 05 * * *").hours, (5,))
        self.assertEqual(Cron("50/5 * * * *").minutes, (50, 55))

    def test_weekdays(self):
        self.assertEqual(Cron("* * * * 7").weekdays, (0,))
        self.assertEqual(Cron("* * * * 0,7").weekdays, (0,))
        self.assertEqual(Cron("* * * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("* * * * sun-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("* * * * *").weekdays, tuple(range(7)))
        self.assertEqual(Cron("* * * * 5/2").weekdays, (0, 5))

    def test_whitespace(self):
        self.assertEqual(str(Cron("  0 \t 0  * * *\t")), "0 \t 0  * * *")
        self.assertEqual(str(Cron(" @Daily ")), "@Daily")
        for bad in ("0 0 *\n* *", "0\n0 * * *", "0 0 * * *\n0"):
            with self.assertRaises(CronError, msg=repr(bad)):
                Cron(bad)

    def test_macros(self):
        self.assertEqual(Cron("@YEARLY"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@annually"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@monthly"), Cron("0 0 1 * *"))
        self.assertEqual(Cron("@midnight"), Cron("@daily"))
        self.assertEqual(Cron("@hourly").minutes, (0,))
        with self.assertRaises(CronError):
            Cron("@reboot")
        with self.assertRaises(CronError):
            Cron("@daily *")

    def test_invalid(self):
        bad = ["", "* * * *", "* * * * * *", "60 * * * *", "* 24 * * *",
               "* * 0 * *", "* * 32 * *", "* * * 0 *", "* * * 13 *",
               "* * * * 8", "1,,2 * * * *", ",1 * * * *", "1, * * * *",
               "*/0 * * * *", "*/ * * * *", "-1 * * * *", "5-1 * * * *",
               "* * * MON *", "* * * * JAN", "* * * * MONDAY", "a * * * *",
               "*/-1 * * * *", "1/2/3 * * * *", "1-2-3 * * * *", "? * * * *",
               "1 2 3 4 5#2", "٣ * * * *", "9" * 5000 + " * * * *", "L * * * *"]
        for expr in bad:
            with self.assertRaises(CronError, msg=repr(expr)):
                Cron(expr)

    def test_error_names_field(self):
        for expr, name in [("60 * * * *", "minute"), ("* 24 * * *", "hour"),
                           ("* * 32 * *", "day of month"),
                           ("* * * 13 *", "month"),
                           ("* * * * 8", "day of week"),
                           ("* * * * x", "day of week")]:
            with self.assertRaises(CronError) as ctx:
                Cron(expr)
            self.assertIn(name, str(ctx.exception))

    def test_error_is_valueerror(self):
        self.assertTrue(issubclass(CronError, ValueError))
        with self.assertRaises(CronError):
            Cron(None)

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertNotEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * MON"))
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("@daily"))
        self.assertNotEqual(Cron("@daily"), "@daily")


class SearchTests(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 0, 0)),
                         D(2024, 1, 1, 0, 15))
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 0, 14, 59, 5)),
                         D(2024, 1, 1, 0, 15))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 0, 15)),
                         D(2024, 1, 1, 0, 0))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 0, 15, 0, 1)),
                         D(2024, 1, 1, 0, 15))

    def test_day_rule(self):
        # 2024-09-13 is a Friday; 2024-09-06 is the Friday before.
        c = Cron("0 0 13 * FRI")
        self.assertEqual(fires_between(c, D(2024, 9, 1), D(2024, 9, 30)),
                         [D(2024, 9, 6), D(2024, 9, 13), D(2024, 9, 20), D(2024, 9, 27)])
        self.assertIn(D(2024, 10, 13),
                      fires_between(c, D(2024, 10, 1), D(2024, 10, 31)))  # a Sunday
        self.assertEqual(len(fires_between("0 0 */1 * MON", D(2024, 9, 1), D(2024, 9, 8))), 7)
        self.assertEqual(len(fires_between("0 0 1 * MON", D(2024, 9, 1), D(2024, 9, 30))), 5)

    def test_leap_years(self):
        self.assertEqual(next_fire("0 0 29 2 *", D(2096, 2, 29)), D(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(1999, 1, 1)), D(2000, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2104, 2, 29)), D(2096, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2100, 6, 1)), D(2096, 2, 29))

    def test_never_fires(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2 *"):
            t = time.time()
            with self.assertRaises(CronError):
                next_fire(expr, D(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(expr, D(2024, 1, 1))
            self.assertEqual(fires_between(expr, D(2000, 1, 1), D(3000, 1, 1)), [])
            self.assertLess(time.time() - t, 1)

    def test_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("* * * * *", D.max)
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", D(9999, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", D.min)
        with self.assertRaises(CronError):
            prev_fire("0 0 1 1 *", D(1, 1, 1))
        self.assertEqual(next_fire("* * * * *", D(9999, 12, 31, 23, 58)),
                         D(9999, 12, 31, 23, 59))
        self.assertEqual(prev_fire("* * * * *", D(1, 1, 1, 0, 1)), D(1, 1, 1, 0, 0))
        self.assertEqual(len(fires_between("* * * * *", D(9999, 12, 31, 23, 58), D.max)), 2)

    def test_between(self):
        self.assertEqual(fires_between("0 * * * *", D(2024, 1, 1, 0, 0), D(2024, 1, 1, 3, 0)),
                         [D(2024, 1, 1, h) for h in range(3)])
        self.assertEqual(fires_between("0 * * * *", D(2024, 1, 1, 0, 0, 1), D(2024, 1, 1, 2, 0, 1)),
                         [D(2024, 1, 1, 1), D(2024, 1, 1, 2)])
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1), D(2024, 1, 1)), [])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", D(2024, 1, 2), D(2024, 1, 1))

    def test_speed(self):
        worst = ["0 0 29 2 MON", "59 23 29 2 *", "0 0 31 * *", "0 0 29 2 *"]
        for expr in worst:
            c = Cron(expr)
            for y in (1, 1900, 2096, 2100, 9990, 9998):
                t = time.perf_counter()
                for f in (next_fire, prev_fire):
                    try:
                        f(c, D(y, 3, 1))
                    except CronError:
                        pass
                self.assertLess(time.perf_counter() - t, 0.05, (expr, y))

    def test_against_brute_force(self):
        rng = random.Random(7)
        exprs = ["*/7 */5 * * *", "0 0 13 * FRI", "30 2 1,15 */3 *", "0 12 * * MON-FRI",
                 "5 4 29-31 * 0", "15 10 * 2 *", "0 0 */10 * 1,3"]
        for _ in range(15):
            exprs.append(" ".join(
                rng.choice(["*", str(rng.randint(lo, hi)), f"*/{rng.randint(1, 9)}",
                            f"{lo}-{hi}"])
                for lo, hi in ((0, 59), (0, 23), (1, 31), (1, 12), (0, 6))))
        for expr in exprs:
            c = Cron(expr)
            start = D(2023, 12, 20, 11, 11)
            end = start + timedelta(days=40)
            expected, t = [], start
            t = start
            while t < end:
                if (t.minute in c.minutes and t.hour in c.hours and t.month in c.months
                        and c._day_table[t.day][(t.weekday() + 1) % 7]):
                    expected.append(t)
                t += timedelta(minutes=1)
            self.assertEqual(fires_between(c, start, end), expected, expr)
            if expected:
                self.assertEqual(next_fire(c, start - timedelta(seconds=1)), expected[0])
                self.assertEqual(prev_fire(c, expected[-1] + timedelta(seconds=1)), expected[-1])
                for a, b in zip(expected, expected[1:]):
                    self.assertEqual(next_fire(c, a), b)
                    self.assertEqual(prev_fire(c, b), a)


if __name__ == "__main__":
    unittest.main()
