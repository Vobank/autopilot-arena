"""Random-input smoke test: to_html must never raise. Usage: python tests/fuzz.py [iterations]"""
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cmconv import to_html

TOKENS = ["*", "_", "`", "[", "]", "(", ")", "!", "<", ">", "&", "#", "-", "+", "=", "~", "\\",
          " ", "  ", "\t", "\n", "\n\n", "1.", "1)", "a", "foo", "http://x.y", ":", "\"", "'",
          "&amp;", "&#35;", "<div>", "</div>", "<!--", "-->", "```", "~~~", "    ", "> ", "- ",
          "[a]: /u", "é", " ", "\r", "\r\n", "\x00", "<a href=\"x\">"]

def main(n):
    rnd = random.Random(12345)
    for i in range(n):
        s = "".join(rnd.choice(TOKENS) for _ in range(rnd.randint(1, 60)))
        try:
            to_html(s)
        except Exception:
            print("FAIL", repr(s))
            raise
    print("ok", n)

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 20000)
