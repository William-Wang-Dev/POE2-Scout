"""Strict, independent PoB scenarios for one synchronous Scout server."""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
from dataclasses import replace
from functools import cached_property
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile

from scout.database import ROOT
from scout.fill import Space, reachable, refund, remaining, removal, search_supports, search_tree
from scout.support import entity_text
from scout.weapons import SLOTS, allocated_weapon_passives, compatible, standard
from tools.pobcalc import Entities, METRICS, Runtime, SCRIPT
from tools.pobcalc.worker import worker

LABEL = "calculator, not in-game"
FIELDS = (*METRICS, "speed")


def setting(name):
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Set {name} to use the PoB calculator.")
    return value


def runtime():
    directory = Path(setting("POB_DIR"))
    if not (directory / "src/HeadlessWrapper.lua").is_file():
        raise ValueError("POB_DIR must point to a PathOfBuilding-PoE2 checkout.")
    mode = os.getenv("POB_RUNTIME", "native")
    if mode not in ("native", "podman", "docker"):
        raise ValueError("POB_RUNTIME must be native, docker or podman.")
    lua = setting("POB_LUAJIT") if mode == "native" else ""
    if not shutil.which(lua or mode):
        raise ValueError("Check POB_LUAJIT." if lua else f"{mode} is not installed.")
    return Runtime(directory, lua, mode)


def cached_catalog(kind):
    """Reuse static PoB output across invocations, including dirty checkout edits."""
    runner = runtime()
    src = runner.directory.resolve() / "src"
    inputs = [SCRIPT, SCRIPT.with_name("power.lua"), src / "Modules/ConfigOptions.lua"]
    if kind == "weapons":
        inputs.append(SCRIPT.with_name("weapons.lua"))
        inputs.extend(sorted((src / "TreeData").glob("*/tree.lua")))
    if kind in ("gems", "weapons", "socketable"):
        inputs += [src / "Modules" / name for name in ("CalcTools.lua", "StatDescriber.lua", "Data.lua")]
        inputs.extend(sorted((src / "Data").rglob("*.lua")))
    fingerprint = hashlib.sha256()
    for path in inputs:
        stat = path.stat()
        fingerprint.update(f"{path}:{stat.st_mtime_ns}:{stat.st_size}".encode())
    out = ROOT / "out"
    cache = out / f"{kind}-{fingerprint.hexdigest()[:20]}.json"
    if out.is_symlink():
        raise ValueError("out/ must not be a symlink.")
    try:
        value = json.loads(cache.read_text(encoding="utf8"))
        if isinstance(value, list if kind == "options" else dict):
            return value
    except (OSError, ValueError):
        pass
    value = runner.run(**{kind: True})
    try:
        out.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=out, delete=False, encoding="utf8") as f:
            json.dump(value, f, ensure_ascii=False, separators=(",", ":"))
        Path(f.name).replace(cache)
    except OSError:
        pass  # The calculator also works in a read-only workspace.
    return value


def xml_path(directory, build, source="SCOUT_BUILDS"):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", build):
        raise ValueError("Invalid build ID.")
    path = directory / (build + ".xml")
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"No {build}.xml in {source}.")
    return path


def character_source(path):
    """A manifest lists allowed XML basenames in its same-named sibling directory."""
    path = Path(path)
    if path.suffix == ".json" and path.is_file():
        return path.with_suffix(""), json.loads(path.read_text(encoding="utf-8"))
    return path, None


def conditions(options, requested):
    by_name = {opt["name"].casefold(): opt for opt in options}
    values = {}
    for entry in requested:
        if isinstance(entry, str):
            name, _, value = entry.partition("=")
        elif isinstance(entry, dict) and set(entry) <= {"name", "value"}:
            name, value = entry.get("name"), entry.get("value", "")
        else:
            raise ValueError("Use a toggle name, name=count or {name, value}.")
        opt = by_name.get(str(name).strip().casefold())
        if not opt:
            raise ValueError(f"Unknown condition {name!r}. Find names with measure and query.")
        key = opt["name"]
        if key in values:
            raise ValueError(f"Duplicate toggle {key}.")
        if opt["type"] == "check":
            if value is not True and value not in ("", "true"):
                raise ValueError(f"Use {key} alone to switch it on.")
            values[key] = True
        elif opt["type"] == "list":
            if value not in opt["choices"]:
                raise ValueError(f"{key} must be one of {', '.join(opt['choices'])}.")
            values[key] = value
        else:
            try:
                number = float(1 if value == "" else value)
            except (TypeError, ValueError):
                raise ValueError(f"Expected a number for {key}.") from None
            if (isinstance(value, bool) or not 0 <= number <= 1000000
                    or opt["type"] != "float" and not number.is_integer()
                    or opt["type"] == "count" and not number):
                raise ValueError(f"Invalid {opt['type']} for {key}.")
            values[key] = int(number) if number.is_integer() else number
    return values


def skill_price(row):
    action = row.get("action", {})
    return (row.get("dps"), row.get("damage", {}).get("average_hit"), row.get("speed"),
            *(action.get(k) for k in ("seconds", "cooldown", "followup_speed", "previous_hit_more",
                                      "burst_hits", "cost", "per_second")))


