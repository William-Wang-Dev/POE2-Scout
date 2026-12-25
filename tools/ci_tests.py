"""Run the tests; on GitHub, show each distinct failure as an annotation."""
import os
import re
import subprocess
import sys

run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                     capture_output=True, text=True, encoding="utf-8", errors="replace")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
print(run.stdout + run.stderr)
if run.returncode and os.environ.get("GITHUB_ACTIONS"):
    noise = [x for x in run.stderr.splitlines() if x.startswith(("fatal:", "error:", "remote:"))]
    if noise:
        print("::error title=stderr::" + "%0A".join(noise[:20]).replace("\r", ""))
    blocks = re.split(r"\n={60,}\n", run.stderr)[1:]
    for start in range(0, min(len(blocks), 45), 5):
        text = "\n---\n".join(b.splitlines()[0] + "\n" + "\n".join(b.strip().splitlines()[-12:])[-700:]
                              for b in blocks[start:start + 5])
        text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::error title={len(blocks)} failures::{text}")
sys.exit(run.returncode)
