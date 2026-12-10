"""Crash/timing fuzz: random markdown-ish input must never raise or hang."""
import os, random, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cmconv import to_html

TOK = ["*", "_", "`", "[", "]", "(", ")", "!", "<", ">", "&", "\\", "\n", " ", "\t", "#", "-", "+",
       "1.", "1)", "=", "~~~", "```", "    ", "> ", "foo", "[a]: /u", '"t"', "<div>", "</p>", "<!--", "-->",
       "&amp;", "&#0;", "<a href='x'>", "---", "***", "\r", "\x00", "é", " "]
random.seed(1)
for i in range(20000):
    s = "".join(random.choice(TOK) for _ in range(random.randint(1, 40)))
    try:
        to_html(s)
    except Exception as e:
        print("FAIL", repr(s), repr(e)); raise
for name, s in {"stars": "*a " * 20000, "brackets": "[" * 20000, "ticks": "`a " * 20000,
                "nest": "> " * 5000 + "x", "lists": "- " * 3000 + "x", "emph": "*a_" * 20000,
                "refs": "[a]" * 10000 + "\n\n[a]: /u", "paren": "[a](" * 5000,
                "lt": "<a " * 10000, "bq": ("> a\n") * 20000}.items():
    t = time.time(); to_html(s); dt = time.time() - t
    print("%-9s %.2fs" % (name, dt))