DRAWBACK = re.compile(r"\b(cannot|can't|less|no longer|reduced|lose|loses|only|instead|"
                      r"unable|never|prevent\w*|sacrifice\w*|does not|do not|deal no|"
                      r"consume\w*|remov\w*|penalty|costs?)\b", re.I)


HARD = re.compile(r"(?<!skills which )(can only be used (?:after|while|if|when)|cannot be used until|"
                  r"only takes effect if|gain an? [\w ]*requirement)", re.I)
TRADE = re.compile(r"area to be smaller|unable to inflict|cannot inflict|move slower|cost more|"
                   r"cost(?:s|ing)? (?:significantly |much )more", re.I)


EXTRA = re.compile(r"\b(?:cannot (?:gain|recover|regenerate|leech|block|evade|use|deal)|"
                   r"no (?:life|mana|energy shield) regeneration|lose (?:\d+%? (?:of |life|mana)|all )|"
                   r"you take \d+% of damage from blocked hits|deal no|you have no elemental resistances)\b", re.I)

def catches(entities):
    return sorted({line for e in entities for line in entity_text(e)
                   if any(pattern.search(line) for pattern in (DRAWBACK, HARD, TRADE, EXTRA))})


SKILL_NEED = re.compile(r"^(?:this skill )?(?:(?:can only be used|cannot be used|can be used only)\s+"
                        r"(?:after|while|if|when|until)\b|requires? .+ to use(?: this skill)?[.!]?$)")
TIMING_NEED = re.compile(r"\bperfect(?:ly)? tim\w*\b")
PART_GATE = re.compile(r"\b(?:if|when|while|after|unless)\b")
PART_ACTIVATION = re.compile(r"\b(?:caus|creat|fir|spray|form|launch|trigger|summon|releas|produc|explod|detonat|perform)"
                             r"(?:e[sd]?|s|ed|ing)\b")
PART_SUBJECT = re.compile(r"^\s+(?:occurs?|triggers?|requires?|is (?:only )?(?:created|fired|released|triggered)|"
                          r"can only be)\b")


def stat_set_conditions(entity, stat_set, timed_stage=0):
    """Quote use restrictions and conditions tied to the part that they produce."""
    label = (stat_set or "").casefold()
    aliases = [re.escape(label)] if label else []
    if label.endswith("explosion") or label.endswith("blast"):
        aliases.append(r"explod(?:e[sd]?|ing)|detonat(?:e[sd]?|ing)|explosion|blast")
    resource = None
    if label.endswith("-infused"):
        resource = re.escape(label.removesuffix("-infused")) + r" infusion"
    elif label.endswith("-charged"):
        resource = re.escape(label.removesuffix("-charged")) + r" charges?"
    part = re.compile(r"\b(?:" + "|".join(aliases) + r")\b") if aliases else None
    quotes = {}
    timing_seen = False
    for line in entity_text(entity):
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", line):
            text = sentence.strip().casefold()
            need = SKILL_NEED.search(text)
            if TIMING_NEED.search(text):
                need = need or (timed_stage and not text.startswith("failing ")
                                and (not timing_seen or part and part.search(text))
                                and PART_ACTIVATION.search(text))
                timing_seen |= bool(need)
            elif timed_stage > 1 and timing_seen and re.match(
                    r"consuming .+? (?:enhances|upgrades|empowers)\b", text):
                need = part and part.search(text)
            elif part:
                payment = re.search(r"\bconsum\w* (.+?) to (.+)", text)
                gate = PART_GATE.search(text)
                if payment:
                    effect = payment[2]
                    need = need or (resource and re.search(r"\b" + resource + r"\b", payment[1]))
                elif gate and gate.start() == 0:
                    _, _, effect = text.partition(",")
                elif gate:
                    effect = re.split(r"\b(?:that|which)\b", text[:gate.start()])[-1]
                else:
                    effect = text if re.search(r"\brequires?\b", text) else ""
                activation = PART_ACTIVATION.search(effect)
                subject = part.search(effect)
                need = need or (subject and (activation and subject.start() >= activation.start()
                                            or PART_SUBJECT.match(effect[subject.end():])))
            if need:
                quotes[sentence.strip()] = None
    return [dict(uid=entity["uid"], quote=quote) for quote in quotes]


