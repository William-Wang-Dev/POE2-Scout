"""Call a Scout command with a JSON object."""
import sys
sys.dont_write_bytecode = True

import argparse
from contextlib import closing
import json

from scout.mcp import SCHEMAS, Scout, add_options


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m scout", description=__doc__)
    add_options(parser)
    parser.add_argument("command", choices=SCHEMAS)
    parser.add_argument("arguments", nargs="?", type=json.loads, default={},
                        help="JSON object of arguments")
    args = parser.parse_args(argv)
    with closing(Scout(args.db, args.no_ladder, args.characters)) as scout:
        result = scout.call(args.command, args.arguments)
    failed = result["isError"]
    print(result["content"][0]["text"], file=sys.stderr if failed else sys.stdout)
    return int(failed)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
