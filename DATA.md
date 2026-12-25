# Data and setup

Run `python3 setup_scout.py` from the project folder. Use `py -3` on Windows.
Setup checks Python, Git and SQLite FTS5. It fetches one commit per project.
Sparse checkouts omit large graphics and unrelated leagues. Use trusted Git sources.
The extractor reads game data as text. The optional calculator runs PoB code.

## Sources

- [Path of Building Community, PathOfBuilding-PoE2](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/tree/ca45d2aca3ea35499fd9ae3912897dc6c7b331f5)
  at `ca45d2aca3ea35499fd9ae3912897dc6c7b331f5` (MIT code). Scout uses tree 1_0.
  Grinding Gear Games owns game names and text. Setup generates the game catalog locally.
- [PoB Redux, corpus-public](https://github.com/pobredux/corpus-public/tree/9101af8bcaac60bc274d40bfe93375b76b92cb20/poe2/conquerors-of-wraeclast)
  at `9101af8bcaac60bc274d40bfe93375b76b92cb20` ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
  The authors sampled poe.ninja, removed names and capped each ascendancy at 16 characters per snapshot.
  Scout filters flags and duplicates, indexes the builds and matches their pieces to catalog entries.
  Counts are samples. Some Squire gear may be missing.
- Scout does not scrape RankedBoost, Maxroll or poe.ninja. Do not collect data from these sites for this project.

## Files and checks

The ignored `local/` directory holds Git checkouts, the database, build XML files,
native dependencies and optional `env.sh` and `env.ps1` scripts.
The container engine stores its own images. Scout reads local settings automatically.
Explicit environment variables take precedence. Restart running MCP servers after setup.
Reports and evidence go to `out/`.

The ignored `data/entities.json` file has 3,665 entries.
Its SHA-256 is `ef85ce6f12a8b04360388f8f843d91b2527df64cc5548e0031f555a4de0129a2`. Gem `lines` use PoB's stat resolver and descriptions at zero quality and level 20 where available. Setup uses LuaJIT or installs its packaged binding locally.
The original file order determines duplicate identifiers. Extraction uses reverse filename order, UTF-8 and LF.
The database has 5,505 facts with the current extractor, 421 day-3 builds,
427 builds from 2026-12-23 and 64,941 build-piece links. SQLite file bytes can vary.

`--check` reports missing components and returns a nonzero exit code for failed checks.
Use the same optional flags as during setup to skip checks for omitted features.
`--no-ladder` builds an entity-only database. `--no-calculator` skips native and container setup.
Rerunning with different flags changes the active installation. Cached downloads stay in place.

To use existing Git repositories, supply paths or Git URLs containing the pinned commits.
Local sources stay read-only. The Linux build still needs the two small calculator sources on first use.

```sh
python3 setup_scout.py --pob-source "../PathOfBuilding-PoE2" --corpus-source "../corpus-public"
```

To rebuild manually after setup, close Scout first. The database command replaces its output.

```sh
python3 -m tools.corpus local/pob data/entities.json
python3 -m tools.builddb data/entities.json local/corpus/poe2/conquerors-of-wraeclast local/scout.db day-3 2026-12-23
python3 -m unittest discover -s tests -t .
python3 -m tools.score_dev
```

## Calculator

Linux builds [LuaJIT](https://github.com/LuaJIT/LuaJIT/tree/2460b3ff93a1c955de3d62cfc825de7d68dc272e)
and [luautf8 0.1.6](https://github.com/starwing/luautf8/tree/1bb70d45208d4033dcc75efee968be70534dd3ab).
If native setup fails, Scout tries Docker and Podman with [Containerfile](tools/pobcalc/Containerfile).
The image runs with read-only mounts and no network. Building it requires internet access.
See the [calculator guide](tools/pobcalc/README.md) for measurement limits.

Windows users can use Docker Desktop or run the Linux setup inside WSL.
At the pinned commit, PoB's `runtime-win32.zip` contains a GUI executable,
a LuaJIT `lua51.dll` and Lua scripts including `dkjson.lua`.
It lacks a command-line LuaJIT executable and `lua-utf8.dll`.
The separate `runtime/` tree includes the UTF-8 DLL.
A compatible command-line host and matching DLLs might work. Native Windows is untested.

## Scout license

MIT License

Copyright (c) 2026 poe2-scout contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
