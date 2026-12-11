# Changelog

What changed in each version of 7dtd-agent-kit, newest first. `7dtd-kit status` reads the top heading of this
file on GitHub to tell people a newer kit is out, and shows them the notes below it, so write each note for
someone deciding whether to update.

Releasing: every merged change people get bumps `__version__` in `src/sdtdkit/__init__.py` (minor for features,
patch for fixes) and adds an entry here; `tests/test_versions.py` fails when the two disagree. The AgentBridge
mod has its own version (`bridge/AgentBridge/ModInfo.xml` and `bridge/src/BridgeMod.cs`); bump it only when the
bridge changes, so `7dtd-kit status` can tell people to reinstall it.

## 0.2.1 (2026-12-10)

- Vehicles face the right way: `poi facing`, `furnish.face` / `back_to` and `fronts.rot_facing` had every car,
  van, pickup and SUV nose west at rotation 0 (read off the kerb vanilla parks them beside) and buses, trucks and
  police cars nose south (from blocks.xml `Place`). Renders show nose north for all of them, and west for the
  backhoe; `fronts.json` now takes vehicle fronts from those renders. Crushed cars and excavators have no clear
  front and raise `UnknownFront`. The traders' display vehicles (4x4, gyrocopter, motorcycle, minibike, bicycle)
  and the modular semi cabs nose north too, flatbed trailer pieces west and the wild west wagon east. Build
  scripts that keep their own copy of `fronts.json` need the new one.

## 0.2.0 (2026-12-10)

- Versions: `7dtd-kit version` (MCP `kit_version`) shows the installed version, the newest one, what changed in
  between and the exact command to update. `7dtd-kit status` mentions a newer kit on its own (it checks GitHub
  at most once a day; set `SDTDKIT_NO_UPDATE_CHECK=1` to turn that off) and flags a skill copy or an AgentBridge
  mod in the game that is older than the kit.
- POI props face the right way: `7dtd-kit poi facing <block>` gives a prop's front and the rotation for each
  direction, measured from vanilla POIs, since props don't share one front (toilets and ATMs face south at
  rotation 0, most wall props north). `furnish.face` / `furnish.back_to` use it, and `poi design` flags a wall
  prop facing its wall and chairs turned away from their table.
- `poi design` flags banded trim paint up a column and steel-vault loot rooms; `furnish.gated_door` builds a
  door that opens from a key rack or button elsewhere in the POI, and `references/poi-design.md` covers themed
  loot rooms.
- `poi design` (MCP `poi_design`) checks a prefab for what players notice: chairs beside desks, wall furniture in
  the open, stairs that need a jump or hang in the air, false floors with no way round, bare rooms, and wear
  against vanilla POIs of the same tier. Adds `scripts/prefab_builder.py`, `scripts/furnish.py` and
  `references/poi-design.md`.

## 0.1.0 (2026-12-07)

- First release: setup detection, throwaway dedicated-server instances, mod load checks, XML patch checks,
  vanilla data lookup, decompiling, the AgentBridge mod, driving the game client, POI tools, the agent skill and
  an MCP server.
