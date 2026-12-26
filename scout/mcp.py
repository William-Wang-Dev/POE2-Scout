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
from functools import cached_property
from pathlib import Path

from scout.database import data_paths, open_database, reference_builds
from scout.search import rank_for_skill
from scout.support import quote_is_verbatim
from scout.power import LABEL, Power, cached_catalog, xml_path
from scout.weapons import overview
from scout.loopholes import find_loopholes

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SAMPLE = ("PoB Redux capped sample of up to 16 characters per ascendancy per snapshot. "
          "Counts are not league-wide popularity. Squire gear may be missing.")

STRING = {"type": "string", "minLength": 1}
NAME = {"name": {**STRING, "description": "Exact piece name or uid"}}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 120, "default": 60}


def tool(name, description, properties, *required):
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "properties": properties, "required": list(required),
        "additionalProperties": False,
    }}


STRINGS = {"type": "array", "items": STRING}
OBJECTS = {"type": "array", "items": {"type": "object"}}
SWAPS = {"type": "array", "items": {"type": "object", "additionalProperties": False,
         "properties": {"remove": STRING, "add": STRING, "slot": STRING, "on": {"oneOf": [STRING, {"type": "integer", "minimum": 1}]},
                        "rare": {"type": "object", "properties": {"type": STRING}, "required": ["type"],
                                 "additionalProperties": False}, "clear": {"type": "boolean"},
                        "weapon_set": {"type": "integer", "minimum": 1, "maximum": 3},
                        "supports": STRINGS, "level": {"type": "integer"}}}}
TOGGLES = {"type": "array", "items": {"oneOf": [STRING, {"type": "object",
           "properties": {"name": STRING, "value": {}}, "required": ["name"]}]}}
POWER_TOOLS = ("inspect", "measure", "dream", "fill")
WEAPON_SET = {"type": "integer", "minimum": 1, "maximum": 3}
BUILD_SKILL = {"build": STRING, "skill": STRING}
SCENARIO = {**BUILD_SKILL, "swaps": SWAPS, "stat_set": STRING, "weapon_set": WEAPON_SET}

