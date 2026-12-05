import random
import time
import unittest
from datetime import datetime, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire

D = datetime


class ParseTests(unittest.TestCase):
    def test_fields(self):
        c = Cron("*/15 5-7 1,15 mar/3 MON-FRI")
        self.assertEqual(c.minutes, (0, 15, 30, 45))
        self.assertEqual(c.hours, (5, 6, 7))
        self.assertEqual(c.days, (1, 15))
        self.assertEqual(c.months, (3, 6, 9, 12))
        self.assertEqual(c.weekdays, (1, 2, 3, 4, 5))

    def test_steps_and_zeros(self):
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("05 * * * *").minutes, (5,))
        self.assertEqual(Cron("50/5 * * * *").minutes, (50, 55))

    def test_weekdays(self):
        self.assertEqual(Cron("* * * * 7").weekdays, (0,))
        self.assertEqual(Cron("* * * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("* * * * 0,7").weekdays, (0,))
        self.assertEqual(Cron("* * * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("* * * * *").weekdays, tuple(range(7)))
        self.assertEqual(Cron("* * * * */2").weekdays, (0, 2, 4, 6))

    def test_macros_and_whitespace(self):
        self.assertEqual(Cron("  @Daily\t"), Cron("0 0 * * *"))
        self.assertEqual(str(Cron("  1 2\t 3 4 5 ")), "1 2\t 3 4 5")
        for m in ("@reboot", "@daily x", "@", "@weekly 1"):
            with self.assertRaises(CronError):
                Cron(m)

    def test_invalid(self):
        bad = ["", "* * * *", "* * * * * *", "60 * * * *", "* 24 * * *", "* * 0 * *",
               "* * 32 * *", "* * * 0 *", "* * * 13 *", "* * * * 8", "1,,2 * * * *",
               "*/0 * * * *", "*/ * * * *", "-1 * * * *", "5-3 * * * *", "* * * * MON-SUN2",
               "* * * MON * *", "* * * * JAN", "a * * * *", "1\n2 * * * *", "1 * * * *\n",
               "*/-1 * * * *", "1-2-3 * * * *", "1/2/3 * * * *", "١ * * * *", "* * * * 7-5"
               "* * * foo * "]
        for e in bad:
            if e == "1 * * * *\n":
                continue  # surrounding whitespace is fine
            with self.subTest(e), self.assertRaises(CronError):
                Cron(e)

    def test_huge_numbers(self):
        for e in ("9" * 5000 + " * * * *", "*/" + "9" * 5000 + " * * * *"):
            with self.assertRaises(CronError):
                Cron(e)

    def test_error_names_field(self):
        for expr, name in (("61 * * * *", "minute"), ("* 25 * * *", "hour"),
                           ("* * 40 * *", "day of month"), ("* * * 13 *", "month"),
                           ("* * * * 9", "day of week")):
            with self.assertRaises(CronError) as cm:
                Cron(expr)
            self.assertIn(name, str(cm.exception))

    def test_equality(self):
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertNotEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * MON"))


class SearchTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 10, 0, 0)), D(2024, 1, 1, 10, 15))
        self.assertEqual(next_fire("0 0 * * *", D(2024, 1, 1, 0, 0, 0, 5)), D(2024, 1, 2))
        self.assertEqual(prev_fire("0 0 * * *", D(2024, 1, 1, 0, 0)), D(2023, 12, 31))
        self.assertEqual(prev_fire("0 0 * * *", D(2024, 1, 1, 0, 0, 1)), D(2024, 1, 1))

    def test_day_rule(self):
        self.assertEqual(next_fire("0 0 13 * FRI", D(2024, 9, 1)), D(2024, 9, 6))
        self.assertEqual(next_fire("0 0 13 * FRI", D(2024, 9, 12)), D(2024, 9, 13))
        self.assertEqual(next_fire("0 0 */1 * MON", D(2024, 9, 1)), D(2024, 9, 2))

    def test_leap(self):
        self.assertEqual(next_fire("0 0 29 2 *", D(2096, 2, 29)), D(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(1999, 1, 1)), D(2000, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2104, 2, 29)), D(2096, 2, 29))

    def test_never(self):
        for e in ("0 0 30 2 *", "0 0 31 4,6,9,11 *"):
            start = time.time()
            with self.assertRaises(CronError):
                next_fire(e, D(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(e, D(2024, 1, 1))
            self.assertLess(time.time() - start, 1)
            self.assertEqual(fires_between(e, D(2024, 1, 1), D(2030, 1, 1)), [])

    def test_range_limits(self):
        with self.assertRaises(CronError):
            next_fire("* * * * *", D(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", D(1, 1, 1, 0, 0))
        with self.assertRaises(CronError):
            next_fire("0 0 1 1 *", D(9999, 1, 1))
        self.assertEqual(next_fire("0 0 1 1 *", D(9998, 1, 1)), D(9999, 1, 1))

    def test_between(self):
        r = fires_between("0 12 * * *", D(2024, 1, 1, 12, 0), D(2024, 1, 4, 12, 0))
        self.assertEqual(r, [D(2024, 1, 1, 12), D(2024, 1, 2, 12), D(2024, 1, 3, 12)])
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1), D(2024, 1, 1)), [])
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1, 0, 0, 30), D(2024, 1, 1, 0, 2)),
                         [D(2024, 1, 1, 0, 1)])
        with self.assertRaises(ValueError):
            fires_between("* * * * *", D(2024, 1, 2), D(2024, 1, 1))
        self.assertEqual(fires_between("* * * * *", D(1, 1, 1), D(1, 1, 1, 0, 2)),
                         [D(1, 1, 1, 0, 0), D(1, 1, 1, 0, 1)])

    def test_matches_brute_force(self):
        rng = random.Random(1)
        exprs = ["*/7 3,4 * * *", "0 0 13 * FRI", "30 6 29-31 2,12 *", "0 0 * * 7",
                 "5 4 */10 */3 1-3", "0 0 29 2 *", "59 23 31 * *"]
        for e in exprs:
            c = Cron(e)
            start = D(2023, 1, 1) + timedelta(minutes=rng.randrange(600000))
            end = start + timedelta(days=400)
            t, brute = start.replace(second=0), []
            while t < end:
                if (t.minute in c.minutes and t.hour in c.hours and t.month in c.months
                        and c.day_matches(t.day, (t.weekday() + 1) % 7)):
                    brute.append(t)
                t += timedelta(minutes=1)
            brute = [x for x in brute if x >= start]
            self.assertEqual(fires_between(c, start, end), brute, e)
            if len(brute) >= 3:
                mid = brute[len(brute) // 2]
                self.assertEqual(prev_fire(c, mid), brute[len(brute) // 2 - 1])
                self.assertEqual(next_fire(c, mid), brute[len(brute) // 2 + 1])

    def test_prev_fire_sunday_and_names(self):
        self.assertEqual(prev_fire("30 8 * * sun", D(2024, 9, 4)), D(2024, 9, 1, 8, 30))
        self.assertEqual(next_fire("0 0 1 jan,JUL *", D(2024, 2, 1)), D(2024, 7, 1))

    def test_cron_object_accepted_and_set_dedup(self):
        c = Cron("0 0 * * 7")
        self.assertEqual(next_fire(c, D(2024, 9, 1)), D(2024, 9, 8))
        self.assertEqual(len({c, Cron("@weekly"), Cron("0 0 * * 0")}), 1)

    def test_search_ignores_sub_minute_input(self):
        self.assertEqual(next_fire("* * * * *", D(2024, 1, 1, 0, 0, 59, 999999)), D(2024, 1, 1, 0, 1))
        self.assertEqual(prev_fire("* * * * *", D(2024, 1, 1, 0, 1, 0, 1)), D(2024, 1, 1, 0, 1))

    def test_between_near_datetime_max(self):
        self.assertEqual(fires_between("* * * * *", D.max, D.max), [])
        self.assertEqual(fires_between("* * * * *", D(9999, 12, 31, 23, 59, 30), D.max), [])
        self.assertEqual(fires_between("* * * * *", D(9999, 12, 31, 23, 58), D.max),
                         [D(9999, 12, 31, 23, 58), D(9999, 12, 31, 23, 59)])

    def test_speed(self):
        worst = 0
        for e in ("0 0 29 2 *", "59 23 31 12 *", "0 0 29 2 MON", "* * * * *"):
            for t in (D(1, 1, 1), D(2096, 3, 1), D(9998, 12, 31)):
                s = time.perf_counter()
                for f in (next_fire, prev_fire):
                    try:
                        f(e, t)
                    except CronError:
                        pass
                worst = max(worst, time.perf_counter() - s)
        self.assertLess(worst, 0.05)


if __name__ == "__main__":
    unittest.main()
