"""Print failing spec examples: python tests/run_spec.py [-v]"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cmconv import to_html
ex = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "spec.json"), encoding="utf-8"))
bad = 0
for e in ex:
    try:
        got = to_html(e["markdown"])
    except Exception as x:
        got = "EXC %r" % (x,)
    if got != e["html"]:
        bad += 1
        print("#%d [%s]\n md: %r\n exp: %r\n got: %r" % (e["example"], e["section"], e["markdown"], e["html"], got))
print("failed %d / %d" % (bad, len(ex)))
