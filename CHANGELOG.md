# Changelog

What changed in each version of 7dtd-agent-kit, newest first. `7dtd-kit status` reads the top heading of this
file on GitHub to tell people a newer kit is out, and shows them the notes below it, so write each note for
someone deciding whether to update.

Releasing: every merged change people get bumps `__version__` in `src/sdtdkit/__init__.py` (minor for features,
patch for fixes) and adds an entry here; `tests/test_versions.py` fails when the two disagree. The AgentBridge
mod has its own version (`bridge/AgentBridge/ModInfo.xml` and `bridge/src/BridgeMod.cs`); bump it only when the
bridge changes, so `7dtd-kit status` can tell people to reinstall it. The vanilla caches are keyed on a hash of
the files that measure them, so a change to the scan needs no counter bump. The next call measures vanilla again.

## 0.20.1 (2026-12-30)

- Fixed: `poi render` failed at `build_scene` since UnityPy 1.26.2 came out on December 29. The kit took the newest
  UnityPy, and that one crashes as Python closes, after the scene is written. The kit now holds it at 1.25.4, for
  measuring shapes too (that still worked). If you held UnityPy back yourself (`UV_EXCLUDE_NEWER` or a `uv.toml`), you
  can undo that. The next `poi design` measures vanilla again.

## 0.20.0 (2026-12-26)

- `poi design` finds two more things that look wrong next to blocks that aren't full:
  - `hanging-in-air`: a shape that touches nothing just over a floor or a slope. The usual ones are a half block at the top of
    its cell meant as a table (no legs), and a level post or seat on ramps and wedges.
  - `door-out-of-wall`: a door at the other side of its cell than the thin wall beside it, so its frame sticks out. You
    can't see past it, so `door-seen-past` never caught it.
- New: `furnish.table` builds a table of any size with legs at its corners, the way vanilla does.
- `furnish.door` takes the turn that keeps the frame inside a thin wall when both turns seal.
- `surfaces.faults(b)` has two new lists, `proud` and `floating`. The next `poi design` measures vanilla again.

## 0.19.0 (2026-12-25)

- `poi design` finds what misses a wall, floor or counter that isn't a full block, measured from the game's meshes:
  - `door-seen-past`: a shut door you can look past, because the half block, plate, log or window beside it is at another
    depth than its frame.
  - `window-off-wall`: a pane at one face of a wall that is round or half as thick there.
  - `sink-misfit`: a sink in a counter without a hole for it, or a round sink in a square hole.
  - `hanging-off-wall` now covers key racks, wall lamps, conduits, shelves, lockers and crown moulding, not just pictures.
  - `floating-on-slab` now catches a single lantern, till, toilet or cabinet over a half block, plate or roof slope.
    Bags, loot piles and other small things warn from three on over slabs (three ammo piles). One or two are an info:
    vanilla leaves the odd one hovering too.
- New builder helpers: `furnish.door` and `furnish.window` pick the turn or pane that meets the wall, and `furnish.sink`
  puts in a counter and sink that fit. `surfaces.faults(b)` lists all of the above in a build script before it saves.
- **Stricter placers.** `furnish.back_to`, `against_wall`, `face` and `gated_door` raise `ValueError` when the wall behind or
  the block under a prop stops short of it. They take the prop's HalfBlock or Offset variant when one fits.
  `double_door` turns to the side that seals, and raises when neither does. Junk and loose loot stay off half blocks. A build script
  that ran before can stop here, with the fix in the message.
- New `surfaces` module: where a shape's surface is in its cell, and where a prop, door or window pane sits in its own.
- Run `7dtd-kit install-skill <agent>` after updating: the furnishing reference covers it. The next `poi design` measures
  vanilla again, which takes a few minutes.

## 0.18.2 (2026-12-24)

- Fixed: `poi design` missed a mod's working station when its C# class inherits from a generic class
  (`MegaBench : Bench<int>`), is a generic class itself (``Class="MyMod.Bench`1[System.Int32], MyMod"``), or moved to
  another DLL that the first one points to. A long-running MCP server could also keep reading an old DLL after a
  rebuild with the same size and time.

## 0.18.1 (2026-12-24)

- Fixed: `7dtd-kit client play` hosted its local game online, with a lobby your Steam friends could see and join. It now
  runs offline. An agent that needs a second client in that game can pass `online: true` to the bridge's `game_load`.
- Fixed: on native Windows the agent's client shared the game's saved settings with yours, so it could mute your game and
  change which save Continue opens. It now keeps its own in its user data folder. It asks you to accept the game's EULA
  once more there, as its settings start fresh. Clients on Linux already had their own.
- Fixed: after a `poi mesh`, `client play` with a new save loaded it as an editor world, with nothing moving, and timed
  out with the main menu open.
- The AgentBridge is now 0.1.3. The agent's client gets it by itself; `7dtd-kit status` says where else to update it.

## 0.18.0 (2026-12-23)

- Scripted POIs get as many zombies as vanilla's. The loot-room fight was counted as its biggest single sleeper volume,
  and zombies that vanilla spawns from scripts weren't counted at all. `sleeper_plan` now aims for a loot-room fight of
  3, 4, 6, 8 and 12 for tiers 1 to 5 (was 3, 3, 4, 5, 7) and a tier 5 total of 176 (was 110).
- New: `7dtd-kit poi edit rebalance-sleepers <src> <out>` does the same for a finished POI. It raises the loot-room fight
  and the total within the spawn spots, adds spots on free floor, gives generic tier 4 and 5 loot rooms vanilla's tough
  mix, and changes nothing else.
- New: `Builder.sleeper_volume(link=)` makes volumes wake together, as vanilla does for its big fights.
  `sleeper_total(tier, floor)` gives the total for a building's size.
- `poi design` counts linked volumes and scripted waves in the loot-room fight, and warns with `few-sleepers` when a POI
  has fewer than nine in ten vanilla ones of its tier.
- A script whose rooms can't hold a tier's usual total gets a plan for what they hold, down to what nine in ten vanilla
  POIs have (131 in tier 5). Below that `sleeper_plan` stops: add spawn sites, or pass `total=`.
- Fixed: `poi edit` turned the blocks of a prefab in the older version 17 format (166 vanilla POIs) the wrong way. It now
  refuses them: save the prefab once in the game's editor, which writes the current format.
- Run `7dtd-kit install-skill <agent>` after updating: the flow reference covers it.

## 0.17.0 (2026-12-23)

- New: `7dtd-kit poi mesh <prefab>...` (MCP `poi_mesh`) builds a POI's distant mesh, the `.mesh` file the game shows
  from far away. The agent's hidden client opens the Prefab Editor, converts a copy and puts the `.mesh` beside your
  prefab, or in `--out`. It takes about a minute to start, then a few seconds for each POI, and a folder does every POI
  in it. A mod's own blocks are drawn too. Your own game must be closed. It never changes the prefab, or the game's
  files, and the editor runs offline, so no lobby shows on Steam.
- It keeps signs, which the game's own `prefab convert` command loses. On 24 vanilla POIs the buildings match the
  game's meshes, though two have some flat squares split along the other diagonal, and so do the signs, except in one
  whose shipped mesh is out of date.
- `poi lint` warns when a `.mesh` is older than its blocks, and says how to build one.
- Fixed: `client play` could stop at the EULA window the game opens for a moment on every start, though the player had
  accepted it.
- Run `7dtd-kit install-skill <agent>` after updating: the POI reference covers it.

## 0.16.1 (2026-12-23)

- Fixed: `poi design` now recognises a mod's workstation that uses its own C# class (#139), such as
  `Class="MyMod.AdvancedWorkbench, MyMod"` inheriting the game's `BlockWorkstation`. Before, one in a trader or any
  other POI got no `trader-working-station` or `live-workstation` finding. The kit reads what the class inherits from
  in the mod's DLL, also through another mod in use, and needs no .NET or decompiler for it.
- Still left: a class that inherits through a generic parent (`Bench<T>`) isn't recognised.

## 0.16.0 (2026-12-23)

- `poi design` checks that a trader's workstations can be looted, as in vanilla. All 5 vanilla traders have a busted
  workbench, forge, cement mixer and chemistry station, and none has a working one. In a prefab with `TraderArea`:
  - `trader-working-station` (error) flags working stations and collectors, including a mod's station that makes no
    heat, and names the lootable block to swap in, such as `cntWorkbenchBustedRandomLootHelper` for `workbench`. It
    takes the place of the `live-workstation` warning there.
  - `trader-empty-station` (warning) flags `cntCollapsedWorkbenchEmpty`, the wreck with nothing to search.
- Run `7dtd-kit install-skill <agent>` after updating: the furnishing reference covers it.

