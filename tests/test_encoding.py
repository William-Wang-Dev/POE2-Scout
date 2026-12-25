"""Output must be UTF-8 even when the console uses an old Windows code page."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless((ROOT / "data/entities.json").is_file(), "requires setup")
class Encoding(unittest.TestCase):
    def test_ask_prints_utf8(self):
        env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
        run = subprocess.run([sys.executable, "-m", "scout", "ask", "--no-ladder", "search", '{"query":"Mjölner"}'],
                             cwd=ROOT, env=env, capture_output=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("Mjölner", run.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