TOOLS = [
    tool("search", "Find pieces by text, by skill and ascendancy, or in the loopholes or weapons view.",
         {"query": STRING, "kind": STRING, "limit": {**LIMIT, "maximum": 500},
          "for_skill": STRING, "ascendancy": STRING, "weapon": STRING, "class": STRING,
          "view": {"type": "string", "enum": ["loopholes", "weapons"]},
          "attack_only": {"type": "boolean"}, "all": {"type": "boolean"}}),
    tool("get", "Read game text, types, stats and available PoB gem details, with a separate sample count.",
         NAME, "name"),
    tool("inspect", "Read a build's slots, sets, skills and PoB stats, or list sampled builds without a build ID.",
         {**BUILD_SKILL, "ascendancy": STRING, "limit": {**LIMIT, "default": 10}}),
    tool("measure", "Measure a PoB scenario and check its swaps and quotes. Use query to find PoB toggles.",
         {**SCENARIO, "normalize": STRINGS, "toggles": TOGGLES, "query": STRING, "quotes": OBJECTS}),
    tool("dream", "Compare a PoB floor with a tested condition ceiling for one stat set. Find quoted suppliers and weak hit layers.",
         SCENARIO, "build", "skill"),
    tool("fill", "Refill unlocked supports or a passive branch using PoB. Replay returned support swaps in measure.",
         {**BUILD_SKILL, "stat_set": STRING, "locked": STRINGS, "swaps": SWAPS,
          "what": {**STRING, "enum": ["supports", "passives"]},
          "budget": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100}}, "build", "what"),
]
SCHEMAS = {t["name"]: t["inputSchema"] for t in TOOLS}


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def validate(name, args):
    if not isinstance(name, str) or name not in SCHEMAS:
        raise ValueError(f"Unknown command {name!r}. Commands: " + ", ".join(SCHEMAS))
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
    def __init__(self, path=None, no_ladder=False, characters=None):
        self.path, self.entities_path = data_paths(path)
        self.no_ladder = no_ladder
        self.characters = characters or os.getenv("SCOUT_CHARACTERS")

    @cached_property
    def database(self):
        return open_database(self.path, self.no_ladder, self.entities_path)

    @property
    def db(self):
        return self.database[0]

    @cached_property
    def entities(self):
        return [json.loads(raw) for raw, in self.db.execute("SELECT raw FROM entity")]

    def search(self, query=None, kind=None, limit=None, for_skill=None, ascendancy=None,
               weapon=None, view=None, attack_only=None, **options):
        cls, include_all = options.get("class"), options.get("all")
        if view == "loopholes":
            if kind or for_skill:
                raise ValueError("Use query, weapon, class or ascendancy to filter loopholes.")
            return find_loopholes(self.entities, weapon=weapon, cls=cls, ascendancy=ascendancy,
                                  query=query, attack_only=True if attack_only is None else attack_only,
                                  include_all=bool(include_all), limit=limit or 300)
        if view == "weapons":
            if not ascendancy or any(v is not None for v in (query, kind, for_skill, weapon, limit, attack_only, cls, include_all)):
                raise ValueError("The weapons view takes ascendancy only.")
            return self._weapon_overview(ascendancy)
        if options or attack_only is not None:
            raise ValueError("Use view=loopholes with class, all or attack_only.")
        if weapon and not for_skill:
            raise ValueError("Use weapon with for_skill or view=loopholes.")
        limit = 20 if limit is None else limit
        if limit > 120:
            raise ValueError("Text and skill searches return at most 120 pieces.")
        if for_skill:
            if not ascendancy:
                raise ValueError("Provide ascendancy with for_skill.")
            ranked = rank_for_skill(self.entities, for_skill, ascendancy, limit, weapon)
            matches = None if query is None else {r["uid"] for r in self._text_search(query, kind, -1)}
            return [dict(uid=e["uid"], name=e["name"], kind=e["kind"],
                         snippet=next(iter(e["text"]), ""))
                    for e in ranked if (matches is None or e["uid"] in matches)
                    and (not kind or kind.casefold() in (e["kind"].casefold(), e["kind"].split(":")[0].casefold()))]
        if not query or ascendancy:
            raise ValueError("Provide query, or use for_skill with ascendancy.")
        return self._text_search(query, kind, limit)

    def _text_search(self, query, kind, limit):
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
        if not self.no_ladder and self.database[1]:
            entity["usage_count"] = self.db.execute(
                "SELECT count(*) FROM build_piece WHERE uid=?", (entity["uid"],)
            ).fetchone()[0]
        return entity

    @cached_property
    def power(self):
        return Power(self)

    def _weapon_overview(self, ascendancy):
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
        return overview(self.entities, catalog, asc, paths, SAMPLE if paths else None)

    def inspect(self, build=None, ascendancy=None, skill=None, limit=None):
        if build:
            if any(value is not None for value in (ascendancy, skill, limit)):
                raise ValueError("Use build alone for character inspection.")
            return self.power.inspect(build)
        if not self.database[1]:
            return {"builds": []}
        return dict(label=LABEL, mode="exported", caveat=SAMPLE,
                    builds=reference_builds(self.db, ascendancy, skill, limit or 10))

    def measure(self, build=None, query=None, quotes=None, **args):
        if query is not None:
            if build or quotes is not None or args:
                raise ValueError("Use query alone to find PoB toggles.")
            return self.power.toggles(query)
        if not build and (args or quotes is None):
            raise ValueError("Provide build to measure swaps or toggles, or quotes to check game text.")
        for row in quotes or ():
            if (not isinstance(row, dict) or set(row) != {"uid", "quote"}
                    or not isinstance(row["uid"], str) or not isinstance(row["quote"], str)):
                raise ValueError("Use {uid, quote} objects.")
            entity = self.lookup(row["uid"])
            if entity["uid"] != row["uid"] or not quote_is_verbatim(entity, row["quote"]):
                raise ValueError(f"Quote is missing from snapshot text for {row['uid']!r}.")
        result = self.power.measure(build, **args) if build else {}
        if quotes is not None:
            result["quotes"] = quotes
        return result

    def dream(self, **args):
        from scout.dream import dream

        return dream(self, **args)

    def fill(self, **args):
        return self.power.fill(**args)

    def close(self):
        try:
            if "power" in self.__dict__:
                self.power.close()
        finally:
            if "database" in self.__dict__:
                self.db.close()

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
    parser.add_argument("--db", type=Path, help="Local scout.db path")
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
