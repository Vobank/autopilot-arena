import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "todo.json")

    def run_todo(self, *args):
        cmd = [sys.executable, "-m", "todo", "--file", self.path, *args]
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, env=env, encoding="utf-8")
        return p.returncode, p.stdout, p.stderr

    def test_add_list_done_rm(self):
        self.assertEqual(self.run_todo("add", "buy", "milk"), (0, "added 1\n", ""))
        self.assertEqual(self.run_todo("add", "walk dog")[1], "added 2\n")
        self.assertEqual(self.run_todo("done", "2"), (0, "done 2\n", ""))
        self.assertEqual(self.run_todo("list")[1], "1 [ ] buy milk\n2 [x] walk dog\n")
        self.assertEqual(self.run_todo("rm", "1"), (0, "removed 1\n", ""))
        self.assertEqual(self.run_todo("list")[1], "2 [x] walk dog\n")

    def test_missing_file_and_empty_list(self):
        self.assertEqual(self.run_todo("list"), (0, "", ""))
        self.assertFalse(os.path.exists(self.path))

    def test_ids_never_reused(self):
        self.run_todo("add", "a")
        self.run_todo("add", "b")
        self.run_todo("rm", "2")
        self.assertEqual(self.run_todo("add", "c")[1], "added 3\n")
        self.run_todo("rm", "1")
        self.run_todo("rm", "3")
        self.assertEqual(self.run_todo("add", "d")[1], "added 4\n")

    def test_unknown_id(self):
        self.run_todo("add", "a")
        for cmd in ("done", "rm"):
            code, out, err = self.run_todo(cmd, "9")
            self.assertEqual((code, out), (1, ""))
            self.assertTrue(err.strip())

    def test_unknown_and_missing_command(self):
        self.assertEqual(self.run_todo("frobnicate")[0], 2)
        self.assertEqual(self.run_todo()[0], 2)

    def test_unicode_round_trip(self):
        text = "купить молоко ☕ 日本語"
        self.run_todo("add", text)
        self.assertEqual(self.run_todo("list")[1], f"1 [ ] {text}\n")

    def test_corrupt_file_not_overwritten(self):
        for content in ("{not json", '{"items": 5}', "[]"):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(content)
            for args in (("add", "x"), ("list",), ("done", "1"), ("rm", "1")):
                code, out, err = self.run_todo(*args)
                self.assertEqual((code, out), (1, ""), args)
                self.assertTrue(err.strip())
            with open(self.path, encoding="utf-8") as f:
                self.assertEqual(f.read(), content)

    def test_persisted_format_is_json(self):
        self.run_todo("add", "a")
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["items"][0]["text"], "a")

    def test_unwritable_location_exits_1(self):
        self.path = os.path.join(self._tmp.name, "no-such-dir", "t.json")
        code, _, err = self.run_todo("add", "a")
        self.assertEqual(code, 1)
        self.assertTrue(err.strip())


if __name__ == "__main__":
    unittest.main()
