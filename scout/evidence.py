"""Local, content-addressed calculator records. Only IDs cross the card boundary."""
import hashlib
import json
import math
import re
import tempfile
from pathlib import Path

from scout.database import ROOT

OUT = ROOT / "out"


def save(tool, **fields):
    if OUT.is_symlink():
        raise ValueError("out/ must not be a symlink.")
    OUT.mkdir(exist_ok=True)
    data = json.dumps(dict(tool=tool, **fields), sort_keys=True, allow_nan=False).encode()
    key = tool + "-" + hashlib.sha256(data).hexdigest()
    with tempfile.NamedTemporaryFile(dir=OUT, delete=False) as f:
        f.write(data)
    Path(f.name).replace(OUT / (key + ".json"))
    return key


def read(tool, key):
    if not isinstance(key, str) or not re.fullmatch(tool + "-[0-9a-f]{64}", key):
        raise ValueError("Invalid evidence ID.")
    path = OUT / (key + ".json")
    if OUT.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Missing evidence record.")
    data = path.read_bytes()
    if key != tool + "-" + hashlib.sha256(data).hexdigest():
        raise ValueError("Changed evidence record.")
    record = json.loads(data)
    if record.get("tool") != tool:
        raise ValueError("Wrong evidence type.")
    return record


def measurement(result, by, ascendancy, recorded, args):
    after = result["after"]
    if not result["legal"] or not after.get("dps"):
        return
    pieces = {by["node"].get(i) for i in recorded["nodes"]}
    pieces.update(by["unique"].get(i) for i in recorded["uniques"])
    pairs = set()
    for active, *supports in recorded["links"]:
        uid = by["skill"].get(active)
        pieces.add(uid)
        for support in supports:
            if uid and support in by["skill"]:
                pairs.add((by["skill"][support], uid))
                pieces.add(by["skill"][support])
    return save("measure", ascendancy=ascendancy, target=by["skill"].get(after.get("target_id")),
                pieces=sorted(pieces - {None}), supports=sorted(pairs), inputs=args, result=result)


def linked_cycle(cycle, spec, key):
    measure = read("measure", key)
    dps = measure["result"]["after"]["dps"]
    payoff = dict(spec["payoff"])
    payoff.setdefault("dps_on", dps)
    spec = dict(spec, payoff=payoff)
    result = cycle(spec)
    if not math.isclose(result["scenarios"]["likely"]["dps_on"], dps):
        raise ValueError("Likely payoff.dps_on must match measure. Omit it to use the measured DPS.")
    result["evidence_id"] = save("cycle", measure_id=key, inputs=spec, result=result)
    return result


def verified(card, pack):
    try:
        ids = card["evidence"]
        measure = read("measure", ids["measure"])
        cycle = read("cycle", ids["cycle"])
        if (cycle["measure_id"] != ids["measure"] or measure["ascendancy"] != pack["ascendancy"]
                or measure["target"] != pack["seed"]):
            return False
        if pack.get("weapon") and pack["weapon"] != measure["result"]["after"].get("weapon_type"):
            return False
        pieces = card["pieces"]
        return bool(pieces) and all(
            p["used_by"] == "player" and p["uid"] in measure["pieces"] and
            (not p["uid"].startswith("support:") or [p["uid"], p["on"]] in measure["supports"])
            for p in pieces)
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return False
