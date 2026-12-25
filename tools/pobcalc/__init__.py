"""Headless PoB measurement and Scout entity matching."""
from contextlib import closing
from dataclasses import dataclass
import json
import math
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import xml.etree.ElementTree as ET

from tools.builddb import pieces

SCRIPT = Path(__file__).with_name("measure.lua").resolve()
IMAGE = "localhost/poe2-pob-headless:2"
BASE = "skill delivery dps dps_source ehp phys_hit ele_hit chaos_hit life es fire_res cold_res light_res".split()
METRICS = ("dps", "ehp", "phys_hit", "ele_hit")


LOCAL = Path(__file__).resolve().parents[2] / "local"


def local_settings(mode, ladder):
    settings = {"POB_DIR": str(LOCAL / "pob")}
    if ladder:
        settings["SCOUT_BUILDS"] = str(LOCAL / "builds")
    if mode in ("native", "podman", "docker"):
        settings["POB_RUNTIME"] = mode
        if mode == "native":
            settings["POB_LUAJIT"] = str(LOCAL / "lj/bin/luajit")
    return settings


def installation():
    # Read only installation flags. Never execute a shell file on import.
    try:
        mode, ladder = (LOCAL / "runtime.txt").read_text(encoding="ascii").split()
    except (OSError, ValueError):
        return None, False
    if mode not in ("native", "podman", "docker", "off") or ladder not in ("basic", "ladder"):
        return None, False
    return mode, ladder == "ladder"


_mode, _ladder = installation()
if _mode:
    for _name, _value in local_settings(_mode, _ladder).items():
        os.environ.setdefault(_name, _value)


class Entities:
    def __init__(self, path=None, *, records=None):
        self.by = dict(unique={}, skill={}, gem={}, node={})
        self.kinds = {}
        if records is None:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                records = [json.loads(raw) for raw, in db.execute("SELECT raw FROM entity ORDER BY rowid")]
        for entity in records:
            uid, kind, name = entity["uid"], entity["kind"], entity["name"]
            self.kinds[uid] = kind
            if kind.startswith("unique"):
                self.by["unique"].setdefault(name, uid)
            if entity.get("id"):
                self.by["skill"].setdefault(entity["id"], uid)
                self.by["gem"].setdefault(name, uid)
            if entity.get("node") is not None and not entity.get("option"):
                self.by["node"].setdefault(entity["node"], uid)

    def match(self, xml):
        uids, _ = pieces(xml, self.by)
        return {key: {k: uid for k, uid in lookup.items() if uid in uids}
                for key, lookup in self.by.items()}


@dataclass
class Runtime:
    directory: Path
    luajit: str
    runtime: str = "native"
    timeout: float = 120

    def __post_init__(self):
        # The unpacked runtime may contain an lj link to the container's /opt.
        lua = Path(self.luajit)
        if lua.name == "lj" and lua.is_symlink() and not lua.exists():
            lua = lua.with_name("luajit")
        if lua.parent != Path(".") or "/" in self.luajit:
            self.luajit = str(lua.absolute())

    def command(self, persistent=False):
        if self.runtime in ("podman", "docker"):
            return [self.runtime, "run", "--rm", "-i", "--network", "none", "--read-only",
                    "--pull=never", *([] if persistent or self.runtime == "docker" else ["--timeout", str(math.ceil(self.timeout))]),
                    "-v", f"{self.directory.resolve()}:/pob:ro",
                    "-v", f"{SCRIPT}:/measure.lua:ro",
                    "-v", f"{SCRIPT.with_name('weapons.lua')}:/weapons.lua:ro",
                    "-v", f"{SCRIPT.with_name('power.lua')}:/power.lua:ro",
                    "-v", f"{SCRIPT.with_name('loop3.lua')}:/loop3.lua:ro", "-w", "/pob/src", IMAGE, "/measure.lua"]
        return [self.luajit, SCRIPT.as_posix()]

    def environment(self):
        env = os.environ.copy()
        env.setdefault("LUA_PATH", "../runtime/lua/?.lua;../runtime/lua/?/init.lua;;")
        if self.runtime == "native":
            rocks = Path(self.luajit).absolute().parent.parent.parent / "rocks/lib/lua/5.1"
            if rocks.is_dir():
                env.setdefault("LUA_CPATH", str(rocks / "?.so"))
        return env

    def run(self, **request):
        proc = subprocess.run(self.command(), cwd=self.directory / "src", env=self.environment(),
                              input=json.dumps(request, ensure_ascii=False), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=self.timeout)
        for line in reversed(proc.stdout.splitlines()):
            if proc.returncode == 0 and line.startswith("POBCALC "):
                return json.loads(line.removeprefix("POBCALC "))
        raise ValueError(f"PoB exited {proc.returncode}: " + (proc.stderr or proc.stdout)[-1200:].strip())


def ratio(after, before):
    if after is not None and before and before > 0:
        value = after / before
        if math.isfinite(value):
            return value


def rows(build_id, mode, commit, result, entities=None, error=None):
    common = dict(id=build_id, mode=mode, campaign=result.get("campaign"))
    base = result.get("base", {})
    if not base.get("dps"):
        base = dict(base, dps=None)
        error = error or "unresolved damage skill"
    if entities is None:
        return [dict(common, **{key: base.get(key) for key in BASE},
                     main_combined_dps=result.get("main_combined_dps"), pob_commit=commit, error=error)]
    changes = result.get("changes", [])
    if not error and result.get("recheck") != base:
        error = "untouched build changed after ablation"
    if not error and not changes:
        error = "no matching enabled pieces"
    output = []
    for change in changes or [{}]:
        uid = change.get("uid")
        problem = error or change.get("error")
        ratios = {key + "_ratio": None if problem else ratio(change.get(key), base.get(key))
                  for key in METRICS}
        if not problem and None in ratios.values():
            problem = "undefined ratio: missing value or nonpositive baseline"
        output.append(dict(common, uid=uid, kind=entities.kinds.get(uid), **ratios, error=problem))
    return output


def measure(runtime, builds, build_id, mode, commit, entities=None, skip=None):
    try:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", build_id):
            raise ValueError("invalid build ID")
        xml = (builds / (build_id + ".xml")).read_text(encoding="utf-8")
        root = ET.fromstring(xml)
        if root.find("Build") is None:
            raise ValueError("missing Build element")
        result = runtime.run(id=build_id, xml=xml, mode=mode, skip=skip or {},
                             by=entities.match(xml) if entities else None)
        if entities and skip and result.get("changes") == [] and result.get("recheck") == result["base"]:
            return []
        return rows(build_id, mode, commit, result, entities)
    except subprocess.TimeoutExpired:
        message = f"timeout after {runtime.timeout:g}s"
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
    return rows(build_id, mode, commit, {}, entities, message)
