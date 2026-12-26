"""CLI entrypoint: python3 -m scout pack|prompt|check|render|ask|batch|dream|plan."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
from contextlib import closing
import json
import pathlib
from typing import Any

from scout.check import check_cards, parse_cards_text
from scout.mcp import Scout, add_options
from scout.pack import build_pack
from scout.prompt import build_prompt
from scout.render import render


def _load_pack(args: argparse.Namespace) -> dict[str, Any]:
    if args.pack:
        return json.loads(pathlib.Path(args.pack).read_text(encoding="utf8"))
    if not args.seed or not args.asc:
        raise SystemExit("Provide either --pack FILE or both --seed and --asc.")
    data = json.loads(pathlib.Path(args.data).read_text(encoding="utf8"))
    return build_pack(data, args.seed, args.asc, limit=args.limit, weapon=args.weapon)


def _write_output(text: str, out_path: str | None) -> None:
    if out_path:
        p = pathlib.Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf8")
    else:
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")


def _is_checked_results(obj: Any) -> bool:
    return (
        isinstance(obj, list)
        and all(
            isinstance(item, dict)
            and "card" in item
            and isinstance(item.get("ok"), bool)
            and isinstance(item.get("errors"), list)
            for item in obj
        )
    )


def _load_checked_results(cards_path: str, pack: dict[str, Any]) -> list[dict[str, Any]]:
    raw = pathlib.Path(cards_path).read_text(encoding="utf8")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = None
    if _is_checked_results(parsed):
        return check_cards([r["card"] for r in parsed], pack)
    cards = parse_cards_text(raw)
    return check_cards(cards, pack)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m scout",
        description="poe2-scout evidence engine and path-card pipeline.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--data", default="data/entities.json", help="Path to entities JSON (default: data/entities.json)")
        p.add_argument("--seed", help="Seed skill name or uid")
        p.add_argument("--weapon", help="PoB attack weapon type")
        p.add_argument("--asc", help="Ascendancy name")
        p.add_argument("--limit", type=int, default=120, help="Max entities in pack (default: 120)")
        p.add_argument("--pack", help="Optional prebuilt pack JSON file instead of rebuilding")
        p.add_argument("--out", help="Write output to this file (default: stdout)")

    p_pack = sub.add_parser("pack", help="Build a connected evidence pack around a seed skill and ascendancy")
    add_common(p_pack)

    p_prompt = sub.add_parser("prompt", help="Build a self-contained LLM prompt from an evidence pack")
    add_common(p_prompt)
    p_prompt.add_argument("-n", type=int, default=4, help="Maximum number of cards to request (default: 4)")

    p_check = sub.add_parser("check", help="Validate LLM cards (JSON or raw text with fenced JSON) against the pack")
    add_common(p_check)
    p_check.add_argument("--cards", required=True, help="Path to cards JSON or raw LLM output with fenced JSON block")

    p_render = sub.add_parser("render", help="Render checked cards into a self-contained dark HTML page")
    add_common(p_render)
    p_render.add_argument("--allow-unmeasured", action="store_true")
    p_render.add_argument("--cards", required=True, help="Path to checked results JSON or raw cards/LLM output")

    ask = sub.add_parser("ask", help="Call a Scout tool with JSON arguments")
    add_options(ask)
    ask.add_argument("tool")
    ask.add_argument("arguments", type=json.loads)

    batch = sub.add_parser("batch", help="Run a JSON list of {tool, arguments} calls in one Scout session")
    add_options(batch)
    batch.add_argument("file", type=pathlib.Path)

    plan = sub.add_parser("plan", help="Price a boss fight action inventory from a JSON file")
    add_options(plan)
    plan.add_argument("file", type=pathlib.Path)

    dream = sub.add_parser("dream", help="Price compatible PoB conditions and find quoted suppliers")
    add_options(dream)
    dream.add_argument("build")
    dream.add_argument("skill")
    dream.add_argument("--stat-set")
    dream.add_argument("--swaps", type=json.loads)
    dream.add_argument("--weapon-set", type=int)

    args = parser.parse_args(argv)

    if args.cmd == "batch":
        try:
            calls = json.loads(args.file.read_text(encoding="utf8"))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        if not isinstance(calls, list) or not all(isinstance(c, dict) and isinstance(c.get("tool"), str)
                                                  and set(c) - {"tool"} in (set(), {"arguments"}, {"args"}) for c in calls):
            parser.error("Expected a JSON list of {tool, arguments} calls.")
        results = []
        failed = False
        with closing(Scout(args.db, args.no_ladder, args.characters)) as scout:
            for call in calls:
                result = scout.call(call["tool"], call.get("arguments", call.get("args", {})))
                text = result["content"][0]["text"]
                if result["isError"]:
                    results.append({"error": text})
                    failed = True
                else:
                    results.append(text if call["tool"] == "render" else json.loads(text))
        print(json.dumps(results, ensure_ascii=False))
        return int(failed)

    if args.cmd in ("ask", "plan", "dream"):
        tool, arguments = args.cmd, None
        if args.cmd == "ask":
            tool, arguments = args.tool, args.arguments
        if args.cmd == "dream":
            arguments = {key: value for key in ("build", "skill", "stat_set", "swaps", "weapon_set")
                         if (value := getattr(args, key)) is not None}
        if args.cmd == "plan":
            try:
                arguments = json.loads(args.file.read_text(encoding="utf8"))
            except (ValueError, OSError) as exc:
                parser.error(str(exc))
        with closing(Scout(args.db, args.no_ladder, args.characters)) as scout:
            result = scout.call(tool, arguments)
        failed = result["isError"]
        print(result["content"][0]["text"], file=sys.stderr if failed else sys.stdout)
        return int(failed)

    if args.cmd == "pack":
        pack = _load_pack(args)
        _write_output(json.dumps(pack, ensure_ascii=False, indent=2), args.out)
        return 0

    if args.cmd == "prompt":
        pack = _load_pack(args)
        _write_output(build_prompt(pack, n=args.n), args.out)
        return 0

    if args.cmd == "check":
        pack = _load_pack(args)
        raw = pathlib.Path(args.cards).read_text(encoding="utf8")
        cards = parse_cards_text(raw)
        results = check_cards(cards, pack)
        _write_output(json.dumps(results, ensure_ascii=False, indent=2), args.out)
        return 0

    if args.cmd == "render":
        pack = _load_pack(args)
        results = _load_checked_results(args.cards, pack)
        _write_output(render(pack, results, allow_unmeasured=args.allow_unmeasured), args.out)
        return 0

    return 1


if __name__ == "__main__":
    # Windows consoles and pipes may default to an old code page.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
