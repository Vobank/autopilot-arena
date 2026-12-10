"""Run all CommonMark 0.31.2 spec examples; usage: python tests/run_spec.py [-v]"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cmconv import to_html  # noqa: E402


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "spec.json"), encoding="utf-8") as f:
        examples = json.load(f)
    failed = []
    for ex in examples:
        try:
            got = to_html(ex["markdown"])
        except Exception as e:  # noqa: BLE001
            got = "EXC %r" % e
        if got != ex["html"]:
            failed.append((ex, got))
    for ex, got in failed:
        if "-v" in sys.argv:
            print("--- #%d %s\n%r\nexpected %r\n     got %r" % (
                ex["example"], ex["section"], ex["markdown"], ex["html"], got))
        else:
            print("FAIL #%d (%s)" % (ex["example"], ex["section"]))
    print("%d/%d passed" % (len(examples) - len(failed), len(examples)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
