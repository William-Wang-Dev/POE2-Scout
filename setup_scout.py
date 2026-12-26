"""Install the pinned Scout snapshot and optional headless calculator."""
import argparse
from contextlib import closing
import hashlib
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import sys

sys.dont_write_bytecode = True
if sys.version_info < (3, 11):
    sys.exit("Scout needs Python 3.11 or newer.")

from tools.pobcalc import IMAGE, LOCAL, Runtime, installation, local_settings
from tools.gemlines import bundled_lua, lua_command

ROOT = LOCAL.parent
POB = LOCAL / "pob"
CORPUS = LOCAL / "corpus"
LEAGUE = "poe2/conquerors-of-wraeclast"
SNAPS = ("day-3", "2026-12-23")
POB_REV = "ca45d2aca3ea35499fd9ae3912897dc6c7b331f5"
CORPUS_REV = "9101af8bcaac60bc274d40bfe93375b76b92cb20"
LJ_REV = "2460b3ff93a1c955de3d62cfc825de7d68dc272e"
UTF8_REV = "1bb70d45208d4033dcc75efee968be70534dd3ab"
ENTITIES = ROOT / "data/entities.json"
SHA = "0a14091eb06bb02c7f8954183ad60f060c2efe0175b7e4622277a07893994c60"
DB = LOCAL / "scout.db"
LUA = LOCAL / "lj/bin/luajit"
UTF8 = LOCAL / "rocks/lib/lua/5.1/lua-utf8.so"
ERRORS = (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError)


def run(*args, cwd=ROOT, **kwargs):
    return subprocess.run(args, cwd=cwd, check=True, **kwargs)


def revision(path):
    if (path / ".git").is_dir() and shutil.which("git"):
        result = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=path,
                                capture_output=True, text=True)
        return result.stdout.strip()


def checkout(path, source, pin, patterns=()):
    """Fetch one commit and materialize just the requested files."""
    if source.startswith("-"):
        raise ValueError("Expected a Git URL or local repository path")
    if "://" not in source:
        mirror = Path(source).expanduser()
        if mirror.is_dir():
            if sys.platform == "win32" and set("[]'") & set(str(mirror.resolve())):
                raise ValueError("Git on Windows cannot read a local source folder with [ ] or ' in its path. "
                                 "Rename the folder or install from the internet.")
            source = mirror.resolve().as_uri()
    if source == path.resolve().as_uri() or path.is_symlink():
        raise ValueError(f"Use a separate source repository outside {path}")
    print(f"Preparing {path.name} at {pin[:12]}", flush=True)
    if not (path / ".git").is_dir():
        if path.exists() and any(path.iterdir()):
            raise ValueError(f"Expected an empty directory or a setup checkout at {path}")
        run("git", "init", "-q", path)

    def git(*args, **kwargs):
        run("git", "-c", "core.autocrlf=false", *args, cwd=path, **kwargs)

    git("config", "remote.origin.url", source)
    # Skipping unused files saves downloads. A local mirror does not need it.
    partial = bool(patterns) and not source.startswith("file:")
    if partial:
        git("config", "remote.origin.promisor", "true")
        git("config", "remote.origin.partialclonefilter", "blob:none")
    if patterns:
        git("sparse-checkout", "set", "--no-cone", "--stdin",
            input="\n".join(patterns) + "\n", text=True)
    if revision(path) != pin:
        filters = ["--filter=blob:none"] if partial else []
        git("fetch", "-q", "--depth=1", "--no-tags", *filters, "origin", pin)
    git("checkout", "-q", "--force", "--detach", pin)
    if revision(path) != pin:
        raise RuntimeError(f"Wrong revision in {path}")


def snapshot_ok(path):
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == SHA


def snapshot():
    if snapshot_ok(ENTITIES):
        return
    if not lua_command():
        try:
            bundled_lua()
        except ImportError:
            run(sys.executable, "-m", "pip", "install", "--only-binary=:all:",
                "--target", LOCAL / "extractor", "lupa==2.6")
    temp = ENTITIES.with_suffix(".json.tmp")
    run(sys.executable, "-B", "-m", "tools.corpus", POB, temp)
    if not snapshot_ok(temp):
        raise RuntimeError(f"Unexpected entities SHA-256. Kept {temp} for inspection.")
    temp.replace(ENTITIES)


def database_ok(path, ladder):
    if not path.is_file():
        return False
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            counts = dict(db.execute("SELECT snapshot,count(*) FROM build GROUP BY snapshot"))
            expected = {"day-3": 421, "2026-12-23": 427} if ladder else {}
            sizes = [db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                     for table in ("entity", "search", "fact", "build_piece")]
            return (counts == expected and sizes == [3665, 3665, 5505, 64941 if ladder else 0]
                    and db.execute("PRAGMA user_version").fetchone() == (1,)
                    and db.execute("PRAGMA quick_check").fetchone() == ("ok",))
    except sqlite3.Error:
        return False


def database(ladder):
    if not database_ok(DB, ladder):
        temp = LOCAL / "building.db"
        run(sys.executable, "-B", "-m", "tools.builddb", ENTITIES, CORPUS / LEAGUE,
            temp, *(SNAPS if ladder else ()))
        if not database_ok(temp, ladder):
            raise RuntimeError("Unexpected database contents")
        temp.replace(DB)
    if ladder:
        # The calculator expects a flat XML directory. Match builddb's first ID wins.
        builds = LOCAL / "builds"
        builds.mkdir(exist_ok=True)
        with closing(sqlite3.connect(DB)) as db:
            for name, snap in db.execute("SELECT id,snapshot FROM build"):
                src = CORPUS / LEAGUE / snap / "builds" / (name + ".xml")
                dest = builds / src.name
                if dest.exists() and (src.samefile(dest) or src.read_bytes() == dest.read_bytes()):
                    continue
                dest.unlink(missing_ok=True)
                try:
                    dest.hardlink_to(src)
                except OSError:
                    shutil.copyfile(src, dest)


