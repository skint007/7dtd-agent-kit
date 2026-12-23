---
name: 7dtd-modding
description: Use when building, changing, testing or debugging a 7 Days to Die mod (XML patches, C# Harmony code) or POI/prefab, or when answering questions about the game's data or code.
---

# 7 Days to Die modding

Every fact about this user's game comes from the installed game, not from memory: the game changes between
versions and what you remember is often an older one. Use `7dtd-kit` (CLI, every command prints JSON) or the
`7dtd` MCP tools (same functions, `setup_status`, `vanilla_get`, ...).

## First: setup gate

Run `7dtd-kit status` before anything else. If `7dtd-kit` is missing, ask the user to install it
(`uv tool install git+https://github.com/skint007/7dtd-agent-kit`) and stop.

If the output has `update` (a newer kit is out) or `outdated` (the installed skill or the AgentBridge mod in the
game is older than the kit), tell the user once, briefly: the version, the `whats_new` notes, and the command
from `how_to_update` or `outdated`. Don't run it unless they say so, and carry on with their request either way.

If `configured` is false or `problems` names a path:

1. Run `7dtd-kit setup detect` (takes ~10 s; searches Steam libraries and the disk).
2. Show the user what was found. For every key in `ask_user_about`, ask them to confirm or correct it, quoting
   the `evidence` and listing `candidates` when there are several. Ask where the kit should keep its test
   servers (`work_dir`) and cache (`cache_dir`) only if they care; the defaults are fine.
3. Save: `7dtd-kit setup write --accept-detected --set server_dir=<confirmed> ...`. Never write a path the user
   did not confirm when detection was less than `high` confidence.
4. With no dedicated server installed, offer `7dtd-kit server install --dir <folder>` (steamcmd, anonymous; pass
   `--branch` to match an experimental client).

## Look things up instead of guessing

- Game data: `7dtd-kit vanilla search "<English or internal name>"`, `vanilla get <kind> <name>` (inheritance
  resolved the way the game does it), `vanilla where-used <name>`, `vanilla loot <item>`. Add `--mod <folder>`
  to see the data with a mod applied.
- Game code: `7dtd-kit decompile type <Type> [--member <regex>]`, `decompile search <regex>`. Cached per build.
  Read the method before patching it; check what calls it.
- POIs: `7dtd-kit poi tier-spec <tier>` before designing a POI for a tier; `poi info`/`poi compare` for one prefab.
  Before building or changing one, read all three POI references: `references/poi-design.md` (workflow, shapes,
  trim, signs, paint, outside), `references/poi-flow.md` (route, fights, loot room, gated doors, stairs, what
  players noticed walking) and `references/poi-furnishing.md` (which way props face, furniture, dressing). Design a
  new POI from the user's brief and any reference image they give; don't copy or adapt an earlier POI from their
  workspace, its build script or its layout unless they name it. For a pack, compare the floor plans together before
  dressing. Give each place a different route and sightlines. Vary how floors connect. Avoid repeating
  the same room grid, fork or stair location. Most vanilla tier 1 to 4 Clear POIs have no door controls.
  Save switches for a useful exit or an occasional route change. Run stairs along walls with both ends
  clear. Reserve approaches on both sides of doors, put upright pianos against walls and check roof
  overhangs against upper windows. Props don't share a front: get a prop's rotation from
  `furnish.face` / `furnish.back_to` or `7dtd-kit poi facing <block>`, never from one table. Choose each POI's outside
  finish from `poi schemes <theme>` before building, not grey concrete: a main finish (wood siding, brick, stucco,
  corrugated metal, in the material the paint shows), a second one, trim and a roof, with a different main finish
  for each POI in a pack (check with `poi pack <folder>`). Vanilla structure is
  under half plain cubes: pick blocks from `poi palette <theme>`, look a shape up with `poi shape <name>`, build
  trim, mouldings and roofs with `details.py`, take ready-made pieces from `poi parts`, and get shape rotations
  from `shapes.rot_toward` / `rot_facing`, never by trial. Use `exterior.parking_row` for flat road paint and
  wheel stops, `exterior.sidewalk` and `exterior.entrance` for flush paving. Set a negative `YOffset` so
  `Builder.save` blends the edges. For an existing POI use `poi edit blend-terrain <src> <out>`.
  Plan fights with `prefab_builder.sleeper_plan` before placing sleeper volumes, and pick how each room wakes
  with `sleeper_wakes` (build its "trigger" rooms with `Builder.ambush`), never "active" everywhere. Leave quiet
  rooms in the route and make the stash the strongest encounter. Keep a clear approach at each stair and connect its
  top to the deck. Use full-width posts where fence panels end; build chain-link fences with `exterior.fence`
  (panels sit on cell edges, so hand-placed straight runs leave holes at corners). Keep windows and the wall over
  doors clear (exit signs go there: `furnish.exit_sign`), clocks three cells up, two-wide aisles in furnished
  rooms, and no way into the loot room from outside but the route. Town POIs must be exactly 25, 42, 60 or 100
  square or world generation never places them. Avoid identical adjacent appliances and
  let `dress_room` leave some walls bare.
  Leave a working aisle behind bars, build public bathrooms with `furnish.stall_row`, mount medicine
  cabinets one cell above foot level and keep art off stair supports. Choose indoor seating for waiting
  rooms. Check these again after dressing, including the `indoor-park-benches` advisory. Run
  `poi design <prefab>` on the result: it flags what players notice (chairs beside desks, a toilet facing the wall,
  chairs facing away from their table, a chair against another chair's back, stray theater seats, beds off
  the wall, indoor crops on exposed dirt, a jump at the top of a stair, a false floor with no way round, trim bands up a column or stairs, a stray piece on a post, blocks hovering over plates, a steel vault
  where the theme has none, bare rooms, a spotless outside, outside walls in bare concrete, walls, ceilings and roofs left as plain cubes, windows
  without trim, pictures hung off the wall or under a cupboard, a closet sunk into the floor or out in a room, windows hard
  against a door, nothing to search until the loot room and too much in it)
  against the vanilla band of the tier. Its findings are part of done: fix each one, or quote it to the user and
  ask. Never waive one on the user's behalf or put it down to a preference they did not state; being under the
  tier's band for shapes, non-cube walls or wall decor is the boxy look players complain about.
- A finished POI needs its distant mesh: `7dtd-kit poi mesh <prefab>`, last of all (`references/poi.md`).
- Signs and custom objects: avoid pixel art unless the user asks for it. Use vanilla `signLetter_*` shapes
  for lettering. Build props and mascots from recognizable parts with depth. Check them at player height
  from the front and side. See "Signs, mascots and custom objects" in `references/poi-design.md`.
- New block models (props: machines, furniture, anything vanilla lacks): read `references/props.md` before the first
  model. It has the bar (worn, varied, original, dead screens), the steps (`7dtd-kit props new/art/build/scan/icons/
  bundle`), the block XML template, and the in-game checks.
- `references/engine-facts.md` lists engine behaviour that cost earlier agents hours. Read it before working on
  AI, chunks, multiplayer, stability or world generation.

## Test at the cheapest level that can fail

1. `7dtd-kit xml-check <mod>`: seconds, offline. Every xpath matches, names exist, Localization.csv.
2. `7dtd-kit mod load-check <mod>`: boots a throwaway dedicated server with only that mod (~30 s) and reports
   load errors, patches that did not apply and exceptions naming the mod or what it adds. Any config file the game
   failed to load (`game_data_failed`) fails it too.
3. Behaviour: `7dtd-kit server create <name>` then `server start <name> --mod <folder>` and drive it with
   `server console` or the AgentBridge (`7dtd-kit bridge call <name> help`). See `references/testing.md`.
4. Client-only things (UI, input, camera, rendering) need a game client. Drive the agent's own hidden client:
   `7dtd-kit client play [--connect <instance>]`, then `bridge call agent ...` and `client shot` (see
   `references/testing.md`). It loads the game's `Mods` folder, so `7dtd-kit mod deploy <mod> --to client` first
   and restart it (`client stop`). Sound and feel still need the user; read their log with
   `7dtd-kit client log --problems` after they play.

Report what you verified and at which level, and say plainly what you could not verify. Don't call a change done
because it compiles.

## Rules

- Give each parallel agent its own server instance; never start, stop or delete an instance you did not create
  unless asked.
- Never overwrite a mod in the client's Mods folder that the kit did not deploy; `mod deploy` refuses, look at
  it before passing `--force`.
- One Steam account runs the game once: check `7dtd-kit client status` before `client play`, and don't launch the
  agent client while the user is playing. Stop it (`client stop`) when you are done.
- When working on a POI, render it (`7dtd-kit poi render <prefab> <png>`) and show the image as you go.
- When the user asks why you did or skipped something, give the real reason: the command, the finding, the choice
  you made. Don't name a step or workflow the kit does not have.
- The bridge is a test tool: installing it into the client needs EasyAntiCheat off. Tell the user before doing so.

References: `references/testing.md` (instances, bridge recipes, headless limits), `references/engine-facts.md`,
`references/poi.md` (POI files, edit passes, rotations), `references/poi-design.md`, `references/poi-flow.md` and
`references/poi-furnishing.md` (making a POI play and look like a vanilla one), `references/props.md` (custom
block models). Each reference is kept under 8k tokens so an agent whose tool output is capped still reads it
whole; read each with one command and on its own, not batched with other output.
