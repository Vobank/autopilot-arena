import unittest

from md2html import convert


class BlockTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(convert(""), "")
        self.assertEqual(convert(" \n\r\n\t\n"), "")

    def test_headings(self):
        self.assertEqual(convert("# A"), "<h1>A</h1>")
        self.assertEqual(convert("###### A ##  "), "<h6>A</h6>")
        self.assertEqual(convert("####### A"), "<p>####### A</p>")
        self.assertEqual(convert("#A"), "<p>#A</p>")
        self.assertEqual(convert("# a *b*"), "<h1>a <em>b</em></h1>")

    def test_paragraphs(self):
        self.assertEqual(convert("a\nb\n\n\nc"), "<p>a\nb</p>\n<p>c</p>")

    def test_lists(self):
        self.assertEqual(convert("- a\n* b"), "<ul><li>a</li><li>b</li></ul>")
        self.assertEqual(convert("1. a\n2. **b**"),
                         "<ol><li>a</li><li><strong>b</strong></li></ol>")
        self.assertEqual(convert("- a\n1. b"), "<p>- a\n1. b</p>")

    def test_fence(self):
        self.assertEqual(convert("```py\na <b>\n\n*x*\n```\nafter"),
                         "<pre><code>a &lt;b&gt;\n\n*x*</code></pre>\n<p>after</p>")
        self.assertEqual(convert("```\nopen & unclosed\n\nmore"),
                         "<pre><code>open &amp; unclosed\n\nmore</code></pre>")
        self.assertEqual(convert("```\n```"), "<pre><code></code></pre>")

    def test_fence_interrupts_paragraph(self):
        self.assertEqual(convert("a\n```\nb\n```"),
                         "<p>a</p>\n<pre><code>b</code></pre>")

    def test_crlf(self):
        self.assertEqual(convert("# a\r\n\r\nb\r\nc\r\n"), "<h1>a</h1>\n<p>b\nc</p>")


class InlineTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(convert("**b** *e* `c`"),
                         "<p><strong>b</strong> <em>e</em> <code>c</code></p>")

    def test_code_is_literal(self):
        self.assertEqual(convert("`*a* <b>`"), "<p><code>*a* &lt;b&gt;</code></p>")

    def test_link(self):
        self.assertEqual(convert('[a & *b*](http://x/?a=1&b="2")'),
                         '<p><a href="http://x/?a=1&amp;b=&quot;2&quot;">'
                         'a &amp; <em>b</em></a></p>')

    def test_escape(self):
        self.assertEqual(convert("1 < 2 & 3 > 2"), "<p>1 &lt; 2 &amp; 3 &gt; 2</p>")

    def test_stray_stars(self):
        self.assertEqual(convert("2 * 3 * 4"), "<p>2 * 3 * 4</p>")

    def test_nested(self):
        self.assertEqual(convert("**a *b* `c`**"),
                         "<p><strong>a <em>b</em> <code>c</code></strong></p>")


if __name__ == "__main__":
    unittest.main()
