"""Runs every CommonMark 0.31.2 spec example (tests/spec.json) against cmconv."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cmconv import to_html  # noqa: E402

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "spec.json"), encoding="utf-8") as f:
    EXAMPLES = json.load(f)


class SpecTests(unittest.TestCase):
    def test_examples(self):
        failures = []
        for ex in EXAMPLES:
            try:
                got = to_html(ex["markdown"])
            except Exception as e:  # report, don't abort
                got = "EXCEPTION %r" % (e,)
            if got != ex["html"]:
                failures.append(ex)
        if failures:
            msg = ["%d of %d spec examples failed" % (len(failures), len(EXAMPLES))]
            for ex in failures[:10]:
                msg.append("#%d [%s]\n%r\nexpected %r\n" % (
                    ex["example"], ex["section"], ex["markdown"], ex["html"]))
            self.fail("\n".join(msg))


if __name__ == "__main__":
    unittest.main()
