"""Runs every example of the CommonMark 0.31.2 spec (tests/spec.json) against cmconv."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cmconv import to_html  # noqa: E402

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "spec.json"), encoding="utf-8") as f:
    EXAMPLES = json.load(f)


class SpecTests(unittest.TestCase):
    def test_examples(self):
        failures = []
        for ex in EXAMPLES:
            with self.subTest(example=ex["example"], section=ex["section"]):
                try:
                    got = to_html(ex["markdown"])
                except Exception as e:  # report as failure, keep going
                    got = "EXC %r" % (e,)
                if got != ex["html"]:
                    failures.append(ex["example"])
                self.assertEqual(got, ex["html"])


if __name__ == "__main__":
    unittest.main()
