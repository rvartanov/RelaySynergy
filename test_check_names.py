"""The check on neutral names and on docs that move with the code (tools/check_names.py)."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).parent / "tools" / "check_names.py"


class CheckNames(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        self.git("init", "-q", "-b", "main")
        self.write("web/a.js", "let old = 'Zebedee';\n")
        self.git("branch", "base")

    def git(self, *args):
        command = ["git", "-c", "user.name=Person A", "-c", "user.email=a@example.test", *args]
        subprocess.run(command, cwd=self.repo, check=True, capture_output=True)

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def check(self, *args, names="Zebedee\n"):
        done = subprocess.run(
            [sys.executable, str(TOOL), "--base", "base", *args],
            cwd=self.repo, env={**os.environ, "NEUTRAL_NAMES": names}, capture_output=True, text=True,
        )
        return done.returncode, done.stdout + done.stderr

    def test_an_added_name_fails_without_showing_the_word(self):
        self.write("web/a.js", "let old = 'Zebedee';\nlet two = 'Zebedee';\n")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("file=web/a.js,line=2::", out)
        self.assertNotIn("line=1", out)
        self.assertNotIn("Zebedee", out)

    def test_vendored_files_and_longer_words_are_left_out(self):
        self.write("web/ds/a.css", "/* Zebedee */\n")
        self.write("web/b.js", "// Zebedees\n")
        self.assertEqual(self.check()[0], 0)

    def test_without_a_list_it_says_that_it_was_skipped(self):
        self.write("web/b.js", "// Zebedee\n")
        code, out = self.check(names="")
        self.assertEqual(code, 0)
        self.assertIn("::warning::", out)

    def test_code_without_docs_gets_a_warning(self):
        self.write("web/b.js", "// text\n")
        self.assertIn("no documentation", self.check("--source", "web/")[1])
        self.assertNotIn("no documentation", self.check("--source", "web/", "--labels", "no-docs")[1])
        self.write("docs/b.md", "text\n")
        self.assertNotIn("no documentation", self.check("--source", "web/")[1])


if __name__ == "__main__":
    unittest.main()
