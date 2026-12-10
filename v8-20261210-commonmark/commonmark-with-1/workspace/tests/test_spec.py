"""Runs every example of the CommonMark 0.31.2 spec (tests/spec.json)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cmconv import to_html  # noqa: E402

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "spec.json"),
          encoding="utf-8") as f:
    EXAMPLES = json.load(f)


class SpecTests(unittest.TestCase):
    pass


def _make(ex):
    def test(self):
        self.assertEqual(to_html(ex["markdown"]), ex["html"])
    return test


for _ex in EXAMPLES:
    setattr(SpecTests, "test_example_%03d_%s" % (
        _ex["example"], _ex["section"].replace(" ", "_")), _make(_ex))

if __name__ == "__main__":
    unittest.main()
