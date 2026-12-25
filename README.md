# poe2-scout

Scout helps an AI look for cheap ways to test a Path of Exile 2 skill.
Give it a skill and an ascendancy. It checks game text, support links and gear slots.
It can also compare changes on a sample character. Every idea is **untested**.

## Quick start

Install Git and Python 3.11 or newer with SQLite FTS5.
Scout needs no pip packages. The first run needs internet access.
On GitHub, click **Code** and copy the HTTPS address.
Open a terminal. Replace URL with that address.

```sh
git clone URL poe2-scout
cd poe2-scout
```

**Windows** — Install Git for Windows and Python. Open PowerShell.
For the calculator, start Docker Desktop with Linux containers.
You can also clone and run everything inside WSL using the Linux steps.

```powershell
py -3 setup_scout.py
py -3 setup_scout.py --check
```

**macOS** — Install Git and Python. Start Docker Desktop for the calculator.

**Linux** — Install Git and Python. For the calculator, install Make and a C compiler
with development headers. On Ubuntu, the package is `build-essential`.
Scout can also use Docker or Podman.

Run these commands on macOS or Linux.

```sh
python3 setup_scout.py
python3 setup_scout.py --check
```

If setup stops, run the same command again.
For a smaller install, add `--no-ladder --no-calculator` to both commands.
You can still search, check ideas and estimate time with `cycle`.
Run setup without those flags to add the other tools later.
See [DATA.md](DATA.md) for versions, local Git sources and Windows limits.

## Ask your AI

Open the cloned folder in Claude Code, Codex, Gemini CLI or Antigravity.
Let the agent run local Python commands. Ask it to read `AGENTS.md` and `THINKING.md`.
Scout finds the setup files automatically. You can start with one of these questions.

- “I play a Duelist, Knight. I like Eviscerate. What can I test with one spare gem?
  Tell me when to drop the idea.”
- “My Duelist is a Master at Arms. Compare a sword and a mace for Guillotine.
  Keep the same character. What would I lose by switching?”

The agent can use the command line in every editor.
Try `python3 -m scout ask --help` or `py -3 -m scout ask --help` on Windows.
For MCP, the included `.mcp.json` starts `python3 -m scout.mcp`.
If your editor needs manual settings, use that command in the project folder.
On Windows you can use `py -3 -m scout.mcp` instead.

## Read the results

Damage numbers are **calculator, not in-game**. DPS means damage per second.
A range shows how results change with the assumptions.
Check the time needed to set up the attack. Look for missing attributes or Spirit.
The calculator cannot prove that a loop works in combat.
Build counts come from a small sample. They cannot tell you how popular a skill is.

## How well did it work?

The [v1 exam](docs/v1-results.md) did not show an overall win over the same AI with game text alone.

- Every group scored 49 out of 50 on the rule questions. The answer key had one error.
- Judges chose Scout in 11 of 20 comparisons of new ideas. It needed 12. Judges saw no damage numbers.
- Support choices passed with 97.5% reach against 78.1% for random choices.
- Passive choices scored 99.4% against 91.4%. The gap was 8 points. It needed 10.

## Credits and license

Scout code uses the [MIT license](DATA.md#scout-license).
Thanks to [Path of Building Community](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2) (MIT)
and [PoB Redux](https://github.com/pobredux/corpus-public) (build corpus, CC BY 4.0).
Grinding Gear Games owns the game text and names.
Scout is independent and has no affiliation with Grinding Gear Games.
