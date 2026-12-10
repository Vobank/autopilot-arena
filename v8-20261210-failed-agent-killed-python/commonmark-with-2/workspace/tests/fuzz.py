"""Crash/perf fuzz: random Markdown-ish input must never raise or hang."""
import os, random, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cmconv import to_html

TOK = ["*", "_", "`", "[", "]", "(", ")", "<", ">", "!", "\\", "&", "#", "-", "+", "=",
       "1.", " ", "  ", "\t", "\n", "\n\n", "foo", "http://a.b", "&amp;", "~~~", "```", "<div>",
       "</p>", "<!--", "-->", "[a]: /u", '"t"', "\r", "\u00a0", "é", "    ", "> ", "- ", "* * *"]
random.seed(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
for i in range(20000):
    s = "".join(random.choice(TOK) for _ in range(random.randint(1, 40)))
    try:
        to_html(s)
    except Exception as e:
        print("CRASH", repr(s), repr(e)); raise SystemExit(1)
for name, s in [("quotes", "> " * 5000 + "x"), ("lists", "".join(" " * i + "- a\n" for i in range(0, 400))),
                ("brackets", "[" * 20000), ("stars", "*a " * 20000), ("ticks", "`a" * 20000),
                ("parens", "[a](" + "(" * 20000), ("emph", "*a**" * 10000), ("html", "<a " * 20000)]:
    t = time.time()
    try:
        to_html(s)
    except Exception as e:
        print("CRASH", name, repr(e)); raise SystemExit(1)
    print(name, round(time.time() - t, 2))
print("ok")
