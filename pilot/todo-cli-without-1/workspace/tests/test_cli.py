import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "todo.json")

    def run_todo(self, *args, code=0):
        p = subprocess.run([sys.executable, "-m", "todo", "--file", self.path, *args],
                           cwd=ROOT, capture_output=True, encoding="utf-8")
        self.assertEqual(p.returncode, code, p.stderr)
        return p

    def test_empty_list(self):
        self.assertEqual(self.run_todo("list").stdout, "")

    def test_add_list_done_rm(self):
        self.assertEqual(self.run_todo("add", "buy", "milk").stdout, "added 1\n")
        self.run_todo("add", "x")
        self.assertEqual(self.run_todo("done", "2").stdout, "done 2\n")
        self.assertEqual(self.run_todo("list").stdout, "1 [ ] buy milk\n2 [x] x\n")
        self.assertEqual(self.run_todo("rm", "1").stdout, "removed 1\n")
        self.assertEqual(self.run_todo("list").stdout, "2 [x] x\n")

    def test_ids_not_reused(self):
        self.run_todo("add", "a")
        self.run_todo("rm", "1")
        self.assertEqual(self.run_todo("add", "b").stdout, "added 2\n")

    def test_unknown_id(self):
        for cmd in ("done", "rm"):
            p = self.run_todo(cmd, "9", code=1)
            self.assertTrue(p.stderr)

    def test_unknown_command(self):
        self.run_todo("frob", code=2)

    def test_unicode(self):
        self.run_todo("add", "café", "☕ 日本")
        self.assertEqual(self.run_todo("list").stdout, "1 [ ] café ☕ 日本\n")

    def test_corrupt_file_untouched(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        for args in (("list",), ("add", "x"), ("done", "1")):
            p = self.run_todo(*args, code=1)
            self.assertTrue(p.stderr)
        with open(self.path) as f:
            self.assertEqual(f.read(), "{not json")


if __name__ == "__main__":
    unittest.main()
