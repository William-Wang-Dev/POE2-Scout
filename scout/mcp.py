"""poe2-scout tools and newline-delimited JSON-RPC over stdio."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
from contextlib import closing
import difflib
import json
import os
import re
import tempfile
from functools import cached_property, lru_cache
from pathlib import Path

from scout.check import check_cards
from scout.database import DEFAULT_DB, ROOT, open_database, reference_builds, select
from scout.pack import build_pack
from scout.render import render
from scout.power import LABEL, Power, cached_catalog, xml_path
from scout.weapons import overview
from scout.evidence import linked_cycle
from scout.loopholes import find_loopholes

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SAMPLE = ("PoB Redux capped sample of up to 16 characters per ascendancy per snapshot. "
          "Counts are not league-wide popularity. Squire gear may be missing.")

STRING = {"type": "string", "minLength": 1}
NAME = {"name": {**STRING, "description": "Exact piece name or uid"}}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 120, "default": 60}
TARGET = {"seed": STRING, "ascendancy": STRING, "limit": LIMIT, "weapon": STRING}
CARDS = {**TARGET, "cards": {"type": "array", "items": {"type": "object"}}}


def tool(name, description, properties, *required):
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "properties": properties, "required": list(required),
        "additionalProperties": False,
    }}


STRINGS = {"type": "array", "items": STRING}
OBJECTS = {"type": "array", "items": {"type": "object"}}
SWAPS = {"type": "array", "items": {"type": "object", "additionalProperties": False,
         "properties": {"remove": STRING, "add": STRING, "slot": STRING, "on": STRING,
                        "rare": {"type": "object", "properties": {"type": STRING}, "required": ["type"],
                                 "additionalProperties": False}, "clear": {"type": "boolean"},
                        "weapon_set": {"type": "integer", "minimum": 1, "maximum": 3},
                        "supports": STRINGS, "level": {"type": "integer"}}}}
TOGGLES = {"type": "array", "items": {"oneOf": [STRING, {"type": "object",
           "properties": {"name": STRING, "value": {}}, "required": ["name"]}]}}
POWER_TOOLS = ("builds", "inspect", "measure", "dream", "toggles", "fill", "cycle", "plan")


TOOLS = [
    tool("builds", "List reference builds with exported PoB DPS and EHP. Filter by exact main skill.",
         {"ascendancy": STRING, "skill": STRING, "limit": {**LIMIT, "default": 10}}),
    tool("weapons", "Compare weapon types, active gems, passive text, class requirements and sample counts.",
         {"ascendancy": STRING}, "ascendancy"),
    tool("inspect", "Read equipped slots, active set, skills, notables and strict PoB character stats.",
         {"build": STRING}, "build"),
    tool("measure", "Strict PoB before/after. Swap names or uids. Use slot for equipment or the supported skill, "
         "supports for links including a meta gem's socketed skill. Select skill and optional stat_set "
         "for the after result. Inspect damage, not_modelled and point costs. Use rare.type for a weapon type, base or current. Returns evidence_id.",
         {"build": STRING, "swaps": SWAPS, "normalize": STRINGS, "skill": STRING, "stat_set": STRING, "toggles": TOGGLES,
          "weapon_set": {"type": "integer", "minimum": 1, "maximum": 3}}, "build"),
    tool("dream", "Compare a strict PoB floor and tested condition ceiling. Find quoted suppliers and weak hit layers.",
         {"build": STRING, "skill": STRING, "stat_set": STRING, "swaps": SWAPS,
          "weapon_set": {"type": "integer", "minimum": 1, "maximum": 3}}, "build", "skill"),
    tool("toggles", "Find PoB conditions by name or label. Use names or name=count in measure.",
         {"query": STRING}, "query"),
    tool("fill", "Refill unlocked supports or a passive branch after swaps. Select the new skill. Replay returned support swaps in measure.",
         {"build": STRING, "locked": STRINGS, "swaps": SWAPS, "skill": STRING, "what": {**STRING, "enum": ["supports", "passives"]},
          "budget": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100}}, "build", "what"),
    tool("cycle", "Estimate cycle uptime, bottlenecks, break-even and verdict from timed resource steps. Pass measure_id for linked evidence.",
         {"measure_id": STRING, "steps": OBJECTS, "resources": {"type": "object"}, "payoff": {"type": "object"},
          "setup_dps": {"type": "number"}, "best_alternative_dps": {"type": "number"},
          "ranges": {"type": "object"}, "assumed": STRINGS}, "steps", "payoff", "setup_dps", "best_alternative_dps"),
    tool("plan", "Price actor actions in a boss fight. Return fractional upper bound U, chronological replay J, "
         "stock and cooldown bottlenecks, and unread claims absent/present. See examples/ for quote and stock fields.",
         {"build": STRING, "swaps": SWAPS, "normalize": STRINGS,
          "fight_seconds": {"type": "array", "items": {"type": "number"}}, "stocks": OBJECTS,
          "actions": OBJECTS, "swap_seconds": {"description": "Seconds or a low/likely/high assumption"},
          "start_set": {"type": "integer", "minimum": 1, "maximum": 3},
          "quotes": {"type": "object"}, "assumptions": {"type": "object"}, "unread_claims": OBJECTS},
         "build", "fight_seconds", "actions"),
    tool("search", "Find pieces matching all words in game text or names. Filter by kind or family.",
         {"query": STRING, "kind": STRING, "limit": {**LIMIT, "default": 20}}, "query"),
    tool("get", "Read game text, types and stats. With PoB, gem includes level and quality variants. "
         "Quote verbatim from snapshot text, lines, types or stats.",
         NAME, "name"),
    tool("links", "Find quoted chains touching a piece by using it as the pack seed for an ascendancy.",
         {**NAME, "ascendancy": STRING, "limit": LIMIT, "weapon": STRING}, "name", "ascendancy"),
    tool("pack", "Retrieve compact game evidence and candidate chains for a seed skill and ascendancy.",
         TARGET, "seed", "ascendancy"),
    tool("check", "Check cards against the same seed, ascendancy and pack limit. See AGENTS.md for card fields.",
         CARDS, "seed", "ascendancy", "cards"),
    tool("render", "Write checked cards to out/. Requires linked evidence unless allow_unmeasured is true.",
         {**CARDS, "allow_unmeasured": {"type": "boolean"}}, "seed", "ascendancy", "cards"),
    tool("usage", "Count sampled ladder builds using a piece, grouped by ascendancy and main skill.",
         NAME, "name"),
    tool("sql", "Run one bounded read-only SELECT on entity, fact, search and any enabled ladder tables.",
         {"query": STRING}, "query"),
]
CLI_TOOLS = [
    tool("loopholes", "List filtered rule-breaking lines. Blind flags mark unmapped gem stats or unread ModCache lines.",
         {"weapon": STRING, "class": STRING, "ascendancy": STRING, "query": STRING,
          "attack_only": {"type": "boolean", "default": True},
          "all": {"type": "boolean", "default": False},
          "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 300}}),
]
SCHEMAS = {t["name"]: t["inputSchema"] for t in (*TOOLS, *CLI_TOOLS)}


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def validate(name, args):
    if not isinstance(name, str) or name not in SCHEMAS:
        raise ValueError(f"Unknown tool {name!r}.")
    if not isinstance(args, dict):
        raise ValueError("Tool arguments must be a JSON object.")
    schema = SCHEMAS[name]
    for key in schema["required"]:
        if key not in args:
            raise ValueError(f"Missing argument {key!r}.")
    for key, value in args.items():
        spec = schema["properties"].get(key)
        if not spec:
            raise ValueError(f"Unexpected argument {key!r}.")
        if spec.get("type") == "string" and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{key} must be a non-empty string.")
        if spec.get("type") == "integer" and (
            type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]
        ):
            raise ValueError(f"{key} must be an integer from {spec['minimum']} to {spec['maximum']}.")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"{key} must be one of {spec['enum']}.")
        if spec.get("type") == "boolean" and type(value) is not bool:
            raise ValueError(f"{key} must be a boolean.")
        if spec.get("type") == "array":
            types = {"object": dict, "string": str, "number": (int, float)}
            expected = types.get(spec["items"].get("type"), (str, dict))
            if not isinstance(value, list) or not all(isinstance(item, expected) for item in value):
                raise ValueError(f"Invalid array for {key}.")


class Scout:
    def __init__(self, path=DEFAULT_DB, no_ladder=False, characters=None):
        self.path = path
        self.no_ladder = no_ladder
        self.characters = characters or os.getenv("SCOUT_CHARACTERS")

    @cached_property
    def database(self):
        return open_database(self.path, self.no_ladder)

    @property
    def db(self):
        return self.database[0]

    @cached_property
    def entities(self):
        return [json.loads(raw) for raw, in self.db.execute("SELECT raw FROM entity")]

    def search(self, query, kind=None, limit=20):
        words = re.findall(r"\w+", query)
        if not words or len(words) > 64:
            raise ValueError("Search for 1 to 64 words.")
        # Each token is a literal, even if the user typed an FTS operator.
        match = " ".join(f'"{word}"' for word in words)
        rows = self.db.execute("""
            SELECT e.uid, e.kind, e.name, snippet(search, -1, '', '', '…', 18)
            FROM search JOIN entity e ON search.uid = e.uid
            WHERE search MATCH ? AND (? IS NULL OR e.kind = ? COLLATE NOCASE
                OR substr(e.kind, 1, instr(e.kind, ':') - 1) = ? COLLATE NOCASE)
            ORDER BY bm25(search, 0, 5, 1), e.uid LIMIT ?
        """, (match, kind, kind, kind, limit))
        return [dict(uid=u, kind=k, name=n, snippet=s) for u, k, n, s in rows]

    def lookup(self, name):
        # A few generated Command and Spectre uids end with a space.
        rows = self.db.execute("""
            SELECT uid, raw FROM entity WHERE uid IN (?, ?) OR name = ? COLLATE NOCASE
            ORDER BY uid
        """, (name, name.strip(), name.strip())).fetchall()
        if not rows:
            names = {n.casefold(): n for n, in self.db.execute("SELECT name FROM entity")}
            close = difflib.get_close_matches(name.casefold(), names, n=5, cutoff=0.4)
            hint = ", ".join(names[n] for n in close) or "try search"
            raise ValueError(f"Unknown piece {name!r}. Suggestions: {hint}.")
        if len(rows) > 1:
            raise ValueError("Ambiguous name. Use a uid: " + ", ".join(u for u, _ in rows))
        return json.loads(rows[0][1])

    def get(self, name):
        entity = self.lookup(name)
        if (entity.get("id") and os.getenv("POB_DIR")
                and (os.getenv("POB_LUAJIT") or os.getenv("POB_RUNTIME") in ("podman", "docker"))):
            gem = self.power.gems.get(entity["id"])
            if gem:
                entity["gem"] = gem
        return entity

    @lru_cache(maxsize=1)
    def _pack(self, seed, ascendancy, limit, weapon=None):
        return build_pack(self.entities, seed, ascendancy, limit, weapon)

    def links(self, name, ascendancy, limit=60, weapon=None):
        uid = self.lookup(name)["uid"]
        pack = self._pack(uid, ascendancy, limit, weapon)
        return [chain for chain in pack["chains"] if uid in chain["nodes"]]

    def pack(self, seed, ascendancy, limit=60, weapon=None):
        pack = self._pack(seed, ascendancy, limit, weapon)
        # Keep whole quoted edges. Use get for internal IDs and detailed stat data.
        fields = ("uid", "kind", "name", "text", "lines", "types", "weapons", "requires", "excludes")
        return {
            **pack,
            "entities": [{k: e[k] for k in fields if e.get(k)} for e in pack["entities"]],
            "chains": [{"edges": c["edges"], "score": c["score"]} for c in pack["chains"]],
        }

    def check(self, seed, ascendancy, cards, limit=60, weapon=None):
        return check_cards(cards, self._pack(seed, ascendancy, limit, weapon))

    def render(self, seed, ascendancy, cards, limit=60, weapon=None, allow_unmeasured=False):
        pack = self._pack(seed, ascendancy, limit, weapon)
        html = render(pack, check_cards(cards, pack), allow_unmeasured=allow_unmeasured)
        out = ROOT / "out"
        out.mkdir(exist_ok=True)
        if out.is_symlink():
            raise ValueError("out/ must not be a symlink.")
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=out,
                                         prefix="scout-", suffix=".html", delete=False) as f:
            f.write(html)
        return f.name

    def usage(self, name):
        if self.no_ladder:
            raise ValueError("Ladder access is disabled by --no-ladder.")
        if not self.database[1]:
            raise ValueError("Ladder data is not installed. See DATA.md.")
        uid = self.lookup(name)["uid"]
        rows = self.db.execute("""
            SELECT b.ascendancy, b.main_skill, count(*)
            FROM build_piece p JOIN build b ON b.id = p.build_id WHERE p.uid = ?
            GROUP BY b.ascendancy, b.main_skill ORDER BY 3 DESC, 1, 2
        """, (uid,))
        groups = [dict(ascendancy=a, main_skill=s, builds=n) for a, s, n in rows]
        return {"uid": uid, "builds": sum(g["builds"] for g in groups),
                "groups": groups, "caveat": SAMPLE}

    @cached_property
    def power(self):
        return Power(self)

    def builds(self, ascendancy=None, skill=None, limit=10):
        if self.no_ladder:
            raise ValueError("Ladder access is disabled by --no-ladder.")
        if not self.database[1]:
            raise ValueError("Ladder data is not installed. See DATA.md.")
        return dict(label=LABEL, mode="exported", caveat=SAMPLE,
                    builds=reference_builds(self.db, ascendancy, skill, limit))

    def weapons(self, ascendancy):
        catalog = cached_catalog("weapons")
        asc = next((a for a in catalog["classes"] if a.casefold() == ascendancy.strip().casefold()), None)
        if not asc:
            raise ValueError(f"Unknown PoB ascendancy {ascendancy!r}.")
        paths = []
        if not self.no_ladder and self.database[1] and os.getenv("SCOUT_BUILDS"):
            for (name,) in self.db.execute("SELECT id FROM build WHERE ascendancy=?", (asc,)):
                try:
                    paths.append(xml_path(Path(os.environ["SCOUT_BUILDS"]), name))
                except ValueError:
                    paths.append(None)
        return overview(self.entities, catalog, asc, paths, SAMPLE)

    def inspect(self, build):
        return self.power.inspect(build)

    def measure(self, **args):
        return self.power.measure(**args)

    def dream(self, **args):
        from scout.dream import dream

        return dream(self, **args)

    def toggles(self, query):
        return self.power.toggles(query)

    def fill(self, **args):
        return self.power.fill(**args)

    def cycle(self, **spec):
        try:
            from scout.cycle import cycle
        except ModuleNotFoundError as exc:
            if exc.name != "scout.cycle":
                raise
            raise ValueError("cycle is unavailable. Install scout/cycle.py.") from exc
        if "measure_id" in spec:
            key = spec.pop("measure_id")
            return linked_cycle(cycle, spec, key)
        return {**cycle(spec), "label": LABEL}

    def plan(self, **spec):
        from scout.plan import plan

        return plan(self, spec)

    def close(self):
        try:
            if "power" in self.__dict__:
                self.power.close()
        finally:
            if "database" in self.__dict__:
                self.db.close()

    def sql(self, query):
        return select(self.db, query)

    def loopholes(self, weapon=None, ascendancy=None, query=None, attack_only=True, limit=300, **kwargs):
        cls = kwargs.pop("class", None)
        include_all = kwargs.pop("all", False)
        if kwargs:
            raise ValueError(f"Unexpected argument {next(iter(kwargs))!r}.")
        return find_loopholes(self.entities, weapon=weapon, cls=cls, ascendancy=ascendancy,
                              query=query, attack_only=attack_only, include_all=include_all, limit=limit)

    def call(self, name, args):
        try:
            validate(name, args)
            value = getattr(self, name)(**args)
            text = value if isinstance(value, str) else encode(value)
            failed = False
        except Exception as exc:
            text = str(exc) or type(exc).__name__
            if name in POWER_TOOLS:
                text += f" ({LABEL})"
            failed = True
        return {"content": [{"type": "text", "text": text}], "isError": failed}


def error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def dispatch(scout, msg):
    if (not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0"
            or not isinstance(msg.get("method"), str)):
        return error(None, -32600, "Invalid Request")
    if "id" not in msg:
        return None
    request_id, method = msg["id"], msg["method"]
    params = msg.get("params", {})
    if not isinstance(params, dict):
        return error(request_id, -32602, "Expected object parameters")
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {
            "protocolVersion": version if version in VERSIONS else VERSIONS[0],
            "serverInfo": {"name": "poe2-scout", "version": "1.0.0"},
            "capabilities": {"tools": {}},
            "instructions": "Read AGENTS.md. Quote game text verbatim and label every idea untested.",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        result = scout.call(params.get("name"), params.get("arguments", {}))
    else:
        return error(request_id, -32601, "Method not found")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def add_options(parser):
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Local scout.db path")
    parser.add_argument("--no-ladder", action="store_true", help="Disable all ladder access")
    parser.add_argument("--characters", type=Path, help="Local XML directory or sibling JSON manifest (or SCOUT_CHARACTERS)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    args = parser.parse_args()
    with closing(Scout(args.db, args.no_ladder, args.characters)) as scout:
        serve(scout)


def serve(scout):
    for line in sys.stdin.buffer:
        try:
            msg = json.loads(line)
            reply = dispatch(scout, msg)
            if reply is None:
                continue
            output = json.dumps(reply, allow_nan=False)
        except (ValueError, RecursionError):
            output = json.dumps(error(None, -32700, "Parse error"))
        sys.stdout.write(output + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
