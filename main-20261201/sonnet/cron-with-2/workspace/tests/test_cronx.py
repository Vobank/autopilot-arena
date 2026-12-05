import random
import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire

D = datetime


class ParseTests(unittest.TestCase):
    def test_basic_expansion(self):
        c = Cron("*/15 5-20/10 1,2 MAR/2 mon-fri")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 15))
        self.assertEqual(c.days, (1, 2))
        self.assertEqual(c.months, (3, 5, 7, 9, 11))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_weekdays(self):
        self.assertEqual(Cron("0 0 * * 7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("0 0 * * *").weekdays, tuple(range(7)))
        self.assertEqual(Cron("0 0 * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("0 0 * * 0,7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * 3/2").weekdays, (0, 3, 5))  # 3-7/2 -> 3,5,7 (Sunday)

    def test_long_leading_zeros_and_big_steps(self):
        self.assertEqual(Cron("0000001 * * * *").minutes, (1,))
        self.assertEqual(Cron("*/1000000 * * * *").minutes, (0,))
        with self.assertRaises(CronError):
            Cron("99999999999999999999 * * * *")

    def test_steps_and_sunday_edges(self):
        self.assertEqual(Cron("0 0 * * 7/2").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * */7").weekdays, (0,))
        self.assertEqual(Cron("0 0 * * mon-fri/2").weekdays, (1, 3, 5))
        self.assertEqual(Cron("* * * * 7-7").weekdays, (0,))
        self.assertEqual(Cron("00 00 01 01 00").months, (1,))

    def test_whitespace_and_leading_zeros(self):
        c = Cron("  05\t 01   *  JaN  * \t")
        self.assertEqual((c.minutes, c.hours, c.months), ((5,), (1,), (1,)))
        self.assertEqual(str(c), "05\t 01   *  JaN  *")
        self.assertEqual(str(Cron("  @Daily ")), "@Daily")

    def test_macros(self):
        self.assertEqual(Cron("@yearly"), Cron("@annually"))
        self.assertEqual(Cron("@yearly"), Cron("0 0 1 1 *"))
        self.assertEqual(Cron("@MIDNIGHT"), Cron("@daily"))
        self.assertEqual(Cron("@hourly").minutes, (0,))
        self.assertEqual(Cron("@monthly").days, (1,))

    def test_errors(self):
        bad = ["", "* * * *", "* * * * * *", "60 * * * *", "* 24 * * *",
               "* * 0 * *", "* * 32 * *", "* * * 13 *", "* * * 0 *",
               "* * * * 8", "1,,2 * * * *", "*/0 * * * *", "*/ * * * *",
               "-1 * * * *", "5-3 * * * *", "* * * MON *", "* * * * JAN",
               "* * * * FOO", "@foo", "@", "*\n* * * *", "* * * * *\n *",
               "a * * * *", "1-2-3 * * * *", "*-5 * * * *", "1/ * * * *",
               "+1 * * * *", "1.5 * * * *", "MON-SUN", "* * * * MON-SUN",
               "١ * * * *", "1- * * * *", ",1 * * * *", "1, * * * *",
               "99999999999999999999 * * * *", "?  * * * *", "L * * * *",
               "* * * * 1#2"]
        for expr in bad:
            with self.subTest(expr=expr):
                with self.assertRaises(CronError):
                    Cron(expr)

    def test_error_names_field(self):
        for i, name in enumerate(["minute", "hour", "day of month", "month",
                                  "day of week"]):
            parts = ["*"] * 5
            parts[i] = "99"
            with self.assertRaises(CronError) as cm:
                Cron(" ".join(parts))
            self.assertIn(name, str(cm.exception))

    def test_cron_error_is_value_error(self):
        self.assertTrue(issubclass(CronError, ValueError))
        with self.assertRaises(CronError):
            Cron(None)

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))  # 1-31 restricts, dow * -> all days
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertNotEqual(Cron("0 0 * * *"), "0 0 * * *")
        self.assertNotEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * MON"))
        self.assertEqual(Cron("0 0 */1 * MON"), Cron("@daily"))


class SearchTests(unittest.TestCase):
    def test_next_basic(self):
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 10, 0)),
                         D(2024, 1, 1, 10, 15))
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 10, 14, 59, 5)),
                         D(2024, 1, 1, 10, 15))
        self.assertEqual(next_fire("0 0 * * *", D(2024, 12, 31, 0, 0, 0, 1)),
                         D(2025, 1, 1))

    def test_prev_basic(self):
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 10, 15)),
                         D(2024, 1, 1, 10, 0))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 10, 15, 0, 1)),
                         D(2024, 1, 1, 10, 15))
        self.assertEqual(prev_fire("0 0 1 1 *", D(2024, 1, 1)), D(2023, 1, 1))

    def test_day_rule(self):
        # 2024-09-13 is a Friday; both 13ths and Fridays fire.
        got = fires_between("0 0 13 * FRI", D(2024, 9, 1), D(2024, 10, 1))
        self.assertEqual([t.day for t in got], [6, 13, 20, 27])
        got = fires_between("0 0 13 * *", D(2024, 9, 1), D(2024, 10, 1))
        self.assertEqual([t.day for t in got], [13])
        got = fires_between("0 0 */1 * MON", D(2024, 9, 1), D(2024, 9, 4))
        self.assertEqual(len(got), 3)

    def test_leap_years(self):
        self.assertEqual(next_fire("0 0 29 2 *", D(2096, 2, 29)), D(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(1999, 1, 1)), D(2000, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2104, 2, 29)), D(2096, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(2024, 3, 1)), D(2028, 2, 29))

    def test_never_fires(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *"):
            start = time.perf_counter()
            with self.assertRaises(CronError):
                next_fire(expr, D(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(expr, D(2024, 1, 1))
            self.assertLess(time.perf_counter() - start, 1)
            self.assertEqual(fires_between(expr, D(2000, 1, 1), D(2030, 1, 1)), [])

    def test_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("* * * * *", D(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", D(1, 1, 1, 0, 0))
        self.assertEqual(next_fire("* * * * *", D(9999, 12, 31, 23, 58)),
                         D(9999, 12, 31, 23, 59))
        self.assertEqual(prev_fire("* * * * *", D(1, 1, 1, 0, 1)), D(1, 1, 1, 0, 0))
        with self.assertRaises(CronError):
            next_fire("0 0 29 2 *", D(9996, 2, 29))
        with self.assertRaises(CronError):
            prev_fire("0 0 2 1 *", D(1, 1, 2))
        self.assertEqual(fires_between("* * * * *", D(9999, 12, 31, 23, 58), D.max),
                         [D(9999, 12, 31, 23, 58), D(9999, 12, 31, 23, 59)])

    def test_fires_between(self):
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1), D(2024, 1, 1)), [])
        self.assertEqual(
            fires_between("*/30 * * * *", D(2024, 1, 1, 0, 0), D(2024, 1, 1, 1, 30)),
            [D(2024, 1, 1, 0, 0), D(2024, 1, 1, 0, 30), D(2024, 1, 1, 1, 0)])
        self.assertEqual(
            fires_between("* * * * *", D(2024, 1, 1, 0, 0, 30), D(2024, 1, 1, 0, 2)),
            [D(2024, 1, 1, 0, 1)])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", D(2024, 1, 2), D(2024, 1, 1))

    def test_accepts_cron_object(self):
        c = Cron("0 12 * * *")
        self.assertEqual(next_fire(c, D(2024, 1, 1)), D(2024, 1, 1, 12))

    def test_speed(self):
        rng = random.Random(1)
        exprs = ["0 0 29 2 *", "59 23 31 12 *", "0 0 29 2 MON", "*/7 */5 */3 */2 *",
                 "0 0 31 * *", "0 0 1 1 SUN"]
        worst = 0
        for expr in exprs:
            c = Cron(expr)
            for _ in range(30):
                t = D(rng.randint(1, 9998), rng.randint(1, 12), 1, rng.randint(0, 23))
                s = time.perf_counter()
                next_fire(c, t)
                prev_fire(c, t)
                worst = max(worst, (time.perf_counter() - s) / 2)
        self.assertLess(worst, 0.05)


class BruteForceTests(unittest.TestCase):
    """Compare against a minute-by-minute reference matcher."""

    @staticmethod
    def matches(c, t, dom_star, dow_star):
        wd = (t.weekday() + 1) % 7
        if t.minute not in c.minutes or t.hour not in c.hours or t.month not in c.months:
            return False
        if dom_star and dow_star:
            return True
        if dom_star:
            return wd in c.weekdays
        if dow_star:
            return t.day in c.days
        return t.day in c.days or wd in c.weekdays

    def test_random(self):
        rng = random.Random(7)
        pool = ["*", "*/5", "1-3", "0", "15", "*/2", "3,9", "7-9/2"]
        dom_pool = ["*", "1", "15", "*/10", "29-31", "13", "1-5"]
        dow_pool = ["*", "0", "FRI", "1-3", "7", "*/3", "sat,sun"]
        month_pool = ["*", "2", "1-3", "*/4", "dec"]
        for _ in range(60):
            expr = " ".join([rng.choice(pool), rng.choice(pool[:5] + ["*/7"]),
                             rng.choice(dom_pool), rng.choice(month_pool),
                             rng.choice(dow_pool)])
            c = Cron(expr)
            parts = expr.split()
            ds, ws = parts[2] == "*", parts[4] == "*"
            start = D(2023, rng.randint(1, 12), rng.randint(1, 28), rng.randint(0, 23),
                      rng.randint(0, 59))
            end = start + timedelta(days=rng.choice([3, 40, 120]))
            expected = []
            t = start
            while t < end:
                if self.matches(c, t, ds, ws):
                    expected.append(t)
                t += timedelta(minutes=1)
            with self.subTest(expr=expr):
                self.assertEqual(fires_between(c, start, end), expected)
                if expected:
                    self.assertEqual(prev_fire(c, expected[-1] + timedelta(seconds=1)),
                                     expected[-1])
                    self.assertEqual(next_fire(c, start - timedelta(seconds=1)), expected[0])
                    if len(expected) > 2:
                        mid = expected[len(expected) // 2]
                        self.assertEqual(prev_fire(c, mid), expected[len(expected) // 2 - 1])
                        self.assertEqual(next_fire(c, mid), expected[len(expected) // 2 + 1])


if __name__ == "__main__":
    unittest.main()
