# POIs (prefabs)

## Designing for a tier

Run `7dtd-kit poi tier-spec <tier>` first. It measures every vanilla POI of that `DifficultyTier`: size, sleeper
volumes and spawn counts, loot containers, doors, traps, treasure-room blocks, lights, and which quest and zone
tags they carry, plus typical examples. Aim for the p25-p75 band; open the examples with `poi info` and
`poi render` to see how they are laid out. `poi compare <prefab>` checks a prefab against its tier.

Quest tags need content: `clear`/`infested` need sleeper volumes, `fetch` a quest loot container, `restore_power`
a generator setup. Build geometry in the game's prefab editor or with scripts: `scripts/prefab_builder.py`
(`Builder`: blocks with multi-block children, paint per face, sleeper volumes, trigger groups, writes .tts/.nim/
.xml/.ins) and `scripts/furnish.py` (desks, stairs, fire escapes, smashed walls, windows, room dressing, a route
walker), `scripts/details.py` (window trim, baseboards, crown, plinths, parapets, pitched roofs),
`scripts/exterior.py` (parking rows, sidewalks and entrances) and
`Builder.stamp` (copies in one of the game's ready-made parts). `references/poi-design.md` says how to lay one
out and how to keep it from being a box of cubes; `poi design` checks the result.

Blocks a mod adds (custom props): set `SDTDKIT_MODS` to the mod folder (several separated by the path separator)
before a build script imports the kit's scripts, and `Builder`, `fronts` (a prop's `Place` gives its front) and
the scripts know them. The kit applies those mods' `blocks.xml`, `shapes.xml` and `painting.xml` patches the way
the game does (`<set>`, includes, conditionals), so a retextured block or a mod's paint shows as it does in game; a
script run on its own gets them from `7dtd-kit poi config`. A prefab kept inside a mod folder (one with
`ModInfo.xml` above it) brings that mod's config to `poi design`, `poi render` and the other `poi` commands by
itself; for a prefab elsewhere export `SDTDKIT_MODS` before running them. Renders draw the models from the mod's own asset bundles
(`#@modfolder:Resources/<bundle>.unity3d?<prefab>`).

## Looking things up in vanilla

- `poi palette <theme> [--part <part>]`: materials, shapes, paints and props vanilla uses per part of a building.
- `poi shape <name> [--render png]`: one shape's geometry, vanilla neighbours and rotations; `poi shapes
  [--search text] [--category Trim] [--where wall_in_top]` lists shapes by use.
- `poi examples <block or shape> [--render png] [--pick N]`: the vanilla POIs that use it most, and a close-up.
- `poi parts [search]`: the ready-made parts `Builder.stamp` takes.
- `poi facing <block> [--render png]`: which way a prop faces.

Shape geometry ships with the kit (`scripts/shapes.json`); `poi shapes --rebuild` re-measures it after a game
update (needs uv, like renders). Vanilla usage and the palette are measured from the installed game on first
use (about 15 s) and cached per game build. An edit to the kit's scan code measures them again.

## Files

`<name>.tts` (blocks), `.xml` (properties), `.blocks.nim` (block id -> name), `.ins`, `.mesh` (distant view),
`.jpg`. A POI ships as a mod: `ModInfo.xml` + `Prefabs/POIs/<name>.*`, optional `Config/Localization.csv` for
its in-world name, and `Config/rwgmixer.xml` for spawn counts. `poi lint <mod>` checks layout and properties,
including the footprint: a town POI (commercial, industrial, residential, downtown, countrytown, ...) must be
exactly 25x25, 42x42, 60x60 or 100x100 in x and z, or world generation never places it.

## Distant mesh

`<name>.mesh` is what the game shows of a POI from far away: without one the lot looks empty until a player comes close,
and a stale one shows the old building. Only the game can build it:

`7dtd-kit poi mesh <prefab or folder>... [--out DIR]`

- Do it last, after the final change to the blocks and any edit pass (those copy the old `.mesh` along). `poi lint`
  warns when the `.mesh` is older than the `.tts`.
- It starts the agent's hidden client in the Prefab Editor (about a minute, then seconds per prefab) and stops it
  again. Ask the player to close their own game first, and stop the agent client if it's running. Pass every POI of a
  mod in one call, and those of another mod in the next.
- It works on a copy, so the prefab stays as it is. The mods in `SDTDKIT_MODS` are loaded for the run, and the
  one the prefab lives in when it adds or changes blocks, and their code runs, as in the player's game: look a stranger's mod over
  first. So are the mods installed in the game's own `Mods` folder. The game's own
  prefabs need `--out`.
- `signs` counts the signs it draws, `sign_blocks` those placed. Fewer is normal: a sign shows from far away only with
  "show on imposter" switched on in the sign's settings in the editor.
- Don't use the editor's `prefab convert` by hand: it loses the signs, and saving afterwards writes the simplified
  blocks over the prefab.

## Edit passes

`7dtd-kit poi edit <pass> <src> <out-base>`; use a fresh output base for each pass. If any output file already
exists, the kit stops before writing. It copies unchanged files, including sign libraries, to the new base.

- `strip-sleepers`: sleeper blocks, sleeper volumes, trigger volumes that only wake them, clear/infested tags.
- `remove-traps`: everything filed under SC_traps (mines, spikes removed; fake doors and plates swapped for the
  plain block; pit covers filled). Reports barbed wire and sensors.
- `remove-loot`: treasure-room blocks and valuable containers (swaps for trader display versions).
- `rebalance-sleepers`: raises the loot-room fight and the POI's total to vanilla's for the tier (`poi-flow.md`).
- `unlock-doors`: clears the locked flag (legacy meta bit and composite door records).
- `blend-terrain`: set the density of exposed cube and curb edges beside flat terrain to -100. Needs a negative
  `YOffset`. Use a new output base and check with `poi design`. Blocks, paint and custom densities stay intact.
- `weather [--amount 1.0]`: worn paint patches, chipped trim, rubble, cracks; deterministic per prefab.

Chain them by passing each output as the next input. Verify with `poi info` (census) and a render.

## Testing in game

On a server instance: `bridge call <inst> prefab_place '{"name":"<prefab>","x":..,"z":..}'` (it adds an anchor so
the chunks load), then `blocks_get` / `stability` over the bounds it returns, and `entities` near it for spawns.
Place on flat, empty ground (check with `prefabs_near` and `GetHeightAt`) and include a control group of the
author's own blocks when judging stability. The game stamps a prefab into a chunk when the chunk is generated,
so reading heights or blocks at the spot first means it never appears there: pick the spot, restart the instance
`--fresh`, then place before anything else (`prefab_place` returns `existing_chunks` and a warning). It
clears trees and rocks only in new chunks. Bridge 0.1.2 stops before clearing anything if a chunk in the lot
is being generated. Pick a fresh spot in that case. Pass `y` to set the walking level on a slope. A client can only join a server of the same game version: after a game update run
`7dtd-kit server install --dir <server>` before testing.

## Renders

`7dtd-kit poi render <prefab> <out.png> [--from 135 --pitch 35 --ymax 6 --size 1600x1000]`: the game's real models
and textures (UnityPy + Blender, ~20 s; the first run extracts and caches game assets). It draws terrain as cubes.
Check paving seams in the client. It also skips damage cracks and mines. Use it to check orientation by eye, and show the user pictures while you work.
