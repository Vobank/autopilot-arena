"""Extra edge-case tests beyond the spec examples."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from cmconv import to_html  # noqa: E402


class EdgeCases(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(to_html(''), '')
        self.assertEqual(to_html('\n\n  \n'), '')

    def test_line_endings(self):
        self.assertEqual(to_html('a\r\nb\rc\n'), '<p>a\nb\nc</p>\n')

    def test_nul_replaced(self):
        self.assertEqual(to_html('a\x00b'), '<p>a\ufffdb</p>\n')

    def test_invalid_entities_and_refs(self):
        self.assertEqual(to_html('&#0; &#x110000; &#xD800; &nope;'),
                         '<p>\ufffd \ufffd \ufffd &amp;nope;</p>\n')

    def test_unmatched_markers_stay_literal(self):
        self.assertEqual(to_html('*a _b [c ![d <e'),
                         '<p>*a _b [c ![d &lt;e</p>\n')

    def test_ref_label_too_long_is_not_a_reference(self):
        label = 'a' * 1000
        self.assertEqual(to_html('[%s]\n\n[%s]: /u' % (label, label)),
                         '<p>[%s]</p>\n<p>[%s]: /u</p>\n' % (label, label))

    def test_case_fold_label(self):
        self.assertEqual(to_html('[ẞ]\n\n[SS]: /url'), '<p><a href="/url">ẞ</a></p>\n')

    def test_surrogate_in_url(self):
        self.assertIn('%EF%BF%BD', to_html('[a](/\ud800)'))

    def test_deep_nesting_does_not_crash(self):
        self.assertTrue(to_html('>' * 60000 + ' x').startswith('<blockquote>'))
        self.assertIn('<em>', to_html('*a ' * 3000 + 'b' + '*' * 3000))
        self.assertTrue(to_html('[' * 5000 + 'a' + '](x)' * 1).startswith('<p>'))

    def test_non_str_raises_typeerror(self):
        for v in (None, 1, b'abc'):
            with self.assertRaises(TypeError):
                to_html(v)

    def test_nested_markers_not_quadratic(self):
        import time
        t = time.time()
        to_html('- ' * 8000 + 'a')
        self.assertLess(time.time() - t, 3)

    def test_pathological_inputs_are_fast(self):
        for s in ('*a ' * 30000, '[' * 30000, '`a' * 30000, '<a ' * 30000):
            to_html(s)

    def test_never_raises_on_odd_text(self):
        for s in ('\t', '- \n-\n- ', '1.', '>\t', '```', '[]:', '[a]: <', '<!--',
                  '\\', '!', '&', '* * *\n=', '\ud800'):
            self.assertIsInstance(to_html(s), str)
        self.assertEqual(to_html('\ud800 a'), '<p>\ufffd a</p>\n')


if __name__ == '__main__':
    unittest.main()
