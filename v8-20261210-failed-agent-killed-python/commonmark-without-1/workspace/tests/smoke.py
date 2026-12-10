import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cmconv import to_html

CASES = [
 ("# foo\n", "<h1>foo</h1>\n"),
 ("\tfoo\tbaz\t\tbim\n", "<pre><code>foo\tbaz\t\tbim\n</code></pre>\n"),
 ("- foo\n- bar\n", "<ul>\n<li>foo</li>\n<li>bar</li>\n</ul>\n"),
 ("- foo\n\n- bar\n", "<ul>\n<li>\n<p>foo</p>\n</li>\n<li>\n<p>bar</p>\n</li>\n</ul>\n"),
 ("*foo **bar** baz*\n", "<p><em>foo <strong>bar</strong> baz</em></p>\n"),
 ("[foo]: /url \"title\"\n\n[foo]\n", "<p><a href=\"/url\" title=\"title\">foo</a></p>\n"),
 ("![foo *bar*](/url)\n", "<p><img src=\"/url\" alt=\"foo bar\" /></p>\n"),
 ("> # Foo\n> bar\n> baz\n", "<blockquote>\n<h1>Foo</h1>\n<p>bar\nbaz</p>\n</blockquote>\n"),
 ("Foo\n---\n", "<h2>Foo</h2>\n"),
 ("```ruby\ndef\n```\n", "<pre><code class=\"language-ruby\">def\n</code></pre>\n"),
 ("<div>\n*hi*\n</div>\n", "<div>\n*hi*\n</div>\n"),
 ("foo  \nbar\\\nbaz\n", "<p>foo<br />\nbar<br />\nbaz</p>\n"),
 ("<http://a.b/c>  <a@b.co> `` a`b ``\n", "<p><a href=\"http://a.b/c\">http://a.b/c</a>  <a href=\"mailto:a@b.co\">a@b.co</a> <code>a`b</code></p>\n"),
 ("1. a\n   - b\n\n     c\n2. d\n", None),
 ("- a\n  - b\n  - c\n- d\n", "<ul>\n<li>a\n<ul>\n<li>b</li>\n<li>c</li>\n</ul>\n</li>\n<li>d</li>\n</ul>\n"),
 ("***\n---\n___\n", "<hr />\n<hr />\n<hr />\n"),
 ("&copy; &#35; &amp;\n", "<p>© # &amp;</p>\n"),
 ("[a](<b c>) [x](/u(a)b \"t\")\n", None),
 ("- \n  foo\n-\n\n  bar\n", None),
]
bad = 0
for src, exp in CASES:
    got = to_html(src)
    if exp is None:
        print(repr(src), '->', repr(got)); continue
    if got != exp:
        bad += 1
        print("FAIL", repr(src), "\n got", repr(got), "\n exp", repr(exp))
print("bad", bad)
