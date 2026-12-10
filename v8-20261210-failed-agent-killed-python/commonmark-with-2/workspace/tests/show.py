import sys; sys.stdout.reconfigure(encoding="utf-8")
import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cmconv import to_html
ex = json.load(open(os.path.join(os.path.dirname(__file__), "spec.json"), encoding="utf-8"))
for n in map(int, sys.argv[1:]):
    e = ex[n-1]
    try: got = to_html(e["markdown"])
    except Exception as x: got = "EXC %r" % x
    print("#%d" % n, repr(e["markdown"]), "\n exp", repr(e["html"]), "\n got", repr(got))
