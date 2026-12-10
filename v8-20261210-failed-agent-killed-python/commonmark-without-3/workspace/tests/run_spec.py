import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cmconv import to_html

def main():
    with open(os.path.join(os.path.dirname(__file__), "spec.json"), encoding="utf-8") as f:
        ex = json.load(f)
    fails = []
    for e in ex:
        try:
            got = to_html(e["markdown"])
        except Exception as x:
            got = "EXC %r" % x
        if got != e["html"]:
            fails.append((e, got))
    print("passed %d/%d" % (len(ex) - len(fails), len(ex)))
    for e, got in fails[:int(sys.argv[1]) if len(sys.argv) > 1 else 10]:
        print("--- #%d %s\n%r\nexpected %r\ngot      %r" % (e["example"], e["section"], e["markdown"], e["html"], got))
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())
