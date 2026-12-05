import unittest
from md2html import convert


class ConvertTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(convert(""), "")
        self.assertEqual(convert(" \n\r\n "), "")

    def test_headings(self):
        self.assertEqual(convert("# Hi *there* ##  "), "<h1>Hi <em>there</em></h1>")
        self.assertEqual(convert("###### x"), "<h6>x</h6>")

    def test_paragraphs(self):
        self.assertEqual(convert("a\r\nb\r\n\r\nc"), "<p>a\nb</p>\n<p>c</p>")

    def test_lists(self):
        self.assertEqual(convert("- a\n* b"), "<ul><li>a</li><li>b</li></ul>")
        self.assertEqual(convert("1. a\n2. **b**"), "<ol><li>a</li><li><strong>b</strong></li></ol>")

    def test_fence(self):
        self.assertEqual(convert("```py\n<a>\n\n*x*\n```\nafter"),
                         "<pre><code>&lt;a&gt;\n\n*x*</code></pre>\n<p>after</p>")
        self.assertEqual(convert("```\nopen & unclosed"), "<pre><code>open &amp; unclosed</code></pre>")

    def test_inline(self):
        self.assertEqual(convert("`a *b* <`"), "<p><code>a *b* &lt;</code></p>")
        self.assertEqual(convert('[t *x*](http://u?a=1&b="2")'),
                         '<p><a href="http://u?a=1&amp;b=&quot;2&quot;">t <em>x</em></a></p>')
        self.assertEqual(convert("a < b & c"), "<p>a &lt; b &amp; c</p>")


if __name__ == "__main__":
    unittest.main()
