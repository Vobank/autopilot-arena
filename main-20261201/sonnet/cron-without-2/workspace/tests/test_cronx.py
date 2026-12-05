import time
import unittest
from datetime import datetime as D

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


class ParseTests(unittest.TestCase):
    def test_expansion(self):
        self.assertEqual(Cron("*/15 * * * *").minutes, (0, 15, 30, 45))
        self.assertEqual(Cron("5-20/10 * * * *").minutes, (5, 15))
        self.assertEqual(Cron("05 * * * *").minutes, (5,))
        self.assertEqual(Cron("50/5 * * * *").minutes, (50, 55))
        self.assertEqual(Cron("* * * MAR/2 *").months, (3, 5, 7, 9, 11))
        self.assertEqual(Cron("* * * jan,jul *").months, (1, 7))
        self.assertEqual(Cron("* * * * MON-FRI").weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(Cron("* * * * 5-7").weekdays, (0, 5, 6))
        self.assertEqual(Cron("* * * * SUN-SAT").weekdays, tuple(range(7)))
        self.assertEqual(Cron("* * * * *").weekdays, tuple(range(7)))
        self.assertEqual(Cron("* * * * 0,7").weekdays, (0,))
        self.assertEqual(Cron(" \t@Weekly ").hours, (0,))
        self.assertEqual(Cron("1 \t 2 * * *").hours, (2,))

    def test_errors(self):
        for bad in ["", "* * * *", "* * * * * *", "60 * * * *", "* 24 * * *",
                    "* * 0 * *", "* * * 13 *", "* * * * 8", "1,,2 * * * *",
                    "*/0 * * * *", "*/ * * * *", "-1 * * * *", "5-1 * * * *",
                    "* * * * JAN", "* * * JAN-FOO *", "@foo", "a * * * *",
                    "*\n* * * *", "1-2-3 * * * *", "1/2/3 * * * *",
                    "٣ * * * *"]:
            with self.assertRaises(CronError, msg=bad):
                Cron(bad)
        with self.assertRaisesRegex(CronError, "day of month"):
            Cron("* * 32 * *")
        with self.assertRaisesRegex(CronError, "hour"):
            Cron("* 99 * * *")

    def test_str_eq(self):
        self.assertEqual(str(Cron("  0 0 * * 7 ")), "0 0 * * 7")
        self.assertEqual(Cron("0 0 * * 7"), Cron("@weekly"))
        self.assertEqual(hash(Cron("0 0 * * 7")), hash(Cron("@weekly")))
        self.assertEqual(Cron("*/30 * * * *"), Cron("0,30 * * * *"))
        self.assertEqual(Cron("0 0 1-31 * *"), Cron("@daily"))
        self.assertNotEqual(Cron("0 0 13 * *"), Cron("0 0 13 * FRI"))
        self.assertNotEqual(Cron("0 0 */1 * MON"), Cron("0 0 * * MON"))


class SearchTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 10, 15, 30)),
                         D(2024, 1, 1, 10, 30))
        self.assertEqual(next_fire("*/15 * * * *", D(2024, 1, 1, 10, 15)),
                         D(2024, 1, 1, 10, 30))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 10, 15)),
                         D(2024, 1, 1, 10, 0))
        self.assertEqual(prev_fire("*/15 * * * *", D(2024, 1, 1, 10, 15, 0, 5)),
                         D(2024, 1, 1, 10, 15))

    def test_day_rule(self):
        # Fridays in Sep 2024: 6, 13, 20, 27
        got = fires_between("0 0 13 * FRI", D(2024, 9, 1), D(2024, 10, 1))
        self.assertEqual([t.day for t in got], [6, 13, 20, 27])
        got = fires_between("0 0 */1 * MON", D(2024, 9, 1), D(2024, 9, 4))
        self.assertEqual(len(got), 3)

    def test_leap(self):
        self.assertEqual(next_fire("0 0 29 2 *", D(2096, 3, 1)), D(2104, 2, 29))
        self.assertEqual(prev_fire("0 0 29 2 *", D(2104, 2, 29)), D(2096, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", D(1999, 3, 1)), D(2000, 2, 29))

    def test_never(self):
        for e in ["0 0 30 2 *", "0 0 31 4,6,9,11 *"]:
            with self.assertRaises(CronError):
                next_fire(e, D(2024, 1, 1))
            with self.assertRaises(CronError):
                prev_fire(e, D(2024, 1, 1))
            self.assertEqual(fires_between(e, D(2020, 1, 1), D(2030, 1, 1)), [])

    def test_range_and_bounds(self):
        with self.assertRaises(ValueError):
            fires_between("* * * * *", D(2024, 1, 2), D(2024, 1, 1))
        self.assertEqual(fires_between("* * * * *", D(2024, 1, 1), D(2024, 1, 1)), [])
        got = fires_between("* * * * *", D(2024, 1, 1, 0, 0, 1), D(2024, 1, 1, 0, 3))
        self.assertEqual(got, [D(2024, 1, 1, 0, 1), D(2024, 1, 1, 0, 2)])
        with self.assertRaises(CronError):
            next_fire("* * * * *", D(9999, 12, 31, 23, 59))
        with self.assertRaises(CronError):
            prev_fire("* * * * *", D(1, 1, 1, 0, 0))
        self.assertEqual(next_fire("0 0 1 1 *", D(9998, 6, 1)), D(9999, 1, 1))
        self.assertEqual(prev_fire("@yearly", D(9999, 12, 31)), D(9999, 1, 1))

    def test_fast(self):
        for e, d in [("0 0 29 2 MON", D(2097, 3, 1)), ("59 23 31 12 *", D(5000, 1, 1)),
                     ("0 0 29 2 *", D(2097, 3, 1))]:
            s = time.perf_counter()
            next_fire(e, d)
            prev_fire(e, d)
            self.assertLess(time.perf_counter() - s, 0.1)


if __name__ == "__main__":
    unittest.main()
