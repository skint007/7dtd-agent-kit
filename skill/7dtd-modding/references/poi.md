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
walker). `references/poi-design.md` says how to lay one out; `poi design` checks the result.

## Files

`<name>.tts` (blocks), `.xml` (properties), `.blocks.nim` (block id -> name), `.ins`, `.mesh` (distant view),
`.jpg`. A POI ships as a mod: `ModInfo.xml` + `Prefabs/POIs/<name>.*`, optional `Config/Localization.csv` for
its in-world name, and `Config/rwgmixer.xml` for spawn counts. `poi lint <mod>` checks layout and properties.

## Edit passes

`7dtd-kit poi edit <pass> <src> <out-base>`; each reads one prefab and writes another, copying the files it
doesn't change:

- `strip-sleepers`: sleeper blocks, sleeper volumes, trigger volumes that only wake them, clear/infested tags.
- `remove-traps`: everything filed under SC_traps (mines, spikes removed; fake doors and plates swapped for the
  plain block; pit covers filled). Reports barbed wire and sensors.
- `remove-loot`: treasure-room blocks and valuable containers (swaps for trader display versions).
- `unlock-doors`: clears the locked flag (legacy meta bit and composite door records).
- `weather [--amount 1.0]`: worn paint patches, chipped trim, rubble, cracks; deterministic per prefab.

Chain them by passing each output as the next input. Verify with `poi info` (census) and a render.

## Testing in game

On a server instance: `bridge call <inst> prefab_place '{"name":"<prefab>","x":..,"z":..}'` (it adds an anchor so
the chunks load), then `blocks_get` / `stability` over the bounds it returns, and `entities` near it for spawns.
Place on flat, empty ground (check with `prefabs_near` and `GetHeightAt`), start the instance `--fresh` before
re-placing at a spot used before, and include a control group of the author's own blocks when judging stability.

## Renders

`7dtd-kit poi render <prefab> <out.png> [--from 135 --pitch 35 --ymax 6 --size 1600x1000]`: the game's real models
and textures (UnityPy + Blender, ~20 s; the first run extracts and caches game assets). It does not draw damage
cracks or mines. Use it to check orientation by eye, and show the user pictures while you work.