def positive(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def utility(row):
    if all(positive(row.get(key)) for key in METRICS):
        return .5 * (math.log(row["dps"]) + math.log(min(row[key] for key in METRICS[1:])))


def report(before, after, pieces, *, mode="strict", **extra):
    warnings = [after["warning"]] if after.get("warning") else []
    if any((after.get("unmet") or {}).values()):
        warnings.append("Unmet attributes or Spirit. Resolve these before using the build.")
    for grant in after.get("missing_grants", []):
        warnings.append(f"CALCULATOR did not recreate granted skill {grant}.")
    for e in pieces:
        for line in e.get("text", []):
            if re.search(r"grants? (?:a |an )?(?:level .*? )?skill|grants? .*? skill$", line, re.I) and not any(
                    name in line for name in after.get("missing_grants", [])):
                warnings.append(f"CALCULATOR may omit a granted skill: {line}")
    values = [r["dps"] for r in (before, after) if r.get("dps") is not None]
    return dict(label=LABEL, mode=mode, before=before, after=after,
                dps_range=[min(values), max(values)] if len(values) == 2 else None,
                legal=after.get("legal", True), unmet=after.get("unmet"),
                unparsed=after.get("unparsed", []), warnings=warnings,
                catches=catches([*pieces, {"text": after.get("lines", [])}]), **extra)


class Session:
    def __init__(self, info, channel):
        self.info = info
        self.channel = channel

    def ask(self, **kwargs):
        row = self.channel(**kwargs)
        if row.get("error"):
            raise ValueError(f"PoB calculation failed: {row['error']}")
        if kwargs.get("scenario"):
            row.setdefault("dps", None)
        return row

    @cached_property
    def inspect_candidates(self):
        return [candidate for index in range(1, self.info["inspect_count"] + 1)
                for candidate in self.ask(inspect_stat_sets=index)["candidates"]]

    @cached_property
    def weapons(self):
        return cached_catalog("weapons")

    def verify(self):
        if self.channel(recheck=True) != self.info["base"]:
            raise RuntimeError("PoB baseline changed. Discarding worker and result.")

    @cached_property
    def scenario_tree(self):
        tree = self.ask(tree=True, scenario_tree=True)
        return {int(i): n for i, n in tree["nodes"].items()}, frozenset(tree["allocated"]), tree["roots"]

    @cached_property
    def tree(self):
        tree = self.ask(tree=True)
        return {int(i): n for i, n in tree["nodes"].items()}, frozenset(tree["allocated"]), tree["roots"]


def passive_path(tree, remove, add):
    nodes, allocated, roots = tree
    if any(i not in nodes or not nodes[i]["edit"] for i in (*remove, *add)):
        raise ValueError("Passive is unavailable or cannot be edited on this tree.")
    # Do not silently route through an unrequested, build-changing keystone.
    nodes = {i: dict(n, edit=False) if n["kind"] == "Keystone" and i not in add and i not in remove else n
             for i, n in nodes.items()}
    if any(nodes[i].get("grants_radius") for i in remove):
        nodes = {i: dict(n, providers=[j for j in n.get("providers", ()) if nodes[j]["kind"] != "Keystone"])
                 for i, n in nodes.items()}
        # Refund allocations that relied on the removed radius grant.
        detached = allocated - reachable(nodes, allocated, roots)
        if any(not nodes[i]["edit"] for i in detached):
            raise ValueError("Refund would strand fixed allocations.")
        remove = set(remove) | detached
    if any(i not in allocated for i in remove):
        raise ValueError("Can only refund allocated passives.")
    cut = refund(nodes, allocated, roots, remove) if remove else frozenset()
    if remove and not cut:
        raise ValueError("Refund would disconnect other passives.")
    kept = allocated - cut
    pool = remaining(nodes, kept, len(nodes), roots)
    # A replacement may share travel with the refunded branch. Do not force
    # a refund and reallocation of those nodes (it would reset attribute choices).
    pool = replace(pool, links={j: tuple(k for k in links if k not in remove)
                                for j, links in pool.links.items()})
    picked = frozenset()
    for i in add:
        if i in picked:
            continue
        if i in kept or i in remove:
            raise ValueError("Passive already allocated.")
        if i not in pool.links:
            raise ValueError("Not a reachable passive.")
        # Intermediate notables are also paid for on a direct requested route.
        route = replace(pool, notables={i}, direct=pool.direct & {i}).paths(picked).get(i)
        if not route:
            raise ValueError("No path without restoring refunded nodes.")
        picked |= route
    return sorted(cut - picked), sorted(picked - cut)


def point_costs(nodes, op, allocated, grant_delta):
    """Travel is charged in the same point pool as its destination."""
    def count(key):
        return sum(bool(nodes[i].get("ascendancy")) for i in op[key])

    spent, refunded = count("add"), count("cut")
    asc = dict(spent=spent, refunded=refunded, needed=max(0, spent-refunded),
               allocated=allocated+spent-refunded)
    spent, refunded = len(op["add"])-spent, len(op["cut"])-refunded
    normal = dict(spent=spent, refunded=refunded, granted_change=grant_delta,
                  needed=max(0, spent-refunded-grant_delta))
    return normal, asc


def scenario():
    return dict(scenario=True, groups=[], gear=[], toggles={}, cut=[], add=[])


COPY_LIMIT = re.compile(
    r"\b(?:only (?:equip|socket|use|have) (?:one|1) (?:copy of )?(?:this|each) (?:skill|gem)"
    r"|(?:only|limited to) (?:one|1) (?:copy of |(?:active )?skill gem of )?(?:this|each) (?:skill|gem|type)"
    r"|cannot (?:equip|socket|use|have) (?:more than (?:one|1)|multiple) cop(?:y|ies) of this (?:skill|gem))\b",
    re.I,
)


class Swaps:
    def __init__(self, session, get, skill):
        self.session, self.get = session, get
        self.info = session.info
        self.op = scenario()
        self.groups = {g["index"]: list(g["gems"]) for g in self.info["groups"]}
        self.dirty = set()
        self.sets = {}
        self.sources = {g["index"] for g in self.info["groups"] if g.get("source")}
        self.pieces, self.remove, self.add = [], [], []
        self.target = self.skill_name(skill) if skill else None
        self.before = self.target
        self.target_index = None
        self.next_index = self.info["groupCount"] + 1

    def skill_name(self, name):
        return self.get(name)["name"] if name.startswith("skill:") else name

    def _matches_skill(self, gems, name):
        key = self.skill_name(name).casefold()
        return any(not g["support"] and key in (g["name"].casefold(), (g.get("id") or "").casefold())
                   for g in gems)

    def group(self, name, prefer_main=False):
        if name is None:
            return self.info["index"]
        if type(name) is int:
            if name in self.groups:
                return name
            raise ValueError(f"No enabled skill group {name}.")
        matches = [i for i, gems in self.groups.items() if self._matches_skill(gems, name)]
        if prefer_main and self.info["index"] in matches:
            return self.info["index"]
        if len(matches) != 1:
            raise ValueError(f"Expected one enabled group for {name!r}, found {len(matches)}. Use its group index.")
        return matches[0]

    def gem(self, entity):
        self.pieces.append(entity)
        return dict(id=entity["id"], name=entity["name"], meta="Meta" in entity.get("types", []),
                    support=entity["kind"].startswith("support:"))

    def edit(self, swap):
        if "rare" in swap or "clear" in swap:
            slot = swap.get("slot")
            if not isinstance(slot, str) or slot not in SLOTS:
                raise ValueError("Expected a weapon slot, e.g. Weapon 1 Swap.")
            if any(g["slot"] == slot for g in self.op["gear"]):
                raise ValueError("Only one replacement per equipment slot.")
            if set(swap) == {"slot", "clear"} and swap["clear"] is True:
                self.op["gear"].append(dict(slot=slot))
                return
            rare = swap.get("rare")
            if (set(swap) != {"slot", "rare"} or not isinstance(rare, dict)
                    or set(rare) != {"type"} or not isinstance(rare["type"], str)):
                raise ValueError("Use slot with rare {type} or clear=true.")
            value = rare["type"]
            if value.casefold() == "current":
                value = next((i["type"] for i in self.info["inspection"]["items"] if i["slot"] == slot), "")
            base = standard(self.session.weapons, value)
            self.op["gear"].append(dict(slot=slot, rare=base["raw"], base=base["base"],
                                        type=base["type"], mods=base["mods"]))
            return
        if set(swap) - {"remove", "add", "slot", "on", "supports", "level", "weapon_set"}:
            raise ValueError("Unexpected swap field.")
        old, new, slot = swap.get("remove"), swap.get("add"), swap.get("slot")
        if not old and not new:
            raise ValueError("Each swap needs remove or add.")
        if not all(isinstance(s, str) and s.strip() for s in (old, new, slot) if s is not None):
            raise ValueError("Use piece names or uids and a string slot.")
        src, dst = old and self.get(old), new and self.get(new)
        kind = (src or dst)["kind"].split(":")[0]
        if dst and dst["kind"].split(":")[0] != kind:
            raise ValueError("Swap pieces of the same kind.")
        on = swap.get("on")
        if "on" in swap and (kind != "support" or not (type(on) is int and on > 0 or isinstance(on, str) and on.strip())):
            raise ValueError("Use on with a skill name, UID or group index for a support swap.")
        if kind != "skill" and {"supports", "level", "weapon_set"}.intersection(swap):
            raise ValueError("Only skill swaps take supports, level or weapon_set.")
        if kind == "unique":
            if src and not slot:
                matches = [k for k, v in self.info["slots"].items() if v == src["name"]]
                if len(matches) == 1:
                    slot, = matches
            if not slot or (src and self.info["slots"].get(slot) != src["name"]):
                raise ValueError("Specify the equipped PoB slot, e.g. Belt or Weapon 1.")
            if any(g["slot"] == slot for g in self.op["gear"]):
                raise ValueError("Only one replacement per equipment slot.")
            self.op["gear"].append(dict(slot=slot, unique=dst and dst["name"]))
            if dst:
                self.pieces.append(dst)
        elif kind in ("notable", "asc", "keystone"):
            for piece in (src, dst):
                if not piece:
                    continue
                if kind == "asc" and piece["kind"] != "asc:" + self.info["inspection"]["ascendancy"]:
                    raise ValueError("Cannot swap a different ascendancy.")
                node = self.session.scenario_tree[0].get(piece["node"])
                if not node or node["name"] != piece["name"] or piece.get("option"):
                    raise ValueError(f"Passive unavailable in this tree: {piece['uid']}")
            if src:
                self.remove.append(src["node"])
            if dst:
                self.add.append(dst["node"])
        elif kind == "support":
            i = self.group(on or slot or self.target)
            members = self.groups[i]
            if type(on) is int and self.target and self._matches_skill(members, self.target):
                self.target_index = i
            if src:
                copies = [g for g in members if g.get("id") == src["id"]]
                found = next((g for g in copies if "index" in g), copies[0] if copies else None)
                if not found:
                    raise ValueError(f"{old} is not on the specified skill.")
                position = members.index(found)
                members.remove(found)
            if dst:
                members.insert(position if src else len(members), self.gem(dst))
            self.dirty.add(i)
        elif kind == "skill":
            self.edit_skill(src, dst, slot, swap)
        else:
            raise ValueError(f"Unsupported swap kind {kind}.")

    def edit_skill(self, src, dst, slot, swap):
        if src or slot:
            i = self.group(slot or src["name"])
            if i in self.sources:
                raise ValueError("Cannot replace a granted skill.")
        else:
            i = self.next_index
            self.next_index += 1
        if "weapon_set" in swap:
            value = swap["weapon_set"]
            if type(value) is not int or value not in (1, 2, 3):
                raise ValueError("Expected weapon_set 1, 2 or 3.")
            self.sets[i] = value
        prev = self.groups.get(i, [])
        pos = len(prev)
        if src:
            pos = next((j for j, g in enumerate(prev) if g.get("id") == src["id"]), -1)
            if pos < 0:
                raise ValueError(f"{src['name']} is not socketed in that group.")
        if pos and not prev[0].get("meta"):
            raise ValueError("Only a meta gem may contain an active skill.")
        gems = prev[:pos] + prev[pos+1:] if pos else []
        if dst:
            gem = self.gem(dst)
            level = swap.get("level", prev[pos]["level"] if src else None)
            if level is not None and (type(level) is not int or not 1 <= level <= 40):
                raise ValueError("Expected gem level 1 to 40.")
            gem["level"] = level
            gems.insert(pos, gem)
            if "supports" in swap:
                if not isinstance(swap["supports"], list) or not all(isinstance(n, str) for n in swap["supports"]):
                    raise ValueError("Expected a list of supports.")
                gems = [g for g in gems if not g["support"]]
                for name in swap["supports"]:
                    member = self.get(name)
                    if not (member["kind"].startswith("support:") or
                            gems[0].get("meta") and member["kind"].startswith("skill:")):
                        raise ValueError(f"{name} is not a support.")
                    gems.append(self.gem(member))
            elif not pos:
                gems.extend(prev[1:])
            if self.target and any(not g["support"] and g["name"].casefold() == self.target.casefold()
                                   for g in gems):
                self.target_index = i
                if not any(g["name"].casefold() == self.target.casefold() for g in prev):
                    self.before = src and src["name"]
            elif not self.target and i == self.info["index"] and src and src["id"] == self.info["gem"]:
                self.target = dst["name"]
                self.target_index = i
        self.groups[i] = gems
        self.dirty.add(i)

    def prepare(self):
        for entity in self.pieces:
            if not entity["kind"].startswith("skill:"):
                continue
            copies = sum(g.get("id") == entity["id"] for gems in self.groups.values() for g in gems)
            if copies > 1:
                quote = next((line for line in entity_text(entity) if COPY_LIMIT.search(line)), None)
                cap = entity.get("max_copies") == 1 or any(
                    stat in {"max_skill_gem_copies=1", "maximum_copies_of_this_gem=1"}
                    for stat in entity.get("stats", ()))
                if quote or cap:
                    raise ValueError(f"Second copy of {entity['uid']}: {quote or 'Gem copy limit is 1.'}")
        for i in sorted(self.dirty):
            gems = self.groups[i]
            if len(gems) > 6:
                raise ValueError("At most five supports per skill.")
            self.op["groups"].append(dict(index=i, gems=gems, weapon_set=self.sets.get(i)))
        # Check hand compatibility against the remaining loadout after removals.
        self.op["gear"].sort(key=lambda g: (bool(g.get("unique") or g.get("rare")), g["slot"]))
        self.op["skill"] = self.target
        self.op["index"] = self.target_index
        if self.add or self.remove:
            if len(self.remove) != len(set(self.remove)) or len(self.add) != len(set(self.add)):
                raise ValueError("Duplicate passive.")
            tree = self.session.scenario_tree
            self.op["cut"], self.op["add"] = passive_path(tree, self.remove, self.add)
            nodes = tree[0]
            self.pieces.extend({"text": nodes[i].get("stats", [])} for i in self.op["add"])
        return self.op


class Power:
    def __init__(self, scout):
        self.scout = scout
        self.sessions = {}
        self.options = None

    def close(self):
        with ExitStack() as stack:
            for context, _ in self.sessions.values():
                stack.callback(context.close)
            self.sessions.clear()

    @cached_property
    def entities(self):
        return Entities(records=self.scout.entities)

    @cached_property
    def catalog(self):
        return {e["id"]: e for e in self.scout.entities if e["kind"].startswith("support:")}

    @contextmanager
    def session(self, build, retain=True, *, allow_zero=False):
        characters = self.scout.characters
        if self.scout.no_ladder and not characters:
            raise ValueError("Ladder access is disabled by --no-ladder.")
        opened = build not in self.sessions
        if opened:
            source = "the character directory" if characters else "SCOUT_BUILDS"
            directory, manifest = character_source(characters) if characters else (Path(setting("SCOUT_BUILDS")), None)
            if manifest is not None and not any(entry["file"] == build + ".xml" for entry in manifest):
                raise ValueError(f"No {build}.xml in the character manifest.")
            xml = xml_path(directory, build, source).read_text(encoding="utf-8")
            context = ExitStack()
            options = {"allow_zero": True} if allow_zero or not retain else {}
            info, channel = context.enter_context(worker(runtime(), xml, build, "strict",
                                                         self.entities, sorted(self.catalog) if retain else None,
                                                         **options))
            self.options = info["options"]
            self.sessions[build] = context, Session(info, channel)
        context, session = self.sessions[build]
        ephemeral = opened and not retain
        try:
            try:
                if retain and not allow_zero and session.info["base"]["dps"] == 0:
                    raise ValueError(f"PoB could not resolve a baseline damage skill for {build}")
                yield session
            except ValueError:
                # A rejected request must also leave a usable, intact worker.
                if not ephemeral:
                    session.verify()
                raise
            if not ephemeral:
                session.verify()
        except (RuntimeError, OSError, KeyboardInterrupt) as exc:
            self.sessions.pop(build)
            context.__exit__(type(exc), exc, exc.__traceback__)
            raise
        finally:
            if ephemeral and self.sessions.pop(build, None):
                context.close()

    @cached_property
    def gems(self):
        return cached_catalog("gems")

    def toggles(self, query):
        if self.options is None:
            self.options = cached_catalog("options")
        words = query.casefold().split()
        return dict(label=LABEL, toggles=[o for o in self.options if all(
            word in (o["name"] + " " + o["label"]).casefold() for word in words)])

    def inspect(self, build):
        with self.session(build, allow_zero=True) as s:
            skills = []
            for group in s.info["groups"]:
                gems = group["gems"]
                skills.append(dict(index=group["index"], weapon_set=group["weapon_set"],
                                   source=group.get("source"),
                                   active=[g for g in gems if not g["support"]],
                                   supports=[g["name"] for g in gems if g["support"]]))
            candidates = []
            for candidate in s.inspect_candidates:
                variants = []
                for variant in candidate["stat_sets"]:
                    requirements = self.part_requirements(variant, variant["stat_set"] != candidate["stat_set"])
                    data = (dict(error=variant["error"]) if "error" in variant
                            else dict(dps=variant["dps"], hit_types=variant["hit_types"]))
                    variants.append(dict(stat_set=variant["stat_set"], **data, **requirements))
                candidates.append(dict(candidate, stat_sets=variants))
            return dict(label=LABEL, mode="strict", build=build, skills=skills,
                        weapon_passives=allocated_weapon_passives(s.scenario_tree),
                        candidates=candidates,
                        strict_skill=s.info["base"]["skill"], **s.info["inspection"])

    def part_requirements(self, row, mention_unknown=False):
        uid = self.entities.by["skill"].get(row.get("target_id"))
        stage = row.get("timed_stage", 0)
        quotes = stat_set_conditions(self.scout.lookup(uid), row.get("stat_set"), stage) if uid else []
        if quotes:
            return dict(conditions=quotes)
        if stage:
            return dict(need="Perfect Timing (PoB stat-set flag).")
        if mention_unknown:
            return dict(need="No stat-set requirement identified in the snapshot.")
        return {}

    def stronger_stat_set(self, row):
        if stronger := row.pop("stronger_stat_set", None):
            return dict(stronger_stat_set=dict(stat_set=stronger["stat_set"], dps=stronger["dps"],
                                              **self.part_requirements(stronger, mention_unknown=True)))
        return {}

    def edits(self, s, skill, swaps):
        edits = Swaps(s, self.scout.lookup, skill)
        for swap in swaps:
            edits.edit(swap)
        edits.prepare()
        return edits

    def measure(self, build, swaps=(), toggles=(), skill=None, stat_set=None, normalize=(),
                weapon_set=None):
        if stat_set and not skill:
            raise ValueError("Specify skill with stat_set.")
        if weapon_set is not None and (type(weapon_set) is not int or weapon_set not in (1, 2, 3)):
            raise ValueError("weapon_set must be 1, 2 or 3.")
        with self.session(build, allow_zero=bool(stat_set)) as s:
            normalized = [dict(slot=k, rare=dict(type="current")) for k in normalize]
            keep = [n for n in normalized if not any(w.get("slot") == n["slot"] for w in swaps)]
            edits = self.edits(s, skill, [*keep, *swaps])
            op = edits.op
            op["record"] = True
            op["stat_set"] = stat_set
            selection = {"weapon_set": weapon_set} if weapon_set else {}
            op.update(selection)
            values = conditions(self.options, toggles)
            op["price"] = bool(values)
            before = s.info["base"]
            if normalized:
                prior = self.edits(s, edits.before, normalized)
                before = s.ask(**prior.op, identify=True, **selection)
            elif weapon_set or edits.before and edits.before.casefold() != before["skill"].casefold():
                before = s.ask(**scenario(), skill=edits.before, **selection)
            after = s.ask(**op, compare_stat_sets=not stat_set and not values)
            strict = after
            effects = []
            for name, value in values.items():
                previous = after
                op["toggles"][name] = value
                after = s.ask(**op, compare_stat_sets=not stat_set and name == next(reversed(values)))
                delta = {k: after[k]-previous[k] if after.get(k) is not None and previous.get(k) is not None
                         else None for k in FIELDS}
                effects.append(dict(name=name, value=value, delta=delta))
            no_effect = []
            if after.get("legal"):
                for name in values:
                    if next(reversed(values)) == name:
                        without = previous
                    else:
                        without = s.ask(**(op | {"toggles": {k: v for k, v in values.items() if k != name}}))
                    if without.get("legal") and skill_price(after) == skill_price(without):
                        no_effect.append(name)
            if not weapon_set:
                strict.pop("action", None)
                after.pop("action", None)
            target = after.get("skill", "").split(" / ")[0]
            edits.pieces.extend(e for e in self.scout.entities
                                if e["kind"].startswith("skill:") and e["name"] == target)
            nodes = s.scenario_tree[0] if op["add"] or op["cut"] else {}
            if op["add"]:
                after.setdefault("unparsed", []).extend(
                    line for i in op["add"] for line in nodes[i].get("unparsed", []))
            grant_delta = after.get("extra_passive_points", 0) - before.get("extra_passive_points", 0)
            normal, asc = point_costs(nodes, op, s.info["inspection"]["ascendancy_points"], grant_delta)
            if asc["allocated"] > 8:
                for row in (strict, after):
                    row.update(legal=False, reason="More than 8 ascendancy points allocated.")
            requirements = self.part_requirements(after, mention_unknown=bool(stat_set))
            before = {key: value for key, value in before.items() if key != "timed_stage"}
            strict.pop("timed_stage", None)
            after.pop("timed_stage", None)
            result = report(
                before, after, edits.pieces, build=build, toggle_effects=effects, no_effect=no_effect,
                strict_after=strict, **requirements, **self.stronger_stat_set(after),
                points_needed=normal["needed"] + asc["needed"],
                passive_points=normal, ascendancy_points=asc,
                added_passives=[nodes[i]["name"] for i in op["add"]],
                refunded_passives=[nodes[i]["name"] for i in op["cut"]],
                points_spent=len(op["add"]), points_refunded=len(op["cut"]),
                added_nodes=op["add"], refunded_nodes=op["cut"])
            if normalized:
                result["normalized_before"] = prior.op["gear"]
            result["standard_weapons"] = [w for w in op["gear"] if w.get("rare")]
            for swap in op["gear"]:
                slot = swap["slot"]
                if slot in SLOTS and after.get("weapon_set") and SLOTS[slot] != after["weapon_set"]:
                    result["warnings"].append(f"{slot} is inactive for the measured skill.")
            recorded = after.pop("recorded", {})
            strict.pop("recorded", None)
            if "action" in after:
                after["action"]["supports"] = next((links[1:] for links in recorded.get("links", [])
                                                   if links[0] == after.get("target_id")), [])
            if recorded:
                by = self.entities.by
                pieces = {by["node"].get(node) for node in recorded["nodes"]}
                pieces.update(by["unique"].get(name) for name in recorded["uniques"])
                links = []
                for active, *supports in recorded["links"]:
                    uid = by["skill"].get(active)
                    applied = [by["skill"][support] for support in supports if support in by["skill"]]
                    pieces.update([uid, *applied])
                    if uid and applied:
                        links.append(dict(skill=uid, supports=applied))
                result["applied"] = dict(pieces=sorted(pieces - {None}), links=links)
        return result

    def fill(self, build, what, locked=(), budget=100, swaps=(), skill=None, stat_set=None):
        if stat_set and not skill:
            raise ValueError("Specify skill with stat_set.")
        changed = bool(swaps or skill)
        with self.session(build, allow_zero=bool(stat_set)) as s:
            locks = [self.scout.lookup(uid) for uid in dict.fromkeys(locked)]
            edits = self.edits(s, skill, swaps)
            edits.op["stat_set"] = stat_set
            present = {p["uid"] for p in s.info["pieces"]}
            if locks and changed:
                present = {self.entities.by["skill"].get(g["id"]) for gems in edits.groups.values() for g in gems}
                present.update(self.entities.by["node"].get(n) for n in
                               (s.scenario_tree[1] - set(edits.op["cut"])) | set(edits.op["add"]))
                slots = dict(s.info["slots"])
                slots.update({g["slot"]: g.get("unique") for g in edits.op["gear"]})
                present.update(self.entities.by["unique"].get(v) for v in slots.values())
            for e in locks:
                if e["uid"] not in present:
                    raise ValueError(f"Cannot verify lock on enabled piece {e['uid']}.")
            if what == "supports":
                row = self.supports(s, locks, budget, edits, changed)
                row["swaps"] = [*swaps, *row["swaps"]]
            else:
                row = self.passives(s, locks, budget, edits.op if changed else None)
            requirements = self.part_requirements(row["after"], mention_unknown=bool(stat_set))
            if requirements.get("conditions") or row["after"].get("timed_stage"):
                row["mode"] = "conditional"
            return dict(row, build=build, what=what, locked=list(locked), budget=budget, **requirements)

    def supports(self, s, locks, budget, edits, changed):
        info = s.info
        op = edits.op
        index = edits.target_index or edits.group(edits.target, prefer_main=True)
        if op["stat_set"]:
            op["index"] = index
        if index in edits.sources or not edits.groups[index]:
            raise ValueError("Support fill needs a socketed main skill.")
        members = edits.groups[index]
        fixed = {e["id"] for e in locks if e["kind"].startswith("support:")}
        free = [g for g in members if g["support"] and g["id"] not in fixed]
        # A newly placed skill starts with five sockets even if no links were supplied.
        fresh = any(not g["support"] and "index" not in g for g in members)
        existing = next((g.get("free_sockets", 0) for g in info["groups"] if g["index"] == index), 0)
        empty = 6 - len(members) if fresh else min(existing, 6 - len(members))
        op["groups"] = [g for g in op["groups"] if g["index"] != index]
        patch = dict(index=index, gems=members, weapon_set=edits.sets.get(index))
        op["groups"].append(patch)
        if changed:
            patch["gems"] = [g for g in members if g not in free]
            base = s.ask(**op, pool=sorted(self.catalog))
            if not base.get("legal"):
                raise ValueError(base.get("reason", "Illegal swapped build."))
            pool, family_data = base.pop("pool"), base.pop("families")
            weapon = base.get("weapon_type")
            if weapon:
                pool = [i for i in pool if compatible(self.catalog[i], weapon)]
        else:
            base, pool, family_data = info["base"], info["pool"], info["families"]

        def finish(before, after, pieces, **extra):
            comparison = s.ask(**op, compare_stat_sets=True) if not op["stat_set"] else {}
            return report(before, after, pieces, **self.stronger_stat_set(comparison), **extra)

        if not free and not empty:
            return finish(base, base, [], evaluations=0, reason="No unlocked support sockets.", swaps=[])
        if utility(base) is None:
            raise ValueError("Missing PoB survival or damage baseline.")
        families = {i: set(family_data[i]) | {re.sub(r" (?:I{1,3}|IV|V|VI{1,3}|IX|X)$", "", self.catalog[i]["name"])}
                    for i in pool}
        reserved = set()
        for i in fixed.intersection(g["id"] for g in members if g["support"]):
            if i not in families:
                raise ValueError(f"Locked support outside the compatible pool: {i}.")
            reserved.update(families[i])
        available = tuple(sorted(i for i in pool if not reserved & families[i]))
        space = Space(available, len(free) + empty, families)
        floors = {k: .95*base[k] for k in METRICS[1:]}
        rows = {}

        def socket(items):
            # Leave locked gems in their exact sockets with their exported stats.
            choices = iter(sorted(items))
            gems = []
            for gem in members:
                if gem in free:
                    new = next(choices, None)
                    if new:
                        gems.append(dict(id=new))
                else:
                    gems.append(gem)
            gems.extend(dict(id=new) for new in choices)
            patch["gems"] = gems

        def evaluate(items):
            socket(items)
            row = s.ask(**op)
            rows[items] = row
            if (not row["legal"] or not positive(row.get("dps"))
                    or any(row["unmet"][key] > limit for key, limit in base["unmet"].items())
                    or any(not positive(row.get(key)) or row[key] < floor for key, floor in floors.items())):
                return -math.inf
            return row["dps"]

        found, evaluations = search_supports(space, evaluate, budget)
        if not found:
            patch["gems"] = members
            if changed:
                base = s.ask(**op)
            return finish(base, base, [], evaluations=evaluations, swaps=[],
                          reason="No legal complete set within budget. Kept original sockets.")
        chosen = [self.catalog[i] for i in found]
        # The group index disambiguates two copies of the same active gem.
        swaps = [dict(on=index, remove=self.catalog[g["id"]]["uid"], add=e["uid"])
                 for g, e in zip(free, chosen)]
        swaps.extend(dict(on=index, add=e["uid"]) for e in chosen[len(free):])
        replacements = iter(chosen)
        equipped = [next(replacements) if g in free else self.catalog[g["id"]]
                    for g in members if g["support"]]
        equipped.extend(replacements)
        socket(found)
        return finish(base, rows[frozenset(found)], equipped, swaps=swaps,
                      supports=[e["uid"] for e in equipped], evaluations=evaluations)

    def passives(self, s, locks, budget, op):
        nodes, allocated, roots = s.tree
        fixed = {e["node"] for e in locks if "node" in e}

        def evaluate_tree(cut, add=(), **extra):
            if op is None:
                return s.ask(cut=sorted(cut), add=sorted(add), **extra)
            return s.ask(**dict(op, cut=sorted(set(op["cut"]) | set(cut)),
                                add=sorted(set(op["add"]) | set(add)), **extra))

        def comparison(cut, add=()):
            if not (op and op["stat_set"]):
                return self.stronger_stat_set(evaluate_tree(cut, add, compare_stat_sets=True))
            return {}

        if op:
            fixed.update(op["add"])
            allocated = (allocated - set(op["cut"])) | (set(op["add"]) & nodes.keys())
            nodes = {i: dict(n, edit=False) if i in op["cut"] else n for i, n in nodes.items()}
        cut = removal(nodes, allocated, roots, locked=fixed)
        original = s.ask(**op) if op else s.info["base"]
        if not cut:
            return report(original, original, [], evaluations=0, reason="No unlocked branch to refill.",
                          refunded_nodes=[], added_nodes=[], **comparison([]))
        pool = remaining(nodes, allocated-cut, len(cut), roots)
        base = evaluate_tree(cut)
        if not base.get("legal") or utility(base) is None:
            raise ValueError("Unresolved remaining tree.")
        rows = {frozenset(): base}
        baseline = utility(base)

        def evaluate(pick):
            row = evaluate_tree(cut, pick)
            rows[pick] = row
            value = utility(row)
            return value - baseline if row.get("legal") and value is not None else -math.inf

        pick, count = search_tree(pool, evaluate, budget)
        row = rows[pick]
        row["unparsed"] = [line for i in sorted(pick) for line in nodes[i].get("unparsed", [])]
        pieces = [{"text": nodes[i].get("stats", [])} for i in sorted(pick)]
        return report(original, row, pieces, evaluations=count, refunded_nodes=sorted(cut),
                      added_nodes=sorted(pick), notables=[nodes[i]["name"] for i in sorted(pick & pool.notables)],
                      unused_points=len(cut)-len(pick), **comparison(cut, pick))
