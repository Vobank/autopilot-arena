import functools
import random
import time
import unittest
from datetime import datetime, timedelta, timezone

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


@functools.lru_cache(maxsize=None)
def _oracle_parse(expr):
    return Cron(expr), tuple(expr.split())


def oracle_matches(expr, moment):
    """Brute-force reference: the day rule is applied to the raw field text here."""
    cron, fields = _oracle_parse(expr)
    dom, dow = fields[2], fields[4]
    weekday = (moment.weekday() + 1) % 7
    dom_hit = moment.day in cron.days
    dow_hit = weekday in cron.weekdays
    if dom != "*" and dow != "*":
        day_ok = dom_hit or dow_hit
    else:
        day_ok = dom_hit and dow_hit
    return (
        moment.minute in cron.minutes
        and moment.hour in cron.hours
        and moment.month in cron.months
        and day_ok
    )


def brute_fires(expr, start, end):
    result = []
    moment = start
    while moment < end:
        if oracle_matches(expr, moment):
            result.append(moment)
        moment += timedelta(minutes=1)
    return result


class SpecExamplesTests(unittest.TestCase):
    def test_next_fire_is_strictly_later(self):
        self.assertEqual(
            next_fire("*/15 * * * *", datetime(2026, 1, 1, 10, 0)), datetime(2026, 1, 1, 10, 15)
        )
        self.assertEqual(
            next_fire("* * * * *", datetime(2026, 1, 1, 10, 0, 30, 500)), datetime(2026, 1, 1, 10, 1)
        )
        self.assertEqual(
            next_fire("0 0 * * *", datetime(2026, 12, 1, 0, 0)), datetime(2026, 12, 2, 0, 0)
        )

    def test_prev_fire_is_strictly_earlier(self):
        self.assertEqual(
            prev_fire("*/15 * * * *", datetime(2026, 1, 1, 10, 0)), datetime(2026, 1, 1, 9, 45)
        )
        self.assertEqual(
            prev_fire("*/15 * * * *", datetime(2026, 1, 1, 10, 0, 1)), datetime(2026, 1, 1, 10, 0)
        )

    def test_results_have_zero_seconds(self):
        moment = next_fire("* * * * *", datetime(2026, 5, 5, 5, 5, 5, 999999))
        self.assertEqual((moment.second, moment.microsecond), (0, 0))

    def test_fires_between_bounds(self):
        expr = "0 * * * *"
        self.assertEqual(
            fires_between(expr, datetime(2026, 1, 1, 10, 0), datetime(2026, 1, 1, 12, 0)),
            [datetime(2026, 1, 1, 10, 0), datetime(2026, 1, 1, 11, 0)],
        )
        self.assertEqual(fires_between(expr, datetime(2026, 1, 1, 10, 0), datetime(2026, 1, 1, 10, 0)), [])
        with self.assertRaises(ValueError):
            fires_between(expr, datetime(2026, 1, 1, 12, 0), datetime(2026, 1, 1, 10, 0))

    def test_accepts_cron_objects(self):
        cron = Cron("@hourly")
        self.assertEqual(next_fire(cron, datetime(2026, 1, 1, 10, 30)), datetime(2026, 1, 1, 11, 0))

    def test_leap_day_and_gregorian_rule(self):
        self.assertEqual(
            next_fire("0 0 29 2 *", datetime(2096, 2, 29, 0, 0)), datetime(2104, 2, 29, 0, 0)
        )
        self.assertEqual(
            next_fire("0 0 29 2 *", datetime(2000, 1, 1)), datetime(2000, 2, 29)
        )
        self.assertEqual(
            prev_fire("0 0 29 2 *", datetime(2104, 2, 29, 0, 0)), datetime(2096, 2, 29, 0, 0)
        )
        self.assertEqual(
            next_fire("0 0 29 2 *", datetime(2099, 3, 1)), datetime(2104, 2, 29)
        )

    def test_impossible_expressions_raise(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2 *"):
            with self.subTest(expr=expr):
                start = time.perf_counter()
                with self.assertRaises(CronError):
                    next_fire(expr, datetime(2026, 1, 1))
                with self.assertRaises(CronError):
                    prev_fire(expr, datetime(2026, 1, 1))
                self.assertEqual(fires_between(expr, datetime(2026, 1, 1), datetime(2030, 1, 1)), [])
                self.assertLess(time.perf_counter() - start, 1.0)

    def test_or_rule_keeps_impossible_day_of_month_possible(self):
        # 31 February never exists, but the Monday alternative fires in February.
        self.assertEqual(next_fire("0 0 31 2 MON", datetime(2026, 1, 1)), datetime(2026, 2, 2))
        self.assertEqual(
            fires_between("0 0 31 2 MON", datetime(2026, 2, 1), datetime(2026, 2, 10)),
            [datetime(2026, 2, 2), datetime(2026, 2, 9)],
        )

    def test_day_rule_either_day_fires(self):
        # 13th OR Friday in December 2026.
        fires = fires_between("0 0 13 * FRI", datetime(2026, 12, 1), datetime(2027, 1, 1))
        for moment in fires:
            self.assertTrue(moment.day == 13 or (moment.weekday() + 1) % 7 == 5, moment)
        self.assertIn(datetime(2026, 12, 13), fires)
        self.assertTrue(any(moment.day != 13 for moment in fires))

    def test_star_or_range_day_restriction(self):
        # "*/1" is a restriction, so the day-of-week ORs with it: every day fires.
        fires = fires_between("0 0 */1 * MON", datetime(2026, 12, 1), datetime(2026, 12, 8))
        self.assertEqual(len(fires), 7)
        # "*" in day of month: only the weekday decides.
        fires = fires_between("0 0 * * 7", datetime(2026, 12, 1), datetime(2026, 12, 8))
        self.assertEqual(len(fires), 1)
        self.assertEqual((fires[0].weekday() + 1) % 7, 0)

    def test_naive_only(self):
        aware = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            next_fire("* * * * *", aware)


class RangeEdgeTests(unittest.TestCase):
    def test_end_of_datetime_range(self):
        with self.assertRaises(CronError):
            next_fire("0 0 * * *", datetime(9999, 12, 31, 12))
        with self.assertRaises(CronError):
            next_fire("* * * * *", datetime.max)
        with self.assertRaises(CronError):
            prev_fire("0 0 * * *", datetime(1, 1, 1, 0, 0))
        self.assertEqual(
            fires_between("* * * * *", datetime(9999, 12, 31, 23, 58), datetime.max),
            [datetime(9999, 12, 31, 23, 58), datetime(9999, 12, 31, 23, 59)],
        )
        self.assertEqual(prev_fire("* * * * *", datetime(9999, 12, 31, 23, 59, 59)), datetime(9999, 12, 31, 23, 59))

    def test_searches_are_fast(self):
        cases = [
            ("0 0 29 2 *", datetime(1, 1, 1)),
            ("0 0 29 2 *", datetime(9996, 2, 29)),
            ("59 23 31 12 *", datetime(1, 1, 1)),
            ("0 0 31 12 MON", datetime(9998, 12, 1)),
            ("0 0 13 * FRI", datetime(5000, 1, 1)),
            ("59 23 31 12 *", datetime(9998, 12, 31, 23, 59)),
        ]
        for expr, when in cases:
            with self.subTest(expr=expr, when=when):
                for search, arg in ((next_fire, when), (prev_fire, when)):
                    start = time.perf_counter()
                    try:
                        search(expr, arg)
                    except CronError:
                        pass
                    self.assertLess(time.perf_counter() - start, 0.05)


class OracleTests(unittest.TestCase):
    """Cross-check the jumping search against minute-by-minute brute force."""

    def test_random_expressions_match_brute_force(self):
        rng = random.Random(20261201)
        minute_choices = ["*", "*/15", "0", "5-20/10", "0,30", "*/7"]
        hour_choices = ["*", "0", "9-17", "*/6", "23", "1,13"]
        dom_choices = ["*", "1", "*/1", "13", "29-31", "2,15"]
        month_choices = ["*", "12", "JAN-DEC", "*/3", "11,12"]
        dow_choices = ["*", "FRI", "MON-FRI", "0", "7", "*/2", "SAT,SUN"]
        window_start = datetime(2026, 11, 20)
        window_end = datetime(2026, 12, 12)
        for _ in range(25):
            expr = " ".join(
                [
                    rng.choice(minute_choices),
                    rng.choice(hour_choices),
                    rng.choice(dom_choices),
                    rng.choice(month_choices),
                    rng.choice(dow_choices),
                ]
            )
            with self.subTest(expr=expr):
                expected = brute_fires(expr, window_start, window_end)
                self.assertEqual(fires_between(expr, window_start, window_end), expected)
                if expected:
                    probe = expected[len(expected) // 2]
                    later = [moment for moment in expected if moment > probe]
                    earlier = [moment for moment in expected if moment < probe]
                    if later:
                        self.assertEqual(next_fire(expr, probe), later[0])
                    if earlier:
                        self.assertEqual(prev_fire(expr, probe), earlier[-1])


if __name__ == "__main__":
    unittest.main()
