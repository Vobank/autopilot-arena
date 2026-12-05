import random
import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire

D = datetime


def brute_matches(c, t):
    return (t.minute in c.minutes and t.hour in c.hours
            and t.month in c.months
            and c.day_matches(t.day, (t.weekday() + 1) % 7))


class ParseTests(unittest.TestCase):
    def test_fields(self):
        c = Cron("*/15 0-23/12 1,15 MAR/2 mon-fri")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (0, 12))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (3, 5, 7, 9, 11))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_misc(self):
        self.assertEqual(Cron("5-20/10 05 * * *").minutes, (5, 15))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * 0,7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("0 0 * * 5/1").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * jan,jul *").months, (1, 7))
        self.assertEqual(Cron("  0 \t 0 * * *  ").hours, (0,))
        self.assertEqual(str(Cron("  @Daily ")), "@Daily")

    def test_invalid(self):
        bad = ["", "* * * *", "* * * * * *", "60 * * * *", "* 24 * * *",
               "* * 0 * *", "* * 32 * *", "* * * 0 *", "* * * 13 *",
               "* * * * 8", "1,,2 * * * *", "*/0 * * * *", "*/ * * * *",
               "-1 * * * *", "5-1 * * * *", "* * * * MON-SUN", "a * * * *",
               "* * * MON *", "* * * * JAN", "*\n* * * *", "* * * * *\n *",
               "@reboot", "@daily x", "1-2-3 * * * *", "*/1/2 * * * *",
               "1, * * * *", "*-5 * * * *", "* * * janu *", "١ * * * *",
               "*/+1 * * * *", "1/0 * * * *"]
        for expr in bad:
            with self.assertRaises(CronError, msg=repr(expr)):
                Cron(expr)

    def test_error_names_field(self):
        for expr, name in [("60 * * * *", "minute"), ("* 24 * * *", "hour"),
                           ("* * 32 * *", "day of month"),
                           ("* * * 13 *", "month"),
                           ("* * * * 8", "day of week")]:
            with self.assertRaises(CronError) as cm:
                Cron(expr)
            self.assertIn(name, str(cm.exception))

    def test_macros(self):
        self.assertEqual(Cron("@yearly"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@ANNUALLY"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@monthly"), Cron("0 0 1 * *"))
        self.assertEqual(Cron("@midnight"), Cron("@daily"))
        self.assertEqual(Cron("@hourly"), Cron("0 * * * *"))

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertNotEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * MON"))
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * *"))
        self.assertNotEqual(Cron("@daily"), "@daily")


class SearchTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 0, 0)),
                         D(2024, 1, 1, 0, 15))
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 0, 14, 59, 5)),
                         D(2024, 1, 1, 0, 15))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 0, 15)),
                         D(2024, 1, 1, 0))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 0, 15, 0, 1)),
                         D(2024, 1, 1, 0, 15))
        self.assertEqual(prev_fire("0 0 * * *", D(2024, 1, 1)),
                         D(2023, 12, 31))

    def test_day_rule(self):
        # 2024-09-13 is a Friday; both the 13th and every Friday fire.
        got = fires_between("0 0 13 * FRI", D(2024, 9, 1), D(2024, 10, 1))
        self.assertEqual([t.day for t in got], [6, 13, 20, 27])
        got = fires_between("0 0 13 * *", D(2024, 9, 1), D(2024, 10, 1))
        self.assertEqual([t.day for t in got], [13])
        got = fires_between("0 0 */1 * MON", D(2024, 9, 1), D(2024, 9, 8))
        self.assertEqual(len(got), 7)

    def test_leap(self):
        self.assertEqual(next_fire("0 0 29 2 *", D(2096, 2, 29)),
                         D(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(1999, 1, 1)),
                         D(2000, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2104, 2, 29)),
                         D(2096, 2, 29))

    def test_never(self):
        for expr in ["0 0 30 2 *", "0 0 31 4,6,9,11 *"]:
            t0 = time.time()
            with self.assertRaises(CronError):
                next_fire(expr, D(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(expr, D(2024, 1, 1))
            self.assertEqual(fires_between(expr, D(2000, 1, 1), D(2100, 1, 1)), [])
            self.assertLess(time.time() - t0, 1)

    def test_between(self):
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1), D(2024, 1, 1)), [])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", D(2024, 1, 2), D(2024, 1, 1))
        got = fires_between("* * * * *", D(2024, 1, 1, 0, 0, 30), D(2024, 1, 1, 0, 3))
        self.assertEqual(got, [D(2024, 1, 1, 0, 1), D(2024, 1, 1, 0, 2)])
        got = fires_between("* * * * *", D(2024, 1, 1), D(2024, 1, 1, 0, 2))
        self.assertEqual(len(got), 2)

    def test_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", D(9999, 1, 1))
        with self.assertRaises(CronError):
            next_fire("* * * * *", D(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            prev_fire("0 0 2 1 *", D(1, 1, 1))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", D(1, 1, 1))
        self.assertEqual(next_fire("0 0 1 1 *", D(9998, 1, 1)), D(9999, 1, 1))
        self.assertEqual(prev_fire("0 0 1 1 *", D(9999, 1, 2)), D(9999, 1, 1))

    def test_fast(self):
        rng = random.Random(1)
        worst = 0.0
        for expr in ["0 0 29 2 *", "59 23 31 12 *", "0 0 29 2 MON", "0 0 31 * *",
                     "5 4 29 2 *", "0 0 30 1,3,5,7,8,10,12 *"]:
            for _ in range(30):
                t = D(1, 1, 1) + timedelta(minutes=rng.randrange(5_000_000_000))
                for fn in (next_fire, prev_fire):
                    t0 = time.perf_counter()
                    try:
                        fn(expr, t)
                    except CronError:
                        pass
                    worst = max(worst, time.perf_counter() - t0)
        self.assertLess(worst, 0.05)

    def test_against_brute_force(self):
        rng = random.Random(7)
        exprs = ["*/7 */5 * * *", "0 0 13 * FRI", "30 2 29 2 *", "0 12 */10 3-5 1-3",
                 "15 8 31 * *", "0 0 * * 7", "59 23 1,31 1,12 SAT", "*/20 1-3 * jul *",
                 "0 0 */1 * MON"]
        for expr in exprs:
            c = Cron(expr)
            for _ in range(12):
                t = D(1990, 1, 1) + timedelta(minutes=rng.randrange(40 * 525_600),
                                              seconds=rng.randrange(60))
                n = next_fire(c, t)
                p = prev_fire(c, t)
                self.assertTrue(brute_matches(c, n) and n > t, (expr, t, n))
                self.assertTrue(brute_matches(c, p) and p < t, (expr, t, p))
                # nothing in between
                for a, b in ((t, n), (p, t)):
                    a = a.replace(second=0, microsecond=0)
                    if (b - a) > timedelta(days=62):
                        continue
                    x = a + timedelta(minutes=1)
                    while x < b:
                        self.assertFalse(brute_matches(c, x), (expr, t, x))
                        x += timedelta(minutes=1)
                self.assertEqual(next_fire(c, p), next_fire(c, p))
                self.assertEqual(prev_fire(c, n) < n, True)
                fb = fires_between(c, p, n + timedelta(minutes=1))
                self.assertEqual((fb[0], fb[-1]), (p, n))


class FuzzTests(unittest.TestCase):
    def test_random_expressions_match_brute_force(self):
        rng = random.Random(3)

        def field(lo, hi):
            k = rng.random()
            if k < .3:
                return "*"
            if k < .5:
                return f"*/{rng.randint(1, hi - lo + 1)}"
            a = rng.randint(lo, hi)
            if k < .7:
                return f"{a}-{rng.randint(a, hi)}/{rng.randint(1, 5)}"
            return ",".join(str(rng.randint(lo, hi)) for _ in range(rng.randint(1, 3)))

        for _ in range(60):
            c = Cron(f"{field(0, 59)} {field(0, 23)} {field(1, 31)} "
                     f"{field(1, 12)} {field(0, 6)}")
            s = D(2023, 1, 1) + timedelta(minutes=rng.randrange(600000))
            end = s + timedelta(days=70)
            expected, t = [], s
            while t < end:
                if brute_matches(c, t):
                    expected.append(t)
                t += timedelta(minutes=1)
            self.assertEqual(fires_between(c, s, end), expected, str(c))
            if expected:
                self.assertEqual(
                    next_fire(c, s - timedelta(seconds=1)), expected[0])
                self.assertEqual(
                    prev_fire(c, expected[-1] + timedelta(seconds=30)),
                    expected[-1])


if __name__ == "__main__":
    unittest.main()