def native():
    lj, utf8 = LOCAL / "LuaJIT", LOCAL / "luautf8"
    checkout(lj, "https://github.com/LuaJIT/LuaJIT.git", LJ_REV)
    checkout(utf8, "https://github.com/starwing/luautf8.git", UTF8_REV)
    cc = shutil.which("gcc") or shutil.which("cc")
    run("make", "-s", "-j4", "CC=" + cc, cwd=lj)
    LUA.parent.mkdir(parents=True, exist_ok=True)
    UTF8.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(lj / "src/luajit", LUA)
    run(cc, "-O2", "-fPIC", "-shared", "-I", lj / "src", utf8 / "lutf8lib.c", "-o", UTF8)


def probe(mode):
    if mode not in ("native", "docker", "podman"):
        return False
    try:
        return bool(Runtime(POB, str(LUA), mode).run(options=True))
    except ERRORS as exc:
        print(f"{mode} unavailable ({exc})", file=sys.stderr)
        return False


def calculator():
    if sys.platform.startswith("linux"):
        if LUA.is_file() and UTF8.is_file() and probe("native"):
            return "native"
        if shutil.which("make") and (shutil.which("gcc") or shutil.which("cc")):
            try:
                native()
                if probe("native"):
                    return "native"
            except ERRORS as exc:
                print(f"Native build failed ({exc})", file=sys.stderr)
    for engine in ("docker", "podman"):
        if not shutil.which(engine):
            continue
        try:
            if subprocess.run([engine, "image", "inspect", IMAGE], capture_output=True).returncode:
                run(engine, "build", "-t", IMAGE, "-f", "Containerfile", ".", cwd=ROOT / "tools/pobcalc")
            if probe(engine):
                return engine
        except ERRORS as exc:
            print(f"{engine} failed ({exc})", file=sys.stderr)
    print("Calculator unavailable. Search, check and cycle still work. See README.md.", file=sys.stderr)
    return "off"


def write(path, text, encoding="utf-8"):
    data = text.encode(encoding)
    if not path.is_file() or path.read_bytes() != data:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)


def environment(mode, ladder):
    settings = local_settings(mode, ladder)
    sh = "".join(f"export {key}={shlex.quote(value)}\n" for key, value in settings.items())
    ps = "".join(f"$env:{key} = '" + value.replace("'", "''") + "'\n" for key, value in settings.items())
    write(LOCAL / "env.sh", sh)
    write(LOCAL / "env.ps1", ps, "utf-8-sig")
    write(LOCAL / "runtime.txt", mode + (" ladder\n" if ladder else " basic\n"))


def builds_ok():
    if not DB.is_file():
        return False
    try:
        with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
            ids = db.execute("SELECT id FROM build").fetchall()
            return len(ids) == 848 and all((LOCAL / "builds" / (i + ".xml")).is_file() for i, in ids)
    except sqlite3.Error:
        return False


def check(args):
    mode, ladder = installation()
    checks = {
        f"Python {sys.version.split()[0]} and SQLite FTS5": True,
        "Git": bool(shutil.which("git")),
        "PoB": revision(POB) == POB_REV and (POB / "src/HeadlessWrapper.lua").is_file(),
        "entities SHA-256 " + SHA: snapshot_ok(ENTITIES),
        "database": database_ok(DB, ladder),
        "environment": mode is not None and all((LOCAL / f).is_file() for f in ("env.sh", "env.ps1", "runtime.txt")),
        "ladder": not args.no_ladder and ladder and revision(CORPUS) == CORPUS_REV and builds_ok(),
        "calculator": not args.no_calculator and probe(mode),
    }
    missing = False
    for name, ok in checks.items():
        skip = (name == "calculator" and args.no_calculator) or (name == "ladder" and args.no_ladder)
        status = "skipped" if skip else "OK" if ok else "missing or broken"
        if name == "calculator" and ok:
            status += f" ({mode})"
        print(name, status)
        missing |= not (skip or ok)
    return int(missing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pob-source", default="https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git")
    parser.add_argument("--corpus-source", default="https://github.com/pobredux/corpus-public.git")
    parser.add_argument("--no-ladder", action="store_true", help="omit reference builds")
    parser.add_argument("--no-calculator", action="store_true", help="omit LuaJIT and containers")
    parser.add_argument("--check", action="store_true", help="report readiness without installing anything")
    args = parser.parse_args()
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE VIRTUAL TABLE test USING fts5(text)")
    except sqlite3.Error as exc:
        raise RuntimeError("Install Python with SQLite FTS5 support") from exc
    if args.check:
        return check(args)
    if not shutil.which("git"):
        raise RuntimeError("Install Git and try again.")
    LOCAL.mkdir(exist_ok=True)
    checkout(POB, args.pob_source, POB_REV, ["/src/**/*.lua", "/src/TreeData/1_0/tree.json", "/runtime/lua/"])
    snapshot()
    if not args.no_ladder:
        checkout(CORPUS, args.corpus_source, CORPUS_REV, [f"/{LEAGUE}/{s}/" for s in SNAPS])
    database(not args.no_ladder)
    mode = "off" if args.no_calculator else calculator()
    environment(mode, not args.no_ladder)
    print(f"Scout ready. Calculator {mode}. Run python3 setup_scout.py --check for details.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ERRORS as error:
        sys.exit(f"Scout setup failed ({error}). Fix the problem and run the same command again.")
