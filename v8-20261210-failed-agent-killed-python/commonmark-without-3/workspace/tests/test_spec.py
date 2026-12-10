import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cmconv import to_html


class SpecTests(unittest.TestCase):
    def test_examples(self):
        with open(os.path.join(os.path.dirname(__file__), "spec.json"), encoding="utf-8") as f:
            for e in json.load(f):
                with self.subTest(example=e["example"]):
                    self.assertEqual(to_html(e["markdown"]), e["html"])


if __name__ == "__main__":
    unittest.main()
