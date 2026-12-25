"""Offline installer tests. All mirrors and damaged files are temporary."""
import io
from contextlib import redirect_stdout
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import setup_scout as setup
from tools import pobcalc
from tools.pobcalc.worker import Channel


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Scout's folder [1]"
        self.root.mkdir()

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_pinned_partial_checkout_and_repair(self):
        for name in ("plain", "two words", "brackets [1]", "Scout's"):
            with self.subTest(folder=name):
                if sys.platform == "win32" and set("[]'") & set(name):
                    with self.assertRaisesRegex(ValueError, "Rename the folder"):
                        self.pinned_checkout(Path(self.temp.name) / name)
                else:
                    self.pinned_checkout(Path(self.temp.name) / name)

    def pinned_checkout(self, root):
        root.mkdir()
        source, copy = root / "source", root / "copy"
        subprocess.run(["git", "init", "-q", source], check=True)

        def commit(text):
            (source / "keep").write_text(text)
            (source / "omit").write_text("extra")
            subprocess.run(["git", "add", "."], cwd=source, check=True)
            subprocess.run(["git", "-c", "user.name=Tester", "-c", "user.email=<>",
                            "-c", "commit.gpgsign=false", "commit", "-qm", "test"], cwd=source, check=True)
            return setup.revision(source)

        pin = commit("first")
        latest = commit("second")
        for location in (str(source), source.as_uri()):
            with redirect_stdout(io.StringIO()):
                setup.checkout(copy, location, pin, ["/keep"])
            self.assertEqual(setup.revision(copy), pin)
            self.assertEqual(setup.revision(source), latest)
            self.assertEqual((copy / "keep").read_text(), "first")
            self.assertFalse((copy / "omit").exists())
            (copy / "keep").unlink()

    def test_invalid_extraction_keeps_existing_file(self):
        dest = self.root / "entities.json"
        dest.write_text("original")
        with patch.object(setup, "ENTITIES", dest), patch.object(setup, "lua_command", return_value="lua"), \
                patch.object(setup, "run") as run:
            run.side_effect = lambda *args: args[-1].write_text("invalid")
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                setup.snapshot()
        self.assertEqual(dest.read_text(), "original")

    def test_environment_paths_and_modes(self):
        with patch.object(pobcalc, "LOCAL", self.root), patch.object(setup, "LOCAL", self.root):
            setup.environment("native", True)
            self.assertEqual(pobcalc.installation(), ("native", True))
            sh = (self.root / "env.sh").read_text(encoding="utf-8")
            self.assertIn("SCOUT_BUILDS=" + str(self.root / "builds"), shlex.split(sh))
            self.assertIn("Scout''s folder", (self.root / "env.ps1").read_text(encoding="utf-8-sig"))
            setup.environment("off", False)
            self.assertEqual(pobcalc.installation(), ("off", False))
            self.assertEqual(set(pobcalc.local_settings("off", False)), {"POB_DIR"})

    def test_minimal_setup_omits_optional_work(self):
        with patch.object(setup, "LOCAL", self.root), patch.object(setup, "checkout") as git, \
                patch.object(setup, "snapshot"), patch.object(setup, "database") as build, \
                patch.object(setup, "calculator") as calc, patch.object(setup, "environment") as env, \
                patch.object(sys, "argv", ["setup_scout.py", "--no-ladder", "--no-calculator"]), \
                patch.object(shutil, "which", return_value="git"), redirect_stdout(io.StringIO()):
            self.assertEqual(setup.main(), 0)
            git.assert_called_once()
            calc.assert_not_called()
            build.assert_called_once_with(False)
            env.assert_called_once_with("off", False)

    def test_docker_has_no_podman_timeout(self):
        cmd = pobcalc.Runtime(self.root, "", "docker").command()
        self.assertEqual(cmd[0], "docker")
        self.assertNotIn("--timeout", cmd)
        self.assertIn("--read-only", cmd)
        self.assertEqual(cmd[cmd.index("--network") + 1], "none")

    def test_pipe_replies_and_eof(self):
        proc = subprocess.Popen([sys.executable, "-c", 'print("log"); print("POBCALC 42"); input(); input()'],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        with proc:
            ask = Channel(proc, 5)
            self.assertEqual(ask(), 42)
            with self.assertRaisesRegex(RuntimeError, "exited"):
                ask()