## 0.15.8 (2026-12-23)

- Fixed: a parapet behind a rooftop unit no longer reads as roof (#130). A unit in a parapet's corner, or one wide
  enough to break up the deck, hid the deck from the parapet beside it, and those cells counted as roof. The scan now
  lets the deck run on under a unit up to six cells long either way. The unit's own top still counts as roof over a
  room.
- Still left: some of the parapet near a unit more than six cells long, one no higher than the parapet, or a hollow
  one, still reads as roof. Two layouts read worse than before (#136): a roof strip up to three cells deep in front of
  a rooftop wall with windows can turn to wall, and caps on a parapet's corners above a lower roof can turn to roof.
- Vanilla barely moves. Roofs lose 282 cells (0.08%) in 76 POIs, nearly all copings, rails and trim on flat roofs,
  and outside walls gain them.

## 0.15.7 (2026-12-22)

- Fixed: `xml-check` no longer mixes up errors and warnings when a `<conditional>` decides whether the game can read
  `blocks.xml` (#128). Some conditions can't be told offline, such as `gamepref('GameDifficulty') == 0`. The check now
  reads the file with all of those applied and again with none. A stop both ways is an error, and a stop one way only
  is a warning that says which. Before, a conditional that edits a block or sits in an included file gave an error for
  a mod that loads, and a conditional stop hid a later one that always happens. A block that fails in an `<else>`
  wasn't reported at all. A condition the kit can tell, such as `mod_loaded()`, now gives an error instead of a
  warning when its branch fails.

## 0.15.6 (2026-12-22)

- Fixed: `mod load-check` no longer fails for every mod when Epic refuses the server's login (#133). Its throwaway
  server now starts without Epic Online Services, which loading a mod doesn't need. A server you keep, with
  `--instance` or `--keep-running`, still logs in. If that login fails, `mod load-check` and `server start` now say
  so in `hint` instead of leaving it in the log.

## 0.15.5 (2026-12-22)

- Fixed: full-block paving between an open shed's posts and a lot wall no longer pulls the wall into the building
  (#125). Take a pavilion with rafters reaching over a concrete lot wall, and a row of `concreteShapes:cube` paving
  between them. The wall read as outside wall. Now it is lot, as it is with paving plates. A knee wall against the
  posts and a wall that reaches the rafters still belong to the building.
- Still left: a wall under rafters that roof the air, such as full blocks, still counts as building wall. So does a
  lot wall joined by paving of half blocks, paving two or more blocks high, or paving sunk level with the ground in a
  prefab with one ground layer. A knee wall that meets the shed's posts only through a course one high on the ground
  now counts as lot, since it's the same shape as a lot wall joined by paving.
- Vanilla barely moves. Outside walls lose 95 cells (0.01%), mostly counters, planters and trim on the lot, and lot
  gains 167 (0.05%), in 36 POIs.

## 0.15.4 (2026-12-22)

- Fixed: more parapets over a closed room read as outside wall instead of roof (#123). A coping on the parapet, or
  ground outside that comes a block or more up the walls, used to leave most of it as roof.
- Fixed: a shed roof's wedge courses beside a flat deck over a room stay roof. Some used to read as wall.
- Still left: a rooftop unit in a parapet's corner, or a wide one near it, still leaves some of the parapet as roof
  (#130). So does a sloping coping. A closed low gable two or three cells long beside a flat roof still loses roof
  cells to wall, because at that length it has the shape of a parapet.
- Vanilla moves a little. Roofs lose 1,224 cells (0.34%) in 153 POIs, nearly all copings, rails and trim on flat
  roofs, and outside walls gain them. Shares in `poi palette all` move by 0.5 points or less.

## 0.15.3 (2026-12-22)

- `xml-check` now catches a composite block with no features (#124). A block whose `Class` is `CompositeTileEntity`
  and that has no `CompositeFeatures`, or an empty one, makes the game stop reading `blocks.xml` there. Every block
  after it goes missing and the client hangs on the loading screen. Features a block inherits count, unless its
  `Extends` leaves them out with `param1`. The check quotes the error the game throws.

## 0.15.2 (2026-12-22)

- Fixed: `xml-check` and `mod load-check` now order mods by folder name the way the game does (#120). The game
  sorts names with Mono's culture compare, where hyphens and apostrophes only break ties. The kit sorted plain
  lowercase text, so it put `0-SCore` before `0_TFP_Harmony` while the game loads them the other way round. When
  one mod patched something the other adds, the check could report an error the game never hits, or miss one it
  does. The kit now copies the game's compare for names in printable ASCII, checked against the game's own
  runtime. Other characters still sort in a fixed order, but only roughly the game's.

## 0.15.1 (2026-12-22)

- Fixed: rafters reaching out over a free-standing wall no longer pull the wall into the building (#101). Take an
  open pavilion with rafters running two cells past its roof over a concrete lot wall, with four cells of air
  between them. The wall read as outside wall and gave the pavilion 7.7% bare concrete. Now it is lot, as it is
  with no rafters. Structure that joins a shed's roof used to bring its whole column into the building. Now a
  cell in those columns joins only when solid structure in those columns connects it to the roof, face to face.
  Paving plates on the lot don't count, so they don't pull the wall in either. A two-thick shed wall, the wall
  under its windows, a knee wall against its posts, a facade rising past the roof and an eave stepping down read
  as before.
- Still left: a lot wall joined to a shed's posts by full-block paving still counts as building wall. Rafters that
  cover the air under them, such as full blocks, count as an eave, and a wall under an eave is still a building
  wall. A barred-window corridor still opens when the partition behind it stops below the top row of bars (#100).
- Vanilla barely moves. Outside walls lose 194 cells (0.02%), mostly kerbs, slabs and fences under eaves and
  trim, and lot gains 249 (0.07%). 64 POIs change. Plain-cube shares in `poi palette` move by 0.1 points or less,
  and only industrial's bare concrete median moves, 12.0 to 12.1. Graded POIs stay at 852, and one `poi design`
  line moves by 0.1 points.

## 0.15.0 (2026-12-21)

- New `poi design` checks from a player walking a scripted fort. Each was run over all 1,105 vanilla POIs and tuned
  until vanilla rarely trips it:
  - `post-cap-off-centre`: a narrow piece off the centre of a post's top, sticking up in the open, such as a pole
    in one corner or a half-depth `cubeQuarter`. A post is a column two or more cells tall of full-width blocks, on its
    own or in a pier of up to four. Full-width caps (`pillar100`, a cube) and centred ones (`pillar50`) pass. So do
    masts over two pieces tall, coping and rails that join the next piece, and a post under a roof plate. Vanilla:
    11 of 1,105 POIs, 1 of the 387 tier 1-3 quest POIs.
  - `floating-on-slab`: a block standing on a plate laid flat or a bottom half block, with a gap of 0.3 or more
    you can see from the side. Shape blocks count when neither they nor anything solid they touch at their level
    stands on a full block. Props count when vanilla always rests them on something. A slab with nothing on it is fine, and so is a ceiling's plate. The check fires
    for one block or three props. Vanilla: 30 of 1,105 POIs, 8 of 387.
  - `banded-paint-on-stairs`: paints 16 Log_cabin, 125 Wood_barricade, 57, 88, 141 and 177 on a stair's steps,
    where the planks or stripes stack up the flight. Vanilla has them on 12 stair blocks in all its POIs, and the check
    trips 3 POIs, 1 of 387. The other banded paints (94 Concrete_trim, 49, 87, 51, 178, 39) are common on vanilla stairs,
    so they're left alone.
- `banded-paint-on-column` now also flags 16 Log_cabin and 125 Wood_barricade, but only on a free-standing post with
  nothing full-width beside it. They don't go into the general list: vanilla runs them up log-cabin corners and door
  jambs 102 times in 32 POIs, which would trip 22 of 387 tier 1-3 POIs instead of 1, but never up a free post.
- `Builder.stamp` says when a kept cell leaves part of the stamp hovering. With `replace=False`, a cell where the part
  has a block keeps what was there. When that block doesn't reach the top of its cell (a roof's plates, a bottom half
  block, a prop, water), the part's block above it now shows up in the result's `floating` list. The result also gets
  a `warning`, and stamp raises a `UserWarning`. Existing callers work unchanged.
- New `sign-letters-off-board`: `signLetter_*` letters whose board doesn't reach the face they sit on (a sheet at
  the far side of the next cell, or air), so they float off it in game. Vanilla mounts all but 2 of its 679 letters on
  something that touches them, so it fires from 3.
- New `hung-off-ceiling`: a ceiling fixture with air, or a plate at the top of the cell, over it, so its hook or rod
  ends in mid-air. It covers the props vanilla hangs from something in 97% or more of placements: ceiling lights,
  pendant and industrial lamps, lantern 4 and hanging ferns. They're in a new `hangs` list in the fronts table
  (`poi facing --rebuild` measures what's over each prop). Vanilla: 4 of its 5,443 hung fixtures, in 2 of 1,105 POIs.
- New `ladder-over-stairs`: a ladder or a rail of rungs (`ladderRails`) in the two cells over a flight's steps.
  Rungs don't stop movement, so the walk checks passed one that stood across a stairway in game. Vanilla: 3 of 1,105
  POIs.
- Fixed: `Builder.save` (and `poi edit blend-terrain`, `terrain-gap`) now blend the floor slab under a doorway or an
  open building front where it meets the yard's terrain. Those cells are marked inside, so they were skipped and kept
  air density, and in game the dirt dipped away from the sill. The terrain side still has to be outdoors.

## 0.14.23 (2026-12-21)

- Fixed: a parapet over a closed room no longer counts as roof (#108). On a 16x16 box with a parapet three wide
  round its roof, 96 of the 156 parapet cells were roof and now none are. The scan called any slab with the sky
  above and a room somewhere under it a roof. Over rooms it now leaves out a parapet: a band up to three wide on a
  level deck six cells across, whose outer side drops past the slab it stands on to the open air, and whose top
  runs on three cells or more along the band. Pitched and mansard courses over attics step down onto the next
  course or into the attic, and a short gable beside a flat roof is only a cell or two across along its ridge,
  so they stay roof.
- Fixed: a wide parapet with a coping on its inner ring, or a rooftop unit near it, no longer reads partly as roof
  (#109). On a 16x16 deck these left 28 and 12 parapet cells as roof, and now none. A parapet's corner now fills
  in under the coping's corner too. Beside a parapet, six cells of level deck now count on under a rooftop unit
  the scan already sees standing on the deck.
- Still left: a rooftop unit right against a parapet's inside corner, or one too wide to read as standing, still
  leaves parapet cells as roof, as before. Over a closed room, a coping on a three-wide parapet leaves 52 to 56
  cells as roof (96 before), and a rooftop unit near a two-wide parapet leaves 12 (52 before). A closed low gable
  only two cells long beside a flat roof loses its 4 ridge cells.
- Vanilla's roofs lose 0.25% of their cells (899), which now read as top course or outside wall. Most are copings,
  railings and parapet tops on flat roofs. `house_old_mansard_07`, `church_01`, `house_old_pyramid_01`,
  `remnant_hotel_01` and `cabin_20` keep every roof cell. Plain-cube shares in `poi palette` move by 0.2 points or
  less, bare concrete by 0.1, and graded POIs stay at 852. The `poi design` lines move by a point or less. The
  vanilla cache is measured again on first use, about 5% slower than before.

## 0.14.22 (2026-12-21)

- Fixed: the kit reads ModInfo.xml the way the game does (#113). It now decodes the file as UTF-8, or by its byte
  order mark, and ignores the declared encoding. A UTF-32 file with a BOM used to fail the check while it loaded in
  game, and an encoding like `shift_jis` crashed `xml-check` and the POI tools. A file declaring XML 1.1, or a
  UTF-16 file with no byte order mark, now fails the check, as the game skips it. A Version like `².0` no longer
  crashes the POI tools, and one with a part past 2147483647 now counts as no version, as in game.
- Fixed: `mod load-check`'s offline check now orders mods the way its server loads them, by folder name (#104).
  It used to order them like the client, with mods in your Mods folders first, so it could report a block
  `Extends` error the server didn't have. Plain `xml-check` still orders mods like the client.
- Fixed: `xml-check` now applies the patches of a mod and its dependencies in the game's load order (#119). It used
  to apply the checked mod's patches last, so a patch that runs before a dependency's in game could report that its
  xpath matches nothing. If you pass dependencies that load after your mod, the check now sees what the game sees.

## 0.14.21 (2026-12-21)

- Fixed: `xml-check` no longer says the game stops reading blocks.xml at a block whose last Extends has a `class`
  attribute and names a missing block (#105). The game's drop copy only reads Extends properties without `class`,
  so it never sees that one. The POI tools now agree with the game about which blocks exist in that case too. No
  vanilla block or known mod is affected.

## 0.14.20 (2026-12-20)

- Fixed: a kit update now rebuilds the config the POI tools read with your mods loaded (#112). That folder was only
  rebuilt when a mod or game file changed, so after an update that changed how patches apply, the old result kept
  being used. A mod the game skips could still count as loaded, for example. Now it is also rebuilt when the kit
  code that applies the patches changes. That takes well under a second per mod set. A running MCP server keeps
  using the code it started with, so restart it after updating.

## 0.14.19 (2026-12-20)

- Fixed: the vanilla caches no longer go stale or get shared between checkouts (#111). The vanilla tables and
  `poi design`'s bands were keyed on the game build and a counter someone had to bump by hand, and `tier-spec` on the
  game build alone. Now each is keyed on a hash of the kit files it is measured by too. An upgrade that changes the
  scan measures vanilla again on first use (a minute or two, plus a few minutes for each tier's design band), and
  two branches with different scan code each keep their own files. The figures themselves don't change. Cache files
  from older versions are left in the cache folder (`<cache_dir>/poi`) and can be deleted.

## 0.14.18 (2026-12-20)

- Fixed: `xml-check`, `mod info` and `mod load-check` refuse a ModInfo.xml the game ignores (#103). Before, they
  only wanted a `Name`, so a mod with just `<Name>` and `<Version>` passed `xml-check`, and the game then skipped
  it and loaded none of its patches. Now they fail with the line the game logs, before any server boots. That
  covers a missing or empty `DisplayName`, a `Name` with anything but letters, digits, `_` and `-` (such as a
  space), a missing, empty or doubled `Name`, and the legacy `<ModInfo>` layout. A missing or bad `Version` still
  passes, since the game only warns about it.
- The POI tools apply the same rule to the mods they load blocks from. A mod the game skips no longer counts for
  `mod_loaded()`, and its patches are left out. Before, the kit applied them, and a mod without a ModInfo.xml at
  all counted under its folder name.

## 0.14.17 (2026-12-20)

- Fixed: the POI scan tells a capped canopy from a parapet (#73). A 16x2 walkway canopy with a plate cap over its
  slab had no roof at all. Its cap is roof now, except the four cells over the corner posts. A parapet two or three
  blocks wide round an open deck no longer counts as roof, and neither does one with a coping on it. On a 16x16
  deck with a parapet three wide, 56 brick cells were roof and now none are, and the deck is all roof. A parapet is
  a band up to three wide on the slab its deck's open air lands on, with air dropping past the slab on its other
  side. The deck can be soil in a bed on the slab. A wall, sign or rooftop unit with the deck on both sides stands
  on the roof too, and so does a ledge between a wall going on up and the drop. A cap has air dropping past
  the slab on both sides, so it stays roof. A pitched roof's courses run into the next course up, and the slopes
  either side of its ridge are no deck, so all of it stays roof.
- Fixed: a porch roof is roof again when the porch is open (#99). Next to the rooms, the scan only counted a slab
  as roof with indoor air under it. So when 0.14.13 opened the porch walkway in `remnant_farm_02`, 24 cells of the
  farmhouse's eave course turned into top course. Sheltered air two deep right under a slab now counts too, such as
  a porch, an open hall or a garage deck. That includes an overhang two cells deep, like the rest of that eave
  ring and `house_old_pyramid_01`'s. A one-cell eave stays top course, because its air has the sky beside it or
  the air under a roof at another height past it. A sign over a deck or a canopy stays wall, since it covers none
  of the view up.
- A parapet over a closed room still reads as roof, as before (#108). So does part of a wide parapet with a
  coping on its inner ring or a rooftop unit close to it (#109).
- Vanilla's roofs gain 6% of their cells, mostly slabs over open halls and garage decks next to rooms that had no
  part at all before. The top course loses 1.7%. Graded POIs (852) and bare concrete move by half a point or less.
  The `poi design` lines move by under 2.5 points, most in the low end of the top course (tier 2 p10 90 -> 87) and
  the roof (tier 0 p10 58 -> 60). Houses' roofs are 9% plain cubes (was 8%) and their outside walls 40% (was 41%).
  `poi pack` flags the same families. The vanilla cache is measured again on first use.

## 0.14.16 (2026-12-20)

- Fixed: a shape that reaches into the cells around it no longer reads as a full block when it fills only part of
  its own cell (#95). `arch3mFull` fills its cell only above half height, but its whole mesh measures just over one
  cell, so the POI scan read it as a solid cube. A painted `catwalkV1RailSingle` beside one lost the 40% of its west
  face drawn from its north slot. It keeps it now. Eight shapes move from full block to part: `arch3mFull` and the
  destroyed and half 3x3 trap blocks (`cube3x3x1Destroyed`, `looseBoardsTrapBlock3x3Destroyed`, `...Half`,
  `...HalfOffset`, and the same for `looseConcrete`). The whole 3x3 trap blocks and `cubeTileBroken` fill their own
  cell and stay full blocks, as do all the cubes. Mod shapes follow the same rule.
- Vanilla's figures barely move. Graded POIs, bare concrete, the `poi design` lines and `poi pack` families read
  exactly as before. Full-block materials move by 1 point or less, mostly in the top course of outside walls, and
  `poi shape arch3mFull` now counts the arch beside it as a shape, not a full block. The vanilla cache is measured
  again on first use.

## 0.14.15 (2026-12-20)

- Fixed: `xml-check` (and the offline half of `mod load-check`) now reads each `Extends` in blocks.xml the way the
  game does, in order (#87). A block may extend a shape variant such as `concreteShapes:cube`, which it used to
  report as unknown. A shape's `Extends` is now checked too. The game reads it again for each family whose filter
  takes the shape, and eight vanilla families take every shape. So a mod shape whose base block is appended to
  blocks.xml stops the game at `woodShapes` with "Could not find Extends block", and every block after that is
  missing in game. `xml-check` passed that mod. It now names the element the game stops at and says how to fix it
  (put the base before the vanilla families, for example with `insertBefore xpath="/blocks/block[1]"`). A block
  extending one defined further down is caught the same way.
- Fixed: `xml-check` also catches a block named without a `:` that extends a shape variant or a `VariantHelper` (#87). It
  inherits the variant's `AutoShape`, and `Block.Init` throws on it, so blocks.xml stops there too. Add
  `param1="AutoShape"` to the `Extends`, or give the block `<property name="AutoShape" value="None"/>`. A stop at a
  block or shape a mod adds inside a `<conditional>` is a warning, since the kit can't always tell which branch the
  game takes.

## 0.14.14 (2026-12-20)

- Fixed: `poi render`, `poi shapes --rebuild` and the measuring of mod shape models work when the kit runs inside
  another Python project (#94). They ran their UnityPy scripts through `uv run`, which read the folder's
  `pyproject.toml` and refused to start when it asked for another Python (`requires-python = ">=3.13"`). They now
  pass `--no-project`.
- The POI reference quotes the current figure for framed windows (#86). In the median vanilla `residential` POI 69%
  of the window cells have trim next to them (it said 84% of a house's), and in the median `commercial` POI none do
  (it said 14%). The old figures came from an early measure. `poi design`'s `windows-unframed` check is unchanged.

## 0.14.13 (2026-12-19)

- Fixed: road paint and other flat pieces on the ground beside a building no longer count as its outside wall (#75).
  A carport with brick walls and `roadPaintDash` stripes beside them read 12.8% bare concrete and now reads 0%.
  Pieces lying flat on the lot (road paint, sidewalk plates, on the ground or a kerb) are lot now and don't hide the
  wall behind them. Plate floors indoors and coping on a wall stay as they were.
- Fixed: an open shed with walls two thick reads its outer layer as the outside wall (#71). A 12x12 shed with concrete
  outside and a wood lining read 13% bare concrete with a wood bottom course, and now reads 62% with a concrete one.
  A wall counts where structure touching the shed's roof face to face reaches it within four cells, corners,
  stepped eaves and a facade rising past the roof included, while a wall out on the lot near a canopy stays lot.
- Fixed: a walkway between a railing and a wall under an overhang is outdoors (#68). The wall behind it counts as an
  outside wall again, as it does without the railing. A corridor behind barred windows in an outside wall stays
  indoors.
- Bridges, tunnels and culverts (`bridge_*`, `rwg_bridge_*`, `departure_bridge_*`, `perishton_bridge`,
  `perishton_tunnel_*`, `culvert_01`) are left out of vanilla's building figures and `poi design`'s tier bands, and
  `poi design` says it doesn't grade their parts or outside finish (#73). A capped canopy's roof and wide parapets
  on an open deck still read as before.
- The vanilla figures moved a little. 852 vanilla POIs have enough outside wall to grade (was 862: 16 road
  structures left out, 6 new). Bare concrete on outside walls: the median shop or factory 11-12% (was 10-12%),
  downtown 18% (was 17%), and nine in ten POIs of a theme stay under 23-33% (wilderness 31%, was 35%; downtown 42%,
  was 41%). The lot shrank 5% as roof trim, upper-floor facade pieces and decals moved between the walls and the
  lot. At tiers 1-5 the `poi design` lines moved by under 3 points. Tier 0 moved more because `culvert_01` left it:
  nine in ten POIs use 49 shapes or more (was 19). In `poi pack`, `utility_*` (36% in common) is now flagged as alike
  and `cabin_*` (35%) no longer is. The vanilla cache is measured again on first use (about 30 s).

## 0.14.12 (2026-12-19)

- Fixed: the POI tools build a mod's shape variants the way the game does (#84). A variant starts from the block
  its family's `Extends` names, or else the block its shape's `Extends` names, then takes the family's properties
  and then the shape's. Before, a mod shape extending a two-wide block read as one cell wide, so `Builder.put`
  reserved no room for its other half and could export a prefab where it overwrites a neighbour. The tools also
  keep every definition of a repeated name now, as the game does. A family a mod defines twice has the variants of
  both, and a plain block keeps its name when a family by that name follows. Where two definitions make the same
  name, the later one wins. When a mod's `Extends` names a block that isn't defined yet, the game stops reading
  blocks.xml there, and the tools now treat every block after that point as missing too. Vanilla blocks read
  exactly as before.

## 0.14.11 (2026-12-19)

- Fixed: `poi design` and `poi pack` read a mod's shapes by the model the mod gives them (#77). A mod that points
  `cube` at the half-cube model no longer has its cubes counted as plain full cubes. A mod block with `Shape="New"`
  and its own `#@modfolder:` model used to have no geometry at all, so a mod railing hid the wall behind it and a
  mod cube read as part of a block. Now the railing is a screen and the cube a full block. A model one of vanilla's
  shapes draws reuses that shape's figures. Any other model is measured the first time a prefab uses it (a couple
  of seconds, through uv like `poi render`) and cached in `<cache_dir>/poi/mod-shapes.json` until its bundle
  changes. Calls without mods measure nothing and give the same output as before.
- Fixed: `poi pack` names the paints a mod adds. One showed as `paint 250 ?` and now shows its `painting.xml`
  name. The bare-concrete finding in `poi design` names them too.

## 0.14.10 (2026-12-19)

- Fixed: `mod load-check` no longer blames a mod for vanilla errors because its name is a common word (#88). It
  matched the mod's name anywhere in an error, so a mod named `Log` failed on the EOS warnings every server prints
  (`LogEOSTitleStorage`) and on Unity's `Log:Exception` frame, and one named `Block` on `BlocksFromXml.ParseBlock`.
  The name, its DLL names and the names its XML adds now count only as whole names. A stack frame counts only
  when its method's namespace or type is the mod's name or a DLL name, never on Unity's logging frames. A
  `Mods/<folder>` path counts too. The three EOS warnings every fresh server prints are now known noise.
  `errors_mentioning_mod` and `other_problems_in_log` now come from the same test, so an error lands in exactly one
  of them. The check now also catches errors that name an added block after a `:` or at the end of a line, such as
  `Could not find Extends block myBlock`.

## 0.14.9 (2026-12-19)

- Fixed: corner, diagonal and broken screens no longer hide the wall behind them (#72). A broken chain-link fence,
  a corner railing or a diagonal railing in front of a bare-concrete wall read 76% bare concrete and now reads 100%,
  like intact chain-link. A diagonal plate half still hides the wall. Ladders, rail-only catwalks and open frames
  count as screens too. A broken board fence and solid baluster rails hide about 40% of the wall, so they now hide
  it.
- Fixed: sloped roof plates now roof the air under them (#74). A shed roofed with `plateWedge60Tip` or
  `plateWedge60Incline` had no outside walls, and a room under them read as outdoors. Both now read like a flat
  roof. Slope plates, catwalk decks and the underside of stairs keep the sky off too. What counts as a roof now
  follows how a piece is turned, so a plate standing on its edge no longer keeps the sky off the air under it.
- shapes.json has a new `blocks` field: per axis, the share of the view through the cell that a shape's solid
  parts block. The file grows from 594 KB to 642 KB.
- The vanilla figures moved. 862 vanilla POIs have enough outside wall to grade, up from 854. Indoor air rose 9%
  (shops with flat glass skylights, and factories and warehouses under plate or catwalk roofs, gained the most),
  so inside walls, floors and ceilings grew 6-7% and the lot shrank 8%. Bare concrete on outside walls: the median
  house or farm 1-5% (was 0-4%), shops and factories 10-12% (was 10-11%), downtown 17% (was 16%). Nine in ten POIs
  of a theme stay under 22-33% (was 24-31%). The `poi design` lines moved by up to 10 points at tier 0 (10 POIs)
  and up to 6 at tiers 1-5. In `poi pack`, `apartments_*` (34% in common) is no longer flagged as alike. The vanilla cache is measured again on first use (about 30 s).

## 0.14.8 (2026-12-19)

- Fixed: `mod load-check` fails when the game can't load one of its config files (#83). A mod whose block named a
  prefab missing from its bundle broke `blocks.xml`, and then items, recipes, loot and more, yet the check said
  `ok: true`. The result now has `game_data_failed`, listing each file that failed with its first error lines, and
  any entry there fails the check whether or not it names the mod. The log reader also kept only the first line of
  each exception, so the line naming the mod was dropped. It now keeps the whole exception, which lets
  `errors_mentioning_mod`, `server log --grep` and `client log --grep` find text in an exception's later lines. A
  grep hit now shows the whole exception, so the matching line is never cut off.

## 0.14.7 (2026-12-19)

- Fixed: the POI tools read a prefab's .xml properties in any attribute order (#69). `<property value="-2"
  name="YOffset"/>` was skipped before, so `poi info`, `poi design`, the scan and the lint read no YOffset, Tags,
  DifficultyTier or sleeper volumes from a hand-edited or third-party prefab written that way. They now read the
  file the way the game does, and a file that isn't valid XML still reports what it can. Every vanilla prefab reads
  the same properties as before.
- Fixed: `Builder.put` and the other build helpers refuse a block variant the game never makes (#79). A family
  only gets the shapes its `shapes=` attribute allows, so `bulletproofShapes:cube`, or `cube` on a mod family with
  `shapes="Trim"`, used to export a prefab with a block the game can't find. A bare family name like `woodShapes`
  is refused too, since the game only registers its `family:shape` variants. Mods' patches to the attribute and
  to shape tags count. `brickShapes:VariantHelper` and the other helpers are now accepted, so stamping a
  vanilla prefab that uses one (`fire_station_03`, `office_02`) no longer skips it as unknown.

## 0.14.6 (2026-12-19)

- Fixed: `poi render` draws a mod block with `Shape="New"` and its own model (#46). Before, it looked such models up
  only in the game's shapes bundle, so a mod railing with `Model="#@modfolder:Resources/X.unity3d?Railing"` was
  left out of the picture though the game loads it. It now reads the model from the mod's bundle, with the same
  face meshes, rotation and hidden faces as the game's own shapes.

## 0.14.5 (2026-12-19)

- Fixed: the POI tools now see a mod's config the way the game does (#61). Before, they added the blocks a mod
  defines but ignored its changes to existing blocks, shapes and paints. A mod that retextures `concreteShapes` as
  brick made `poi pack` call a concrete POI 100% bare concrete and 0% like a brick one; it now reads the two as the
  same finish, and `poi design`, renders and edits agree. Paints a mod adds in `painting.xml` count too.
- Fixed: conditional patches are evaluated (#46). `mod_loaded` and `mod_version` check the mods in use (your
  `SDTDKIT_MODS` plus the prefab's own mod) by ModInfo Name, and `game_version` checks the installed build. A
  condition that needs a running game (`gamepref`, `serverinfo`, `event`, `time_minutes`, `game_loaded`,
  `has_entitlement`) counts as true. A block inside a patch whose XPath matches nothing is no longer known.
- A mod's block now replaces a vanilla block of the same name, as in game.
- New `7dtd-kit poi config`: where the patched config for `SDTDKIT_MODS` is. A build script run outside the kit
  calls it when mods are set, through the kit its scripts came from.

## 0.14.4 (2026-12-19)

- `poi design`, `poi schemes` and `poi pack` read each outside wall face from every paint slot it shows, by its
  share of the face (#60). A `cubeTrimHalfSplit` band now counts its trim paint on the half it covers: white siding
  over a grey concrete band read 0% bare concrete and the same as a blue band; it now reads 11% bare and 89% alike. A
  window's glass and frame are read from the slots they are drawn from, so paint stored where nothing shows no
  longer counts as bare concrete. Corner roof pieces like `wedge60TipCorner` read their slopes:
  `house_old_tudor_06`'s roof is paint 66 asphalt shingles, not unpainted wood. Poles, door and window trim,
  crown and other pieces drawn from one slot all round are read from that slot at any turn.
- The vanilla figures moved a little. Bare concrete on outside walls: downtown median 16% (was 18%), nine in ten
  downtown POIs under 41% (was 40%). Elsewhere the bands moved by 3 points or less, and nine in ten POIs of a theme
  still stay under 24-31%. 98 of 854 POIs changed main wall finish (unpainted corrugated metal is the main one on
  27, was 37) and 27 their roof. In `poi pack`, most vanilla families read a little less alike, but
  `apartments_*` went from 32% to 36% in common and is now flagged, like `army_*`, `cabin_*` and `warehouse_*`.
  shapes.json drops `split` and `roof_slots` for a per-face `slots` table. The vanilla cache is measured again on
  first use (about 30 s).

## 0.14.3 (2026-12-19)

- `poi design`, `poi schemes` and `poi pack` read more buildings' outside walls. Bars, railings, chain-link and
  other screens you can see through no longer hide the wall behind them: a bare-concrete building wrapped in bars
  read 29% bare concrete and now reads 100%, like the same building without them. Open-front sheds, carports, gas
  station canopies and parking decks now have outside walls (a roofed shed with no front wall had none). A wall
  built on the prefab's edge now has a bottom course where it meets the ground (`YOffset`), so wood siding over a
  brick plinth reports `base: brickShapes` instead of none.
- The vanilla figures moved a little. 854 vanilla POIs now have enough outside wall to grade, up from 842. Bare
  concrete on outside walls: downtown median 18% (was 17%), shops and factories 10-11% (was 9-11%), nine in ten
  POIs of a theme under 24-31% (was 23-31%). The per-part lines `poi design` grades against moved by about 2
  points or less, except the roof line at tier 0 (8 POIs), which rose from 25% to 54%. Run `7dtd-kit
  install-skill <agent>` after updating. The vanilla cache is measured again on first use (about 30 s).

## 0.14.2 (2026-12-19)

- Fixed: two MCP tool calls running at once on prefabs from different mods could read each other's blocks (#62).
  The mod a prefab lives in now stays with the call that opened it, so `poi info`, `poi design`, `poi pack`, renders
  and edits no longer report wrong roles or unknown blocks when another call runs alongside. The kit no longer
  rewrites `SDTDKIT_MODS` in its own environment, and it keeps up to four mod sets loaded instead of reloading on
  every switch.

## 0.14.1 (2026-12-19)

- `poi pack` is fast on large packs. It used to recompute every pair of POIs in each of its 1,000 random vanilla
  packs, so a 349-POI pack took 159 s and an MCP client gave up at 60. It now works out every vanilla pair once
  and looks pairs up: the same pack takes 12.5 s, and the results are exactly the same as before.

## 0.14.0 (2026-12-16)

- New `poi design` checks from player walkthroughs (counters, lighting, appliances, props, doors, roofs):
  - `lights-unlit`: flags POIs whose `Class=Light` lamps are all (or nearly all) switched off (0 of 487 vanilla quest
    POIs; median 36% lit). `Builder.light_on(x, y, z)` sets `BlockLight` meta 3 (`cMetaOriginalState | cMetaOn`),
    since `Builder.put` writes meta 0 (switched off).
  - `hollow-counter-open` and `missing-corner-cabinet`: flags `cntCounterHollowCabinet*` / `counterHollowCabinet*`
    without `sinkKitchen`, `counterMountedSink*` or `cntgasRange*` above their top cutout (0.6% in vanilla), and empty
    inside corners between perpendicular cabinet runs (0.2% in vanilla).
  - `prop-on-floor` upgraded: `poi facing` now distinguishes the walked floor from counters, cabinets and tables, so
    `fronts.json`'s `off_floor` table (and `furnish.face` / `back_to`) catches countertop sinks, gas hobs
    (`cntgasRange*`), soda fountains, coffee makers, microwaves, chemical piles, cash registers, monitors, laptops,
    `radioHam`, control panel tops and wall horn speakers (`loudspeaker` / `speaker`) set on the floor.
  - `prop-floating`: `fronts.json` now records `needs_support` (props vanilla rests on a surface in 99%+ of
    placements); flags resting props over empty air — standing lanterns (`lanternDecorLight*`, `lanternOld_01`),
    control panel tops and shelf items — while allowing hanging (`lanternOld_04`) and wall (`lanternOld_02/03`)
    lanterns. `furnish.face` / `back_to` refuse floating placements.
  - `device-facing-away`, `desk-facing-wall` and sideways microwaves in `prop-facing-wall`: catches monitors, laptops,
    radios, cash registers, microwaves and control panels facing away from their desk's open side (99.7% aligned in
    vanilla) or the chair beside them, microwaves turned 90° sideways against a wall (they face east at rotation 0),
    and desks with their sitting side pushed into a wall.
  - `umbrella-without-table`: flags `umbrellaTable*` over air, terrain or a plain floor cube without a table
    underneath (`furnish.face` / `back_to` refuse it too).
  - `exterior-door-no-steps`: flags ground-level exterior doors opening onto a 1-2 block drop outside with no steps or
    porch (0.2% in vanilla).
  - `weak-gated-door`: flags switch- or key-rack-gated doors of <= 100 HP (glass, screen, sliding or closet leaves)
    that break in one or two hits (2.5% in vanilla).
  - `live-workstation`: flags live heat-generating player workstations/collectors (`cntApiary`, `cntDewCollector`,
    `workbench`, `chemistryStation`, `forge`, `cementMixer`, `campfire`; 0 of 1,105 vanilla POIs) that attract
    screamers.
- `details.gable_roof` takes an optional `inside_tex=` paint word to paint the inward face of both gable-end walls
  with interior drywall so exterior siding doesn't show as slivers inside an attic or loft.
- Skill references (`poi-furnishing.md`, `poi-flow.md`, `poi-design.md`) updated with all of the above. Run
  `7dtd-kit install-skill <agent>` after updating.

## 0.13.0 (2026-12-15)

- POI outsides are themed instead of grey concrete. `7dtd-kit poi schemes <theme>` (MCP `poi_schemes`) lists how
  each vanilla POI's outside walls are finished: the material and paint of each finish most used first, the bottom
  course and the roof, and how much of the walls is bare concrete. `--material wood` keeps POIs whose main or
  second finish is that material.
- `poi design` reports `outside_finish` and `outside_bare_concrete_pct`. It flags `bare-concrete-outside` when the
  outside walls show more bare concrete than nine in ten vanilla POIs of the theme and over 20%. Vanilla houses and
  farms show a median of 0-4%, shops 11% and downtown 17%. A recent scripted pack ran 27-96%.
- `7dtd-kit poi pack <folder or prefabs>` (MCP `poi_pack`) shows a pack's outsides side by side and holds them
  against random packs of vanilla POIs of the same size and themes, by the texture each wall face shows (every
  bare-concrete paint counts as one).
  `pack-looks-alike` flags POIs that share more of their walls than 99 in 100 vanilla packs and over 35%, and lists
  the most alike pairs. `pack-shared-finish` names a finish more of them are built in than 99 in 100 vanilla
  packs. Of nine vanilla POI families, only `army_*` (rust black throughout) trips either.
- `furnish.broken_wall` keeps the paint each side of a wall block showed on the broken piece, and breaks a `woodShapes` wall into
  `woodHalfDestroyed*` pieces. A hole in a painted wall used to leave a ring of unpainted grey concrete (an
  unpainted brick wall still breaks into concrete pieces unless you pass `wreck=`).
- `references/poi-design.md` has a new "Outside finish" section. It covers choosing a main and second finish, trim
  and a roof per theme, building in the material the paint shows, and giving each POI in a pack its own main
  finish. Run `7dtd-kit install-skill <agent>` after updating. The vanilla cache is measured again on first use (about 30 s).

## 0.12.7 (2026-12-15)

- The skill treats `poi design` findings as part of done: fix each, or quote it to the user and ask. Being under
  the tier's band for shapes, non-cube walls or wall decor is never put down to a preference the user didn't
  state, and a new POI is designed from the brief rather than adapted from an earlier one in the workspace. Asked
  why it did something, the agent gives the real reason.
- `references/poi-design.md` is split into `poi-design.md` (workflow, shapes, trim, signs, paint, outside),
  `poi-flow.md` (route, fights, loot room, gated doors, stairs, walked in game) and `poi-furnishing.md` (facing,
  furniture, dressing). Codex cut the single 53 KB file in the middle, so its agents never read the sleeper-wake
  and loot-room guidance. A test keeps every skill file under 28 KB. Run `7dtd-kit install-skill` after updating.

## 0.12.6 (2026-12-14)

- `loot-room-from-outside` keeps the loot room to head height over its own floor, and a step below it, so a plate
  or sheet roof right over a low stash room is not loot room (vanilla: two army-camp tents and a checkpoint hut no
  longer reported from their roofs; a western store's upstairs room reached from an outside stair now is).
- Rooms are found in a prefab that marks only its floor blocks as inside (most marked cells solid), from the air
  over those blocks (plates laid over them included), and the containers standing there count as indoors.
  Prefabs that mark the air, as vanilla does, find the same rooms as before: no vanilla POI's rooms change.

## 0.12.5 (2026-12-14)

- `loot-room-from-outside`:
  - The loot room stops at its own floor's height, so a loft or roof over it is not loot room.
  - A space past an arch that adjoins a room already found (a split-level gallery's landing) is part of that room,
    not a second one.
  - Inside marks on a floor count for the air over it, so a cell under a roof on a marked floor is a step indoors
    (vanilla leaves entry bays and doorways unmarked).
  - A landing between two rooms is a room of its own.
  - A room on floor plates is walked a block below where it is recorded.
  - Vanilla: 39 POIs reported before, 37 now. A roof over a fast-food kitchen is no longer reported. Two ways in
    that counted unmarked entry bays as outdoors now run past the 15 indoor steps. A dock shack's door straight
    into the stash room is reported.
- `door-walked-round`: a chain-link piece at a diagonal roll-up gate's panel end is judged by the edge its rotation
  puts it on, at any height of the fence. That covers which way a pedestrian gate's leaf faces, and a top rail
  above the bottom two layers.

## 0.12.4 (2026-12-14)

- `door-walked-round` sees a diagonal roll-up gate as its panel, not its whole 4x4 footprint: the triangles either
  side are open, so a squeeze past a panel end that no wall meets is found. It searches from every cell beside the
  panel, not just the first, and a fence at the panel's end meets it only with its rail on the edge the panel
  reaches. The vanilla gates still all pass.

## 0.12.3 (2026-12-14)

- `loot-room-from-outside` finds more arches: an arcade of up to three openings between one-block piers (each
  two or three wide, so a row of posts isn't one), and an opening over a step (or with furniture beside it at
  floor level). A gallery whose way in is an open doorway no longer turns the loot room into the few cells round
  the stash: the room is found again from the cells marked inside. The `rooms_before_loot_from_outside` figure
  counts the spaces past an arch. Vanilla: 36 POIs reported before, 39 now (a store's side door into the stash
  room, a garage's stash side of a colonnade, and a cave mouth into the loot cave, all now checked).

## 0.12.2 (2026-12-14)

- `door-walked-round` checks diagonal roll-up gates (`rollUpGate4x3DiagonalWhite`): the walls of a yard must meet
  both ends of the panel, which runs corner to corner of the gate's 4x4 footprint. The route walker no longer
  walks through one either. All 15 vanilla gates with somewhere to stand beside them pass.

## 0.12.1 (2026-12-14)

- `loot-room-from-outside` ends the loot room at an open arch (one with a lintel, between wider spaces) and at
  walls the old flood climbed over: a hall or barn joined to the stash room is a room on the way, so a door into
  it is no longer reported as a shortcut. A building the old flood ran right through is now checked (a diner's
  back door into the kitchen with the stash), and traders are skipped. Vanilla: 40 POIs reported before, 35 now:
  seven false reports gone (a pocket or hall the old flood reached over a wall or through an arch), two new.

## 0.12.0 (2026-12-14)

- POI scripts and checks know blocks that mods add. `Builder`, `fronts` and the other scripts read the mods named
  in `SDTDKIT_MODS`; a prefab kept inside a mod folder brings that mod's blocks to `poi design`, `poi render` and
  the other `poi` commands without it. Renders draw a mod's props from its own asset bundles. Before, placing a
  mod's prop failed with "unknown block" and renders left it out.

## 0.11.4 (2026-12-14)

- `exterior.fence` checks that no two pieces claim one cell before it builds anything, so two wide custom gates
  that overlap are refused instead of leaving half a fence.
- `door-walked-round` follows a drop into a yard (a way past a locked gate off a ledge), searching from both sides
  of the door, and steps up only onto blocks, not onto furniture; a door standing in front of a blank wall is
  `door-in-the-open`.
- `fence-corner` passes a driveway left at an outside corner (two posts facing across it); `exit-sign-off-doorway`
  no longer counts a door in a partition at right angles to the sign's wall.

## 0.11.3 (2026-12-14)

- `loot-room-from-outside` finds the way in with the fewest steps indoors: a courtyard reached through a short
  passage is a way round however far across it is.
- `furnish.walk` takes `cost=` (0 or 1 per cell) and then takes the cheapest way to each cell.

## 0.11.2 (2026-12-14)

- `cramped-room`: one-high shelving you could step onto counts as shelving again (a raised level is floor only
  where it's wide enough to stand on, and a tier stays floor under its row of seats), and a low room beside a
  double-height hall is no longer joined to it through the air over its ceiling.
- `glass-cube-windows` and `window-mixed-glazing` follow a glazed bay round both of its turns to the wall.

## 0.11.1 (2026-12-14)

- `cramped-room` finds rooms by the air over head height, so a room packed with block shelving is one room with
  narrow aisles rather than a scatter of small floor patches it used to skip, and a room two cells high counts its
  one-high shelving. Raked tiers, steps and platforms reached a step at a time stay floor, and auditorium seating
  rows are left to the seating checks.
- `glass-cube-windows` and `window-mixed-glazing` need a jamb that runs up past the glass, so a display case
  between two short uprights is no window, and a glazed bay that turns a corner still counts.
- `prop-hung-on-door` looks up a roll-up door's full height; `door-walked-round` and `loot-room-from-outside`
  walk catwalks built from flat plates over open air; `bathroom-no-floor` checks restrooms of urinals and sinks.

## 0.11.0 (2026-12-14)

- `poi design` checks more of what a player walking a POI notices (calibrated on 487 vanilla quest POIs):
  single doors set side by side where a double door belongs, a candle, lamp or TV hung on a door, furniture
  standing in a door's way, rails floating over a mat laid as a flat plate, bathrooms with no floor left, glass
  cubes used as windows and openings that mix them with framed panes. `cramped-room` counts shelving built from
  solid blocks as furniture.
- The route walker steps onto plates laid flat (a roof's surface, a mat) as floor; before, it read them as a step
  up, so a door onto a flat roof looked out of reach and `loot-room-from-outside` missed a ladder up to the loot
  room's roof door.
- `furnish.double_of` names the game's double door for a single door's make and `furnish.double_door` puts one
  across two cells. `face`, `back_to` and `hang` refuse the cell in front of or behind a door (`furnish.door_way`).

## 0.10.0 (2026-12-13)

- `poi lint` errors on a town POI whose footprint isn't exactly 25x25, 42x42, 60x60 or 100x100: world
  generation only fills town lots with prefabs their exact size, so such a POI never spawns. It also flags a
  countrytown POI without `nodiagonal`: every country-town lot asks for that tag or `diagonal`.
- `poi design` checks what a player walking a finished POI notices: props in front of windows, TVs and
  pictures over doors, clocks hung low, exit signs off a doorway, chain-link fences doubled, with corners that
  don't join or with gaps, doors with no wall beside them or a way round them, rooms filled wall to wall, and a
  loot room you can walk to from outside without going through the building. Calibrated on 487 vanilla quest POIs.
- `exterior.fence` lays a chain-link fence along a path with corner pieces, posts, gates and openings. Chain-link
  panels sit on one edge of their cell (checked in game), which is why straight runs meeting at a corner leave a hole.
- `furnish.exit_sign` hangs an exit sign over a door. `face` / `back_to` refuse spots in front of windows (and
  hangings beside or over doors), `hang` refuses clocks below the third cell and the wall over a door, and
  `dress_room` hangs clocks high and nothing on glass. `walk` takes a list of start cells and walks fence cells
  as open but for their panels (`thin=`, `edges=`).

## 0.9.0 (2026-12-13)

- `poi design` compares door controls with 475 vanilla Clear POIs by tier. It flags dense switch routes,
  crowded door approaches, blocked top landings, indoor roof slopes beside windows and upright pianos away from walls.
- `poi design` flags indoor crops on dirt piles, beds away from walls, chairs directly behind each
  other and theater seats outside audience rows. `furnish.face` and `back_to` check the whole headboard.
- `poi design` flags `repeated-room-size` when a plan has 4 or more rooms of 16+ floor cells and more than
  60% of them share one footprint, which no vanilla quest POI does, and reports `room_sizes` and `same_size_room_pct`.
- `dress_room` accepts `keep_clear` for aisles. `gable_roof(skip_inside=True)` keeps overhangs out of marked rooms. Route checks on saved
  prefabs can walk narrow stairs with rails. The skill covers layout variety across a pack.

## 0.8.0 (2026-12-13)

- Rooms in scripted POIs no longer all wake the same way. `prefab_builder.sleeper_wakes` picks "active",
  "attack", "trigger" or "wander" for each planned room to match vanilla's mix for the tier. `Builder.ambush`
  builds a room that spawns when the player walks in and attacks. `Builder.free_channel` finds an unused
  trigger channel. Before this, builds left nearly every room "active", so a careful player could walk up to
  most sleepers at tiers 4 and 5.
- `poi design` reports `sleepers-mostly-active` at tiers 4 and 5 when more rooms are "active" than in three
  vanilla POIs out of four (a warning above nine in ten), and lists the wake types in its stats.

## 0.7.0 (2026-12-12)

- Plan tier 1 to 5 encounters with `prefab_builder.sleeper_plan`. It leaves quiet rooms, varies group sizes
  and reserves the largest group for the stash. `poi design` reports repetitive groups and light loot rooms.
- `poi design` checks for fence panels missing their posts, gaps before a deck and walls at the foot of stairs.
  `stair_flight` checks the approach before building. `hang` and `tidy` keep pictures off the stairs.
- `dress_room` hangs fewer pictures. `face` and `back_to` check adjacent appliances. Set `allow_pair=True`
  for an intentional pair. Saved builds get advice on repeated appliances and picture density.

## 0.6.1 (2026-12-12)

- `poi edit` requires a fresh output base so a new TTS can't inherit another prefab's block map.
- `Builder.stamp` keeps trailer sections that share cells, water, billboard canvases and grass rotations.
  Edits keep local sign references when the prefab name changes.
- `poi design` recognises exit signs, checks stair landings and distinguishes window frames from wall trim.
  Large enclosed loot rooms and sleeper volumes that stop short of the chest now count.
- Shape lookups include uncommon uses and give the correct placement name. Roof palettes read ridge slopes.
  Editing a vanilla prefab in place refreshes the cache. Arch faces and unpainted trim bands are fixed.
- AgentBridge 0.1.2 stops `prefab_place` before clearing trees if a chunk in the lot is being generated.

## 0.6.0 (2026-12-12)

- `poi design` now points out blocked fridges, exposed toilets, gaps and bulky dividers in stalls,
  pictures on stair supports and medicine cabinets at floor level. It also suggests reviewing rooms
  with groups of outdoor benches.
- `furnish.stall_row` builds complete stalls with shared partitions. `face` and `back_to` catch blocked
  fridges and low medicine cabinets during placement. `hang` skips stair supports and `tidy` removes
  decorations hung on them.

## 0.5.0 (2026-12-12)

- `Builder.save` blends exposed paving into flat terrain at ground level. For existing POIs, run
  `7dtd-kit poi edit blend-terrain <src> <out>` to repair the edges without replacing blocks.
- `exterior.py` builds parking rows with flat white lines, wheel stops and accessible spaces, plus sidewalks
  with yellow curbs and brick entrances with bollards. `poi design` reports terrain gaps and raised parking stripes.
- The POI guide shows how to build signs with vanilla letters and give mascots depth without pixel art.

## 0.4.2 (2026-12-11)

More from walking the same tier 1 house, again with a `poi design` check for each:

- Windows hard against a door, a garage wall and a chimney, with no room for the frame's side strip.
  `poi design` reports `window-crowded`; the rule is one wall block beside every window.
- A modular closet on an open bedroom wall is a hanger floating in the room: the block is the inside of a
  reach-in closet. `furnish.back_to` and `face` now refuse one without wall or another closet piece on two sides
  (vanilla: three of four sides in 395 of 409 placements), so a script that did this stops with a message, and
  `poi design` reports `closet-in-the-open`.
- A picture in the gap between a kitchen counter and its wall cupboards. `furnish.hang` now refuses a cell with a
  cupboard or shelf above it, furniture beside it or a door within two cells, `tidy` moves the ones it can, and
  `poi design` reports `hanging-crowded`. Rooms get fewer hangings where furniture lines the walls.
- A tier 1 loot room with thirteen things to search. `poi design` reports `loot-room-overstocked` against the
  tier (tier 1: 5-10, about five stash pieces) and `no-infested-cache` when QuestTags has infested and no
  `cntQuestInfested*` block; `references/poi-design.md` lists what each tier's loot room holds.

## 0.4.1 (2026-12-11)

Fixes from a walk through a scripted tier 1 house, each with a `poi design` check so the next build is told:

- Pictures hung on anything solid: across the open front of a built-in bookshelf, and half a block out from the
  hollow side of a half-thick wall. `furnish.hang` now wants a wall face flush with the picture's cell
  (`furnish.closes`), `tidy` takes down the ones that aren't, and `poi design` reports `hanging-off-wall` (also for a
  picture with nothing behind it).
- Inside window frames stopped half way up where the room had crown moulding, or a cupboard beside the window.
  `details.window_trim` now puts each sill, lintel and side strip in whole or not at all, and a side strip takes
  the crown's cell where a window reaches the ceiling. `poi design` reports `window-frame-cut-short` for a strip
  that stops where something else holds the next cell up the window.
- A modular closet set on the floor sinks its garment bag through it: vanilla hangs it one cell up (on the floor
  in 9 of 619 placements). The fronts table now lists the 151 props vanilla keeps off the floor
  (`fronts.off_floor`); `furnish.face` and `back_to` refuse the floor for them, so a script that did this stops
  with a message saying where the prop goes, and `poi design` reports `prop-on-floor`.
- All the loot was in the loot room. `furnish.dress_room` now leaves a few things to search in every room (trash
  piles, bags, clothes, coolers; `loot=furnish.HOUSE_LOOT` for a house, `loot_rate=0` for none), out of doorways
  and narrow aisles. `poi design` reports `low-loose_loot_per_100_floor` against the tier,
  `no-loose-loot-indoors` and `quest-loot-at-stash` when most `cntQuestRandomLootHelper` blocks stand beside the
  loot room's containers or a hero chest (vanilla spreads them through the building: 4 of 387 tier 1-3 POIs have
  over half of theirs there).
- `furnish.walk` lets the player through props the game lets them through (trash piles, bags).
- The fronts table was re-measured on V3.5; `poi design` re-measures its vanilla band once per tier after
  updating.

## 0.4.0 (2026-12-11)

- POIs stop being boxes of cubes. Under half of a vanilla POI's structure is a plain cube (median 46%); the first
  scripted POIs ran 50-90%. The kit now measures every vanilla POI and gives an agent what it found:
  `7dtd-kit poi palette <theme>` lists the materials, shapes, paints and props vanilla uses in each part of a
  building (outside walls and their top and bottom courses, inside walls at floor and ceiling, floors, ceilings,
  roofs, the lot) for residential, commercial, industrial and six other themes.
- `7dtd-kit poi shape <name>` describes any of the game's ~2,500 block shapes from its mesh (size, where it sits
  in its cell), how vanilla uses it and the rotation for each usual placement; `poi shapes` lists them by use,
  category or part of a building; `poi examples <block> --render x.png` shows one in a vanilla POI. Build
  scripts get `shapes.rot_toward(name, *sides)` / `shapes.rot_facing(name, side)`, which solve a shape's rotation
  from its geometry instead of leaving it to trial and error.
- New `details.py` helpers for build scripts: `window_trim`, `trim_windows` (every window at once), `baseboard`, `crown`, `course` (plinths, cornices),
  `parapet`, `gable_roof`, `put_toward`, `put_facing`. `Builder.stamp(part, x, y, z, turns)` copies in one of the
  game's ~600 ready-made parts (porches, sheds, rooftop clutter, signs, fences); `7dtd-kit poi parts` lists them.
- `poi design` grades detail: `mostly-plain-cubes`, `few-shapes`, one `plain-<part>` finding per part of the
  building plainer than nine in ten vanilla POIs of the tier (each names what vanilla puts there) and
  `windows-unframed`. Its vanilla band is re-measured once per tier after updating (about half a minute).
- Fixes from the first in-game walk of a scripted POI, each with a `poi design` check so the next build is told:
  `furnish.platform` put a rail down the middle of two-wide catwalks (`catwalkV2Rail` has two rails; plates are
  now chosen by where their rails stand, `rail-across-walkway`); wreckage got random rotations
  (`furnish.put_wreck` / `settle_wreckage` turn each piece so its faces agree with what it touches: tall end on
  the standing wall, broken end to the gap, no two pieces in a row repeating an outline; `shapes.fit`,
  `wreck-facing-away`); floor junk landed on stairs (`debris-on-stairs`); two-wide hangings crossed doors
  (`furnish.hang`, `hanging-over-door`). `furnish.tidy(b)` applies all of these to a finished build.
- `Builder.put` is all or nothing. When a two-cell block's second half had no room it raised, but had already
  written the first half; a script that caught the error kept it, and in game the missing half replaced the
  block in its cell: one-block holes in walls beside wide pictures and boards. Rebuild POIs made with earlier
  kits; `poi design` reports `multiblock-overlaps` on them.
- From the second walk: `furnish.rail_opening` rails a stairwell hole on every side but the top step's and
  `stair_flight` uses it; `furnish.hang` keeps hangings a cell clear of window and door frames and `tidy` slides
  the ones that aren't to the middle of their wall; `furnish.blocked_doors` finds furniture parked across a door
  and `tidy` clears it. New findings: `hanging-beside-opening`, `door-blocked`, `stair-opening-part-railed`.
- Sleeper volumes: `Builder.sleeper_volume(trigger="attack" | "active" | "passive" | "wander" | "trigger",
  triggered_by=(channel,))` and `Builder.trigger_volume`. `poi design` flags `loot-volume-wider-than-room`, a loot
  room whose volume reaches into the corridor and so wakes before the player gets to the door.
- AgentBridge 0.1.1: `prefab_place` clears the world's trees and rocks from the lot (they grew through the floors
  of placed buildings) and warns when the lot's chunks already exist, in which case the prefab is not stamped.
  Reinstall it where you test (`7dtd-kit server start` does for instances; `bridge install --to client`).
- `poi design` no longer counts window trim, sills, blinds and curtains as windows when it works out the share
  of broken or boarded ones. Vanilla frames most windows, so its band was too low: tier 3 is a median of 32%
  broken or boarded (p25 15%), not 20%.
- Renders no longer show black wedges and tabs along crown moulding, window sills and other trim. The renderer
  now follows the game's rule for which faces of a shape a neighbour hides (`BlockShapeNew.isRenderFace`), so the
  end caps between pieces of a run are dropped as they are in game.
- Prefabs saved in older formats (a third of the game's parts, 16 POIs) and id maps with a stale tail now load.
- MCP: `poi_palette`, `poi_shape`, `poi_shapes`, `poi_examples`, `poi_parts`. Reinstall the skill
  (`7dtd-kit install-skill ...`) to get the new POI design reference.

## 0.3.0 (2026-12-11)

- Custom block models: `7dtd-kit props` (MCP `props_*`) builds new placeable models the way Contested Ground's
  arcade and casino sets were made. `props new` starts a project with a worked example; `props art` makes panel
  artwork with Codex image generation; `props build` turns Python model scripts into Blender geometry with a worn
  material stack (chips, scratches, peeling prints, rust, grime, dust) baked to the game's texture layout;
  `props scan` finds faces players would see from behind, the defect review rounds kept finding; `props icons`
  renders 160 px block icons; `props bundle` packs the bakes blocks.xml names into a Unity asset bundle with the
  game's Unity version (read from the game files) and a prop shader that dims indoors like vanilla props.
  Needs Blender 4.2+, Unity at the game's version with Windows Build Support, and the Codex CLI for art.
- The skill's new `references/props.md` covers the quality bar, the steps, a block XML template and the in-game
  checks; `references/testing.md` and `engine-facts.md` gain what those sets learned (collider line tests,
  controller input in the agent client, drop inheritance, StabilitySupport).

## 0.2.1 (2026-12-10)

- Vehicles face the right way: `poi facing`, `furnish.face` / `back_to` and `fronts.rot_facing` had every car,
  van, pickup and SUV nose west at rotation 0 (read off the kerb vanilla parks them beside) and buses, trucks and
  police cars nose south (from blocks.xml `Place`). Renders show nose north for all of them, and west for the
  backhoe and excavators; `fronts.json` now takes vehicle fronts from those renders. Crushed cars have no clear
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
