"""Build the quoteable gem stat lines with PoB's own tooltip code."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

LOCAL = Path(__file__).resolve().parents[1] / "local"
SCRIPT = Path(__file__).with_suffix(".lua")
HERE = str(SCRIPT.parent) + os.sep


def lua_command():
    return (shutil.which(os.getenv("POB_LUAJIT", "")) or shutil.which("luajit")
            or shutil.which(str(LOCAL / "lj/bin/luajit")))


def bundled_lua():
    sys.path.insert(0, str(LOCAL / "extractor"))
    try:
        try:
            from lupa.luajit21 import LuaRuntime
        except ImportError:  # The macOS package has no LuaJIT.
            from lupa.lua51 import LuaRuntime
    finally:
        sys.path.pop(0)
    return LuaRuntime


def translate(root):
    root = str(Path(root).resolve())
    if lua := lua_command():
        run = 'local script, root, here = ...; print(assert(loadfile(script))()(root, here))'
        proc = subprocess.run([lua, "-", str(SCRIPT), root, HERE], input=run, encoding="utf-8", capture_output=True)
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip())
        result = proc.stdout
    else:
        result = bundled_lua()().execute(SCRIPT.read_text(encoding="utf-8"))(root, HERE)
    return json.loads(result)


def add_lines(entity, translated):
    """Deduplicate by sentence, keeping the calculator warning from any stat set."""
    def key(text):
        return " ".join(text.split()).casefold().rstrip(".")

    existing = {key(line) for line in entity["text"]}
    added = {}
    for row in translated:
        text = row["text"].strip()
        normalized = key(text)
        if not normalized or normalized in existing:
            continue
        record = added.setdefault(normalized, {"text": text})
        if row.get("unmodelled"):
            record["unmodelled"] = True
        if condition := row.get("condition"):
            record["condition"] = condition
    if added:
        entity["lines"] = list(added.values())
