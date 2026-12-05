import random
import unittest
from datetime import datetime as dt, timedelta

from cronx import Cron, CronError, fires_between, next_fire, prev_fire


def _field(rng, lo, hi):
    kind = rng.choice("*sn rl")
    a = rng.randint(lo, hi)
    b = rng.randint(a, hi)
    if kind == "*":
        return "*"
    if kind == "s":
        return f"*/{rng.randint(1, 5)}"
    if kind == "n":
        return str(a)
    if kind == "r":
        return f"{a}-{b}"
    if kind == "l":
        return f"{a},{b}"
    return f"{a}-{b}/{rng.randint(1, 4)}"


class RandomDifferential(unittest.TestCase):
    def test_against_scan(self):
        rng = random.Random(1234)
        start, end = dt(2024, 1, 20), dt(2024, 4, 5)
        for _ in range(25):
            expr = " ".join((_field(rng, 0, 59), _field(rng, 0, 23),
                             _field(rng, 1, 31), _field(rng, 1, 12),
                             _field(rng, 0, 7)))
            c = Cron(expr)
            slow, t = [], start
            while t < end:
                if (t.minute in c.minutes and t.hour in c.hours
                        and c.date_matches(t.year, t.month, t.day)):
                    slow.append(t)
                t += timedelta(minutes=1)
            self.assertEqual(fires_between(c, start, end), slow, expr)
            for probe in (start, dt(2024, 2, 9, 13, 7, 30), end):
                nxt = [x for x in slow if x > probe]
                prv = [x for x in slow if x < probe]
                if nxt:
                    self.assertEqual(next_fire(c, probe), nxt[0], expr)
                if prv:
                    self.assertEqual(prev_fire(c, probe), prv[-1], expr)


if __name__ == "__main__":
    unittest.main()
