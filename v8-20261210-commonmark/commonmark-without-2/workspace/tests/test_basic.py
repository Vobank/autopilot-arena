import unittest
from cmconv import to_html

CASES = [
    ("# hi *there*\n", "<h1>hi <em>there</em></h1>\n"),
    ("<http://x.y> <a@b.co>\n", '<p><a href="http://x.y">http://x.y</a> <a href="mailto:a@b.co">a@b.co</a></p>\n'),
    ("- a\n- b\n", "<ul>\n<li>a</li>\n<li>b</li>\n</ul>\n"),
    ("> q\nlazy\n", "<blockquote>\n<p>q\nlazy</p>\n</blockquote>\n"),
    ("`` a ` b ``\n", "<p><code>a ` b</code></p>\n"),
    ("[foo]: /u\n\n[foo]\n", '<p><a href="/u">foo</a></p>\n'),
    ("a <b c=\"d\"> &amp; &copy;\n", '<p>a <b c="d"> &amp; ©</p>\n'),
    ("\t foo\n", "<pre><code> foo\n</code></pre>\n"),
]


class T(unittest.TestCase):
    def test_cases(self):
        for md, out in CASES:
            self.assertEqual(to_html(md), out, md)


if __name__ == "__main__":
    unittest.main()
