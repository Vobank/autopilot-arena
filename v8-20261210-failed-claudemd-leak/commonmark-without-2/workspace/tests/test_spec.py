"""Runs every example from the CommonMark 0.31.2 spec (tests/spec.json)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cmconv import to_html  # noqa: E402

with open(os.path.join(os.path.dirname(__file__), "spec.json"), encoding="utf-8") as f:
    EXAMPLES = json.load(f)


class SpecTests(unittest.TestCase):
    def test_examples(self):
        failures = []
        for ex in EXAMPLES:
            try:
                got = to_html(ex["markdown"])
            except Exception as e:  # noqa: BLE001
                got = "EXC %r" % e
            if got != ex["html"]:
                failures.append(ex["example"])
        self.assertEqual(failures, [], "failing spec examples: %s" % failures)


if __name__ == "__main__":
    unittest.main()
