import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cmconv import to_html
ex = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "spec.json"), encoding="utf-8"))
ids = [int(a) for a in sys.argv[1:]]
bad = 0
for e in ex:
    try:
        got = to_html(e["markdown"])
    except Exception as x:
        got = "EXC %r" % x
    if got != e["html"]:
        bad += 1
        if not ids or e["example"] in ids:
            print("#%d\n%r\nwant %r\ngot  %r\n" % (e["example"], e["markdown"], e["html"], got))
print("failing", bad)
