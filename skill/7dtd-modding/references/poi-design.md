# Designing a POI that plays like a vanilla one

A POI that loads and passes `poi compare` can still feel wrong: chairs lined up beside desks, cabinets standing
in the open, a stair you have to jump off, a trap nobody can avoid, spotless walls. Everything below was either
measured on v3.4 and v3.5 vanilla POIs or came from a player walking a generated POI and saying what felt off.

## Workflow

1. `7dtd-kit poi tier-spec <tier>`: size, sleepers, loot, doors, lights to aim for. Render two or three of its
   typical examples (`poi render`) and look at how they are dressed and damaged before drawing anything.
   `7dtd-kit poi palette <theme>` says what vanilla builds each part of such a building from (Shapes and detail,
   below): choose materials, shapes and paints from it before writing the first `fill`.
2. Plan the **flow** first (below), as an ordered list of rooms and set pieces, then the floor plans.
3. Build with `prefab_builder.Builder` plus `furnish`, `exterior` and `details` (all in the kit's `sdtdkit/poi/scripts`; run
   your script with that folder on `sys.path` and `SEVEN_DAYS_TO_DIE` set). Seed `random.Random(<prefab name>)` so
   a rebuild is identical. Cubes are the frame, not the finish: every room and every outside wall gets its
   detail pass (`details`), and parts worth having ready-made come from `Builder.stamp`.
4. In the build script, walk the route with `furnish.walk`: every checkpoint reachable in order, and every
   shortcut you mean to prevent unreachable (walk with `off_limits=` the room or set piece that must not be
   skipped, `traps="avoid"`, or from outside). Fail the build when one breaks.
5. `7dtd-kit poi design <prefab>`: furniture, props facing the wrong way, stairs, false floors, dressing,
   exterior wear, banded paint on columns, the loot room's enclosure and gated-door wiring, what a player walking
   it notices (Walked in game, below), and how plain each part of the building is, against the vanilla band of
   the tier. Fix every
   finding, or know why it's deliberate (a collapsed flight shows as `stair-bottom-hangs`).
6. `poi edit weather` for worn paint and chipped trim, then render it from all four sides and cut-away floors
   (`--ymax`), and show the user.
7. In game: `prefab_place` on flat ground on a fresh instance, `stability` over its bounds (`would_fall` must be
   empty), then join with the agent client (`player_mode {god: true}`, zombies spawn) and `walk_to` through the
   places that matter, with `client shot`s. A prefab is only stamped into chunks that don't exist yet: decide the
   spot, restart `--fresh`, place first and look afterwards (`prefab_place` warns when chunks were already
   loaded). It clears the world's trees and rocks from the lot; a tree through a floor means an old bridge.
   Then have a person walk it: every finding in "Built wrong" below came from one walk-through.

## Signs, mascots and custom objects

Avoid pixel art unless the user asks for it. If you're drawing a picture one painted cell at a time, stop
and look for a better shape. Swapping cubes for thin plates still leaves a grid of squares.

**Lettering.** Look through `7dtd-kit poi parts sign` for a suitable sign or frame. For custom words, use
one vanilla letter shape per character. This example mounts four yellow letters on the south face of a
blue signboard. Leave the row in front of the board free for the letters.

```python
import details
from prefab_builder import paint

b.fill(3, 3, 2, 8, 5, 2, "woodShapes:cube", tex=paint(153))
for i, letter in enumerate("putt"):
    details.put_facing(b, 4 + i, 4, 1, f"corrugatedMetalShapes:signLetter_{letter}", "south", tex=paint(152))
```

For other walls, lay the word out left to right as a player facing the sign would read it. Check that
the first letter is on the player's left and the letters sit against the board.

**Props and mascots.** Look for an existing model with `7dtd-kit vanilla search` or a ready-made assembly
with `7dtd-kit poi parts`. For a custom build, use `7dtd-kit poi shapes --search` to find individual pieces.
For a mini golf pirate, give the hat a projecting brim made of plates, use wedges for the sides of the coat
and a narrow pole for the peg leg. Give the figure a back and a base. If the face would need a wall of
colored squares, simplify it or use a custom model when the project allows one. See `references/props.md`.
If only the pirate theme matters, try a broken mast with a lantern and a weathered chest beside the hole.

Check the approach from the street, then walk past at eye level. Can you read the sign? Does the figure
still look like the same object from the side? A good score for shape variety in `poi design` can't
answer either question.

## Parking and ground edges

Use `exterior` for a storefront like Mo Power Electronics (`store_electronics_02`). Keep the drive aisle and the
approach to the door clear. Start at the street end of each piece, on the left as you face the building.
Use walking height for y. Width runs to your right and depth runs toward the building.

```python
import exterior

# On a lot with YOffset -2, ground is y=1 and feet are at y=2. The building starts at z=19.
exterior.sidewalk(b, (3, 2, 15), "north", width=12, depth=4)
exterior.entrance(b, (15, 2, 14), "north", width=5, depth=5)
exterior.parking_row(b, (4, 2, 10), "north", spaces=3, accessible=[2], weathering=0.2)
```

- Reserve `3 * spaces + 1` cells across and 5 deep. Flat white `concreteShapes:roadPaintDashCNTR` lines
  divide the bays. Raised plates leave a step and trigger `raised-parking-stripes` in `poi design`.
- Number bays from zero. Accessible spaces get blue stops and a two-cell-high sign one row beyond the
  asphalt. Build the sidewalk first. `wheel_stops=False` omits stops. `weathering` is the chance per stop
  of a crooked or broken one. Place cars and debris last.
- The entrance adds a curb cell on each side of the clear brick width. Use `bollards=False` to omit the posts
  or `rounded=False` on a sidewalk for a straight curb. The helpers can pave level terrain or empty cells.
  Leave two cells of headroom over the sidewalk, brick path and parking row. The helpers check clearance and
  the other half of every stop before writing.

Set `YOffset` to minus the number of ground layers. With a negative offset, `Builder.save` sets exposed
cube and trim edges to density -100 beside flat terrain at `y = -YOffset - 1`. The asphalt stays at -128.
It also blends a path that reaches the lot boundary between two terrain cells. It skips paving next to
slopes and leaves custom densities, water and marked interiors untouched. For deliberate hand-shaped
joins use `b.save(base, blend_terrain=False)`.

For `terrain-gap` on an existing prefab, run `7dtd-kit poi edit blend-terrain <src> <out>` with a fresh output
base, then `poi design <out>`. This changes only density. Replace raised lines in the build script. Check
the join in the game client because the offline renderer draws terrain as cubes.

## Shapes and detail

This is not a cube game. In a vanilla POI under half of the structure is a plain cube (median 46%; nine in ten
POIs are under 58%) and a POI uses about 130 different shapes. The first scripted POIs ran 50-90% plain cubes (a
library at 90% with 49 shapes), and looked like it. The game has about 2,500 shapes; nobody learns them from a list, so
the kit measured every vanilla POI instead.

**What goes where.** `7dtd-kit poi palette <theme> [--part <part>]` (themes: residential, countryresidential,
commercial, downtown, industrial, rural, countrytown, wilderness, oldwest, all) lists the materials, shapes,
paints and props vanilla uses in each part of a building, with shares. What it says, in short:

| Part | Plain cubes | What vanilla puts there |
|---|---|---|
| Outside walls (`wall_out`) | 41% houses, 38% shops, 27% industry | Houses: wood or brick, `windowTrim` + `windowTrimBottom` round windows, half blocks, poles. Shops: brick or concrete, half blocks, plates, `doorTrim1m`. Industry: plates, poles, I-beams, rust paint |
| Their top course (`wall_out_top`) | 1-5% | Never left as cubes. Houses: the eaves (`wedge60Tip`, `wedge60TipHalf`). Shops: a parapet of `cubeHalf`, `cubeQuarter`, plates |
| Their bottom course (`wall_out_base`) | 29-39% | `cubeTrimHalfSplit`, `cubeBaseboard`, half blocks, ramps and wedges for steps |
| Inside walls at the ceiling (`wall_in_top`) | 33-40% | `crown` (10% of those cells in houses, paint 121 Crown_oak), half-block bulkheads, floor joists, trusses |
| Inside walls at the floor (`wall_in_base`) | 31-40% | `cubeBaseboard` (also 4Sided, ChairRail), half blocks, plates |
| Ceilings | 49% houses, 62% shops | Houses: paint 62 Drywall_ceiling, wedges under a pitched roof. Shops: paint 106 Drop_ceiling01, half blocks and plates |
| Roofs | 11% houses, 41% shops | Houses: `wedge60Tip` 26%, `wedge60Incline` 12%, `wedge60` 11%, ramps; paint 66 Shingles_asphalt or 47 Clay_roof. Shops: flat, paint 148 Tarpaper, half blocks, plates |
| Floors | 64-85% | Mostly cubes; the paint does the work (75 polished wood, 36 carpet, 114 / 37 tile) |

**How a shape sits.** `7dtd-kit poi shape <name>` gives a shape's size and place in its cell (from the game's
mesh), what vanilla has on each side of it, which part of a building it lives in, the POIs that use it most, and
the rotation for each usual placement; `--render x.png` draws it at rotations 0-3. `poi shapes --where
wall_in_top` (or `--category Trim`, `--search crown`) lists candidates, most used first. `poi examples <shape>
--render x.png` shows one in a vanilla POI.

Things the measuring settled, that a guess gets wrong:

- **Trim sits in the air cell next to the wall, not in the wall.** `crown`, `windowTrim`, `windowTrimBottom` and
  `doorTrim1m` are thin pieces hugging one face of their own cell. Baseboards are the exception:
  `cubeBaseboard` is a full cube that *replaces* the wall's bottom block and shows the board on one face.
- **Never pick a shape's rotation from a table or by trial.** There are 24 and each shape was modelled its own
  way. `shapes.rot_toward(name, *sides)` solves it from the geometry: the sides its bulk should go to, most
  important first (`"north", "top"`: against the north wall under the ceiling; `"north", "east"`: flat on the
  north wall at the east end of the cell; `"top"`: a plate against the ceiling; `"east"`: a plate standing
  against the east wall). `shapes.rot_facing(name, side)` turns a carved cube's trim face (or a roof wedge's low
  side) to a side. Both raise `UnknownShape` instead of guessing.
- **A window frame is three pieces**, all outside the wall: `windowTrimBottom` under it (sill) and, upside down,
  over it (lintel), and a `windowTrim` strip up each side, mirrored. 84% of the window cells of a vanilla house
  have a trim piece next to them (median), 14% of a shop's (shops band the wall blocks instead). Each piece runs
  its whole length or is left out: `window_trim` skips a side strip a cupboard cuts short, and where a window
  reaches the ceiling its side strips take the crown's cells (half a strip up a window, with the crown over it,
  was read as a broken frame on a walk-through).
- **Leave one wall block beside every window.** Seen from outside, a window that starts in the cell next to a
  door, or in the corner where another wall, a garage or a chimney meets its wall, has nowhere for its side
  strip, and its sill ends in the door frame. `poi design` reports `window-crowded` when over a tenth of a POI's
  window sides (of eight or more) are like that (8 of 82 vanilla houses; shop fronts put doors beside their glass, so only the
  corners count there).
- **Doors are not framed.** Only 5% of vanilla doors have `doorTrim` next to them; about half have a half block
  (`cubeHalf`) beside or over them.
- **Pitched roofs rise one cell in two**: `wedge60Tip` then `wedge60` (or `wedge60Incline`, which keeps the attic
  open), low side out, with `wedgeTipQuarter` / `gable3Quarter` on the ridge when the slopes meet on one cell. A
  ramp roof (one in one) takes `wedgeTipHalf` on the ridge. Eaves stick out one cell past the walls.

**Helpers** (`details.py`, on top of `Builder`):

| Call | Builds |
|---|---|
| `d.window_trim(b, lo, hi, outward)` | Sill, lintel and side strips round an opening, outside the wall; call again with the other side for the inside (before or after `d.crown`) |
| `d.trim_windows(b, x0, x1, z0, z1, y0, y1, sides)` | The same round every window group in a building's outside walls; leave out a side where a fire escape runs |
| `d.baseboard(b, x0, x1, z0, z1, y)` | The room's bottom wall course as `cubeBaseboard`, face in, paint kept |
| `d.crown(b, x0, x1, z0, z1, y)` | Crown moulding round the room's top cells, with inside corners |
| `d.course(b, x0, x1, z0, z1, y, shape)` | One course of the outside walls as a trim cube facing out: a plinth, a cornice |
| `d.parapet(b, x0, x1, z0, z1, y)` | A low wall round a flat roof (default `cubeHalf`) |
| `d.gable_roof(b, x0, x1, z0, z1, y, ridge, pitch, ends="woodShapes")` | A pitched roof with eaves, ridge pieces and closed gable ends |
| `d.put_toward(b, x, y, z, name, *sides)` / `d.put_facing(...)` | Any one shape, by where its bulk or its front goes |

A one-thick wall has one bottom block: it can carry a baseboard inside or a plinth outside, not both. Paint
the pieces (`tex=paint(...)`) from the palette's paints for the part.

**Ready-made parts.** The game ships about 600 small prefabs in `Data/Prefabs/Parts`: porches, sheds, rooftop
clutter (`greeble_rooftop`), signs, fences, bus stops, doorways with trim, furniture groups, driveways.
`7dtd-kit poi parts [search]` lists them with sizes, `poi render <part> x.png` shows one, and
`b.stamp("part_porch_01", x, y, z, turns=0..3)` turns the part and returns what fitted. It copies blocks,
water and sign canvases. Ship the generated `_signs.xml` beside the prefab. Sleeper volumes and triggers stay
behind. Existing cells are kept unless you pass `replace=True`.

**Built wrong, found by walking** (`poi design` flags each; vanilla tier 3 trips them in about 5 POIs of 106):
`rail-across-walkway`, `wreck-facing-away`, `debris-on-stairs`, `hanging-over-door`, `loot-volume-wider-than-room`,
`hanging-beside-opening` (over a third of the hangings), `hanging-off-wall` (a picture across a built-in bookshelf
or out from the hollow side of a half wall; 18 of 387 vanilla tier 1-3 POIs have one), `prop-on-floor` (a prop vanilla hangs,
set on the floor: a modular closet's garment bag sinks through it; 8 of 387), `quest-loot-at-stash` (4 of 387), `window-frame-cut-short` (a side strip that stops where crown moulding or a
cupboard holds the next cell up the window; 10 of 387), `window-crowded` (33 of 387), `closet-in-the-open` (a
modular closet piece without walls round it: a hanger floating in the bedroom; 9 of 387), `hanging-crowded` (a
picture right under a cupboard; 29 of 387), and
`multiblock-overlaps` (an error: 13 of 1,105 vanilla POIs, where truck parts and rubble ramps are laid over each
other).
Two are listed for a person to judge, because vanilla does them on purpose too: `door-blocked` (4% of vanilla
doors are barricaded with furniture) and `stair-opening-part-railed`.

**Checked by `poi design`**: `mostly-plain-cubes` and `few-shapes` (against the tier), one `plain-<part>` finding
per part of the building that is plainer than nine in ten vanilla POIs, each naming what vanilla puts there for
the POI's theme, and `windows-unframed`. About one vanilla POI in ten trips each of these, so one finding on an
unusual building is fine; several mean the detail pass was skipped.

## Flow

Sketch where the player goes and what they can see from each entrance. Use the building's purpose.
A waiting hall can give a clear view of several gates. A hotel corridor can pass bedroom doors on the
way to a stair. A chapel can have a single long aisle. Make the way back out short where possible.

For a batch, draw each plan before sharing code. Reuse furniture and construction helpers. Give each
building its own room sizes, circulation and changes in elevation. Compare cutaways side by side, including
successive floors. Hide the names and furniture. If the same sequence of forks, stair flights and locked
doors would take the player through several plans, change the plans. Moving a few doors or rotating the
whole building leaves the same decisions in the same order.

Start from the real building, not from a grid. Look up what that kind of place holds and how its
rooms connect (a data center is a windowless box: one tall hall of rack rows ringed by UPS, switchgear and a
loading dock, behind a guard gate and a two-door mantrap; a parcel hub is a long shed with truck docks down
one side). Size each room for its job: a big open floor, a long corridor, small closets. A plan stamped from
one repeated cell (every room 8x8) looks the same on every floor and in every POI of a pack, however it is
dressed; `poi design` flags `repeated-room-size` when a plan has 4 or more rooms of 16 or more floor cells and more
than 60% of them share one footprint (vanilla never does with 4 or more such rooms, and always has at least 3 sizes; rooms under 16
floor cells, such as small closets, are left out of the count, but a 4x4 walk-in counts).

Other ways to vary the route

- **Dead ends**: side rooms and collapsed corridors that hold loot and sleepers, so not every door is progress.
- **Smashed walls** instead of some doors: a ragged hole (`furnish.broken_wall`) with rubble on both sides.
- **A detour outside**: the obvious door is choked with rubble from a fallen ceiling; the way on is out a
  knocked-out window (`open_window`, down to the floor so it can be climbed through) onto a ledge, scaffold or
  fire-escape platform, and back in through another window.
- **One-way pieces** that keep the detour honest: a flight whose foot snapped off (`thin_flight(broken=(0, 1))`)
  can be dropped down but not climbed; the street-level flight of a fire escape lies wrecked on the sidewalk;
  windows that would let someone onto the outside route early are boarded (`board_window`).
- **Traps a careful player can avoid.** A false floor (`looseConcreteTrapCube` etc. in one trigger group) across
  most of a room, but with a one-block ledge of sound floor along a wall, and a ladder up from the room below so
  someone who falls (or climbs down on purpose) can carry on. Wall-to-wall false floors read as unfair:
  `poi design` flags any group 3+ blocks across that splits a floor with no way round.

## Encounter pacing

List rooms and outdoor encounters in route order. Give each a capacity based on normal sleeper sites
you can fit on reachable floor. Use zero for a quiet reception area, washroom or breather after a fight.
Count infested-only spots separately. Pick the loot room explicitly if it comes before an exit corridor.

```python
from prefab_builder import sleeper_plan, sleeper_wakes

# Seed rng with the prefab name. Each entry in areas holds the bounds of one encounter.
counts = sleeper_plan(2, [1, 2, 2, 2, 0, 0, 1, 1, 1, 2, 3], rng)
wakes = sleeper_wakes(2, counts, rng)
for i, (area, count, wake) in enumerate(zip(areas, counts, wakes, strict=True)):
    if not count:
        continue
    boss = i == len(counts) - 1
    if wake == "trigger":      # spawns when the player walks in; pass entry= for a box just past the door
        b.ambush(*area, "GroupGenericZombie", count, count, boss=boss, priority=boss)
    else:
        b.sleeper_volume(*area, "GroupGenericZombie", count, count, boss=boss, priority=boss, trigger=wake)
```

Don't make every room "active". Active sleepers only wake on noise or on seeing the player, so a player
who walks in carefully can reach most of them before they stir. Vanilla uses that for under half the
rooms from tier 3 up. "attack" rooms go for whoever steps in. "trigger" rooms don't exist until the
player walks into their trigger box, then spawn out of sight and attack. "wander" rooms wake and roam.
`sleeper_wakes` deals the types out to match the tier. Pass `triggerable=` (room indices) when only
some rooms can take an ambush, and the rest of the trigger share becomes "attack". `poi design` reports
`sleepers-mostly-active` at tiers 4 and 5 when the share is above the vanilla band.

| Tier | Active | Attack | Trigger | Wander |
| --- | ---: | ---: | ---: | ---: |
| 1 | 71% | 21% | 6% | 2% |
| 2 | 57% | 35% | 5% | 3% |
| 3 | 49% | 39% | 10% | 2% |
| 4 | 43% | 38% | 16% | 3% |
| 5 | 36% | 18% | 36% | 10% |

Place normal sleeper blocks only in occupied areas. Check `len(b.sleepers_in(v)) >= v["smax"]` before
adding infested markers. Give each group alternate sites, keep its box in one room and walk the route.
The planner returns maxima. A smaller minimum permits variation between runs.

| Tier | Total maximum | Stash group |
| --- | ---: | ---: |
| 1 | 8 | 3 |
| 2 | 15 | 3 |
| 3 | 23 | 4 |
| 4 | 42 | 5 |
| 5 | 110 | 7 |

Totals are medians for V3.5 clear POIs. The stash target uses the median largest group, raised from two
to three in tier 1. Pass `total=` to adjust for a small or large route. The planner reserves about a
quarter of areas as quiet and refuses budgets that exceed the remaining capacity. `poi design` checks
group maxima and counts indoor floor areas of at least 16 cells without normal sleeper sites. These are
planning estimates. A marker can be one of several possible spawn points.

## Loot room

The loot room fits the building. Vanilla tier 3: only 15 of 106 POIs have a vault door anywhere and about 5 put
the loot in a steel-walled room (army camps, bunkers, a bank). Everywhere else the loot room is built from the
building's own walls and is hidden by how you get to it:

- a back office, storeroom, staff room or manager's office off the last room of the route;
- an attic or cellar reached by a hatch or ladder, or a room you only reach by dropping through a floor;
- a room behind a breakable wall or a false bookcase, with the boss sleepers inside.

A locked door is optional. A normal staff door can lead to the final fight.

**The loot room's sleepers wake when you walk in, not before.** A sleeper volume wakes when a player steps into
its box or makes a noise inside it (a shot, a broken block), wherever its sleepers lie. So the box is the room:
three in four vanilla loot rooms have none of their volume's floor area outside the room and one in eight has
over 30%; only 4 of 91 reach into the room above or below. A box that
also takes in the corridor or antechamber wakes the boss group from out there (a tester shot once outside the
door and the room came alive). Give the space before the door its own volume and make the loot room
`b.sleeper_volume(..., trigger="attack")`: they go for whoever steps in. Of 145 vanilla tier 3-5 loot rooms
45% are attack, 37% active, 13% only appear when a channel fires (`trigger="trigger", triggered_by=(n,)` with
`b.trigger_volume(box, fires=(n,))` just inside the door, or the key rack's channel). `poi design` reports
`loot-volume-wider-than-room`.

**A stash the size of its tier.** A tester found a tier 1 attic "way too many rewards": the stash pieces were
vanilla's, but seven cardboard boxes stood round them and every one can be searched. What vanilla has
(tier 1 / 2 / 3, medians):

| | Tier 1 | Tier 2 | Tier 3 |
|---|---|---|---|
| Stash pieces together in the loot room | 5 | 6 | 8 |
| Stash pieces in the whole POI | 7 (5-10) | 10 (7-14) | 14 (9-19) |
| Everything searchable in the loot room (p25-p75) | 7 (5-10) | 9 (6-15) | 12 (8-20) |

A tier 1 loot room is one `cntLootChestHeroInsecureT1` (143 of 145 POIs), one infested cache
(`cntQuestInfestedT1LootHelper`; every POI whose QuestTags has infested places a `cntQuestInfested*` block, the
quest pays out from it), a `cntAmmoPileSmall`, and one or two of
`cntStoreCratesRandomLootHelper`, `cntMedicLootPileA` and a `cntFoodPileSmall*`; a `cntWeaponsBagSmall` in one
POI in six. Tier 2 swaps in the T2 chest and cache and adds `cntAmmoPileMedium` and `cntMedicLootPileB`. Fill
the rest of the room with things that hold nothing (`palletBrownBoxesTop`, shelves, junk), not more
`cntCardboardBox`. `poi design` reports `loot-room-overstocked` above the tier's p75 and `no-infested-cache`.

**Loot on the way in, the stash at the end.** A tester found a scripted house had "nothing to loot until the end,
then tons". Vanilla spreads two kinds of container through the rooms, and the first scripted POIs had neither:

- `cntQuestRandomLootHelper`, about 5 a POI at tier 1-2 and 7 at tier 3. One becomes the fetch satchel when a
  quest picks it; the rest turn into purses, backpacks and small piles. Nine in ten stand away from the stash
  (more than 6 cells from the loot room's containers and any hero chest, a cell up or down counting as four) and only 4 of 342 vanilla POIs have over half of theirs
  beside it. Set them a room apart, on the route and in its dead ends; `poi design` reports
  `quest-loot-at-stash`.
- Things lying about that can be searched: `cntTrashPile01-09`, `cntBagsRandomLootHelper`,
  `cntClothesPileFloor01`, `cntCoolerRandomLootHelper`, sports bags and luggage, in houses laundry baskets and
  shoe piles. Vanilla has 1.6-2.9 per 100 floor cells at the median (tier 1-3; a tier 1 house 5-12 in all),
  about half of them indoors and the rest in the yard, on the porch and in the garage (put a few there by
  hand: `dress_room` only does rooms).
  `furnish.dress_room` puts some in every room (`loot=f.HOUSE_LOOT` in a house; kept out of doorways and
  one-wide aisles, since some can't be walked through). `poi design` reports `low-loose_loot_per_100_floor` for
  the whole lot and `no-loose-loot-indoors` when the rooms have none and no quest container either (4 of 345
  vanilla POIs).

Furniture alone doesn't do it: most `...RandomLootHelper` furniture comes up open and empty some of the time (a
modular closet 60%). The loot room itself stays small: the hero chest and 3-5 stash piles at tier 1.

A steel vault in a library, house or shop reads as wrong to players; keep `vaultDoor01` and steel walls for banks,
gun shops, bunkers and the military. `poi design` flags `loot-room-vault` when the room round the biggest stash
cluster has a vault door or is mostly steel and the POI's tags don't call for it.

## Gated doors (key racks, switches)

Start without a switch. Add one if it opens a useful shortcut back outside or changes how the player
gets around the building. One control can open a whole loading bay. Avoid stopping the player to hunt for
a key every few rooms.

These counts come from all 475 V3.5 b16 vanilla Clear POIs at tiers 1 to 5. Count each distinct key
rack, switch or button that fires an unlock channel heard by a door once, even if several doors listen.
Ignore lights and sleeper triggers. Wiring alone does not tell us whether the door is an exit.

| Tier | POIs | No controls | One control | Median | 90th percentile |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 143 | 106 | 33 | 0 | 1 |
| 2 | 136 | 84 | 47 | 0 | 1 |
| 3 | 106 | 57 | 36 | 0 | 2 |
| 4 | 65 | 35 | 20 | 0 | 2 |
| 5 | 25 | 4 | 5 | 2 | 5 |

`poi design` reports `door_controls` separately from `gated_doors`. Above the 90th percentile it suggests
reviewing the route. These numbers are a reference, never a quota. Use a wooden rack in a house, a metal
key box in an office or a power switch on an industrial floor.

- Use `furnish.gated_door(b, door, source, back, index)`: it locks the door, mounts the source (eye height,
  back to a wall) and writes both trigger records. Give each gate its own channel (1-255), apart from false
  floors.
- Put the source on the near side of its door: in a side room the route passes, or at the end of a detour. A
  key rack behind its own door does nothing (the player has to break the door). The exception is an exit
  door: the key at the end of the route opens a door back by the entrance.
- Prove it in the build: `furnish.walk(b, start, gates={door: source})` keeps the door shut until the walker
  stands within reach of the source and can see it (not through a wall). Also walk with the source's room
  `off_limits` and check the gated room is out of reach.
- `poi design` reports `trigger-unwired` (a channel nobody fires or hears), `gate-key-behind-its-door`, and
  `many-door-controls` (info) for unusually frequent stops.

## Which way props face

Props do **not** share a front. Each model was made facing its own way, so one rotation table gets about a
quarter of them backwards. At rotation 0 (measured over all 1105 vanilla POIs, confirmed by renders):

| Front at rotation 0 | Examples |
|---|---|
| North | sinks, TVs, vending machines, water coolers, couches, fridges, cabinets, lockers, shelves, desks, key racks, switches, pictures, posters, `chairWood01`, office chairs, restaurant booths, `parkBenchA`, vehicles (cars, vans, pickups, trucks, buses, forklifts, tractors, semi cabs, the traders' display 4x4/gyrocopter/bikes: nose north) |
| South | toilets, ATMs, `oldChair1*`, wall clocks, beds, `parkBenchB`, picture frames (`pictureFrame*`) |
| East / west | fast-food booth benches (east), `cntBookShelfSingleCapBottom*` (west), the backhoe's loader bucket and the excavators' booms (west), flatbed trailer pieces (`semiFlatbed*`, west), the wild west wagon's tongue (east) |
| Two backs | corner couch pieces (`couchModernCorner*`, `sectionalLeather*Corner`): back south and east |
| None | bar stools and other round seats |

blocks.xml's `Place` property implies a front for some blocks (TowardsPlacerInverted = north, TowardsPlacer =
south, TowardsPlacer90 = east), but many props have none and only TowardsPlacerInverted is reliable. Vehicles
are TowardsPlacer yet face north, and the kerb or wall vanilla parks them beside is at their side, so their
fronts come from renders (`RENDERED` in `poi/facing.py`); crushed cars have no clear front and raise
`UnknownFront`.

- Never pick a prop's rotation from a shared table. Use `furnish.back_to(b, x, y, z, name, "east")` (back to a
  wall; refuses open air; takes a pair of sides for corner pieces) and `furnish.face(b, x, y, z, name, "north")`
  (a seat toward its table, a TV toward the room), or `fronts.rot_back_to` / `fronts.rot_facing` for a rotation
  number. They read `scripts/fronts.json` and raise `UnknownFront` for a prop vanilla can't vouch for.
- Check one by eye: `7dtd-kit poi facing <block> --render x.png` prints its front, the rotation for each side,
  and renders it at rotations 0-3 from the south.
- `poi design` reports `prop-facing-wall` (a wall prop vanilla always sets one way, turned with its front to the
  wall) and `seat-facing-away` (seats beside a table facing another way, more than vanilla's ~6%).
- After a game update, `7dtd-kit poi facing --rebuild` re-measures the table (a few seconds).

## Furniture

| Piece | Vanilla convention |
|---|---|
| Desks (2 wide) | Rotation r covers the parent cell and x - 1 at r = 0, turned with r. The open (sitting) side is +z at r = 0, turned by r (r 1 east, 2 south, 3 west). |
| Chairs at desks and tables | ~80% on the open side, facing the desk; ~19% on the back side (visitors); almost never at an end. A few pushed back or turned looks lived in; a row of chairs at the ends looks wrong. `furnish.desk` does this; at tables use `furnish.face`. |
| Monitors, lamps on desks | Same rotation as the desk. |
| File cabinets, single shelves, fridges, cupboards, lockers | Back to a wall or another piece (~95%): `furnish.back_to` / `against_wall`. Use double-sided shelves (`cntBookShelfDouble*`) for free-standing rows. |
| Pictures, posters, bulletin boards, clocks | Back to the wall (`furnish.hang`). Eye height: the cell above the floor cell. Nothing in the cell above, nothing beside, no door within two cells. |
| Modular closets (`cntModularCloset*`) | In a recess, one cell above the floor. The block is the inside of a reach-in closet (rail, shelf, hanger, garment bag): 395 of 409 vanilla placements have wall or another closet piece on three of four sides, so build wing walls (or a closet with a door) first; out in a room it is a hanger floating on the wall. `furnish.back_to` refuses it with fewer than two. One cell up (346 of 619; on the floor in 9): the garment bag sinks through the floor otherwise. |
| Anything else vanilla keeps off the floor | `fronts.off_floor(name)` says where it usually is (151 props: closets, shelf and armoire tops, curtains, range hoods, ceiling lights). `furnish.face` / `back_to` refuse the floor for them. |
| Ceiling lights (`recessedLight`) | In the cell under the slab, rotation 2. |

### Room layout

Reserve a path through each room before placing furniture. Leave the first two walking cells on both
sides of a door clear, including headroom and the other halves of large props. Check the entire approach
from the previous opening. A route search can climb onto a counter. Use `furnish.by_door` for furniture
and `dress_room(..., keep_clear=aisle)` with a set of (x, z) pairs for open thresholds and aisles.
Review `door-approach-crowded` after the last pass.

Place an upright piano flush against a wall with `furnish.back_to`. Check both halves have backing and
leave room for the bench in front. Review `piano-off-wall` for deliberate stage placements.

Choose furniture for the room's job. When building a pack, compare the furnished rooms side by side.
A projection booth needs a work seat. A hotel lounge could have armchairs around a low table. Repeating
the same seats in both rooms makes them feel alike even when their walls differ.

- For indoor crops put `farmPlotBlockRaised` on the floor and the plant one block above. Use a potted
  plant such as `plantHousePottedWhite` for decoration. Keep terrain dirt in the ground. Check
  `indoor-crop-on-dirt` for exposed soil sitting on a finished floor.
- Put the whole headboard against a wall. For example, `furnish.back_to(b, x, y, z, "bed02RandomHelper", "north")`
  needs backing at both x and x - 1 on z + 1. Leave a usable side and space at the foot. Both `face` and
  `back_to` check the rotated footprint. Review `bed-off-wall` after editing walls. A clinical bed can
  stand clear for access on both sides.
- Give seats a purpose and leave legroom. Turn them toward a table, instrument or speaker. Check
  `chair-behind-chair` for a seat facing straight into the next one's back. Break up repeated groups
  with an empty spot, a pulled-out chair or an occasional `woodChair1Broken`. Check fallen props for
  a larger footprint and keep them out of aisles.
- Reserve fixed `theaterSeat` blocks for an audience facing a stage or screen. Check the sightline
  from a back row. Review `theater-seat-outside-rows` for isolated seats or widely spaced groups.
  The check can recognize rows but cannot tell what the audience is watching.

Leave enough space to use the furniture. Check each room from its doorway and at standing height after
the last dressing pass. Run `poi design` on the saved prefab, since a bar added late can block a fridge
that had a clear aisle when placed.

- Leave the cell directly in front of each upright fridge clear at foot and head height. A bar needs
  a working aisle between the fridges and the counter. Put stools on the customer side. `furnish.face`
  and `back_to` check the front when known. The saved check is `fridge-blocked`.
- Mount `cntMedicineCabinet*` and `cntPillCase*` with `furnish.back_to` at `y + 1` when the player
  stands at `y`. A sink, counter or open space goes below. Check `medicine-on-floor`.
- Give a waiting room a reception point and indoor chairs with a clear route to the desk. Add a side
  table or water cooler. `indoor-park-benches` asks for a review at three park benches in one indoor
  room. Keep them when they fit the setting, such as a covered public concourse.
- `face` and `back_to` reject identical neighbouring kitchen appliances facing the same way. Use
  `allow_pair=True` for a commercial pair. `duplicate-appliance` is advisory when reading a saved prefab.
- Use `furnish.hang` for pictures. It skips the steps, their solid supports and the approach at the foot.
  `hanging-on-stairs` marks these on a saved build.

Give each toilet privacy. A single toilet can have its own room. For three stalls against the north wall,
build the floor and wall first, then run this before placing clutter or sleepers.

```python
# First toilet at (5, 1, 9), wall at z=10. The row runs east as you face the wall.
furnish.stall_row(b, 5, 1, 9, back="north", count=3)
```

Allow `2 * count + 1` cells across, three deep and three high. Here the stalls occupy x=4..10 and z=7..9.
Keep z=6 clear for the aisle. The helper checks space before placing any blocks. It fits thin
`bathroomStallWall` panels, posts on both sides of each door, shared center posts and overhead beams.
Check `exposed-toilets`, `stall-gap` and `stall-cube-divider` on hand-built bathrooms. Walk through each
door and look down the row from both ends for missing panels.

## Stairs and walkways

Run the long side flush against a wall where it fits. At a west wall at x=0, a northbound flight
can start at x=1 with a rail on its right. Reserve space at the foot and on the landing across the
full width. Keep two cells of headroom. A side landing or turn is fine. Check `stair-top-blocked`.

- Leave one cell of approach with two clear cells of height across the full width. `stair_flight`
  checks this before making a cut. Check again after furnishing with `poi design`.
  `stair-bottom-blocked` marks obstructions. `stair-landing-gap` marks a missing block before the deck.
- A thin bar panel can run along the cell edge while a narrow pillar sits in the middle. Check
  `fence-post-gap` for separated bounds and gaps at round pillars. Use square full-width posts or continue
  the panels in front of columns. Render the join at walking height to check irregular shapes.

- Solid stairs: `concreteShapes:stairsFilledVerticalUV` (the most used in vanilla) on full cubes. `stairsHollow`
  has a sloped underside: on a cube it leaves a triangular notch on every step's side; vanilla puts it on
  `rampInclineFiller`. `furnish.stair_flight` fills under the flight and clears headroom.
- The top step at height y leads onto a floor block **at y** (the landing's top is flush with the step). A landing
  one higher makes the player jump, the most noticeable mistake (`stair-top-needs-jump`).
- Railed stairs (`stairsFilledRailingMetalLeft/Right`) are 1x2x1: keep the top step plain where its rail would
  poke through the floor above. Rails go on the open side; check which side by climbing direction.
- Fire escapes: `corrugatedMetalShapes:stairsRailingMetal` (thin, 1x2x1, a rail on both sides). Its landing is a
  catwalk **one above** the top step. Catwalk plates (`catwalkV2`) sit at the bottom of their cell and you walk in
  that cell. The railed plates differ by where the rails stand: `catwalkV2RailSingle` one edge, `catwalkV2Rail`
  **both long edges** (for a one-wide walkway), `catwalkV2RailCorner` two edges that meet. Using `catwalkV2Rail`
  along the outside of a two-wide platform puts a second rail down its middle (the first scripted fire escape did).
  `furnish.platform` picks the plate whose rails stand on exactly a cell's outer edges; for a single piece use
  `shapes.rot_edges(name, {"east"})`. Anchor every platform to the wall: `stability` must not list it in
  `would_fall`.
- Rails: rail every open edge. A missing rail must read as broken (a snapped flight above it, rubble), never as
  forgotten.
- The hole a flight comes up through: rail it all the way round or not at all. `furnish.rail_opening(b, x0, x1,
  z0, z1, y)` puts a rail on every edge between hole and floor and leaves only the top step's edge open;
  `furnish.stair_flight` does it for the hole it cuts (`guard=True`, so build the upper floor first). Vanilla
  tier 3 leaves most such edges open (287 of 302); what a tester called out was a rail that stopped part way,
  with two of its pieces standing out over the hole.

## Dressing

`dress_room` tries one hanging per seven candidate wall spots, with no minimum. It places at most one
picture per 80 free floor cells rounded up per call. Call it once per room. Use `wall_every=0` to skip
hangings in utility areas. `picture-heavy-room` counts complete pictures once, including wide paintings.
A low wall decor count can also mean missing exit signs, clocks or vents. Only add what fits the room.

Bands for tier 3 (from `poi design`, per 100 floor cells): floor debris p25 2.7 / median 4.6 / p75 8.0; wall
decor 3.3 / 5.6 / 9.8. `furnish.dress_room` defaults land near the median once set-piece rubble is counted.

- Floor: `garbage_decor1-3`, `newspaperDecor01-04`, `rubbishDecor01-13`, `bloodDecor01/02/05/06`, small rubble
  under damage, `glassBroken_01/02` under broken windows. Thin these round doorways. **Never on a stair, a ramp or
  a catwalk, or the cell at their head or foot**: rubbish on a top step stopped a player dead, and only 5 of 106
  vanilla tier 3 POIs have any (`furnish.clear_of_steps`; `dress_room` and `scatter` use it).
- Walls: pictures, paintings, wanted posters, calendars, bulletin boards, clocks, exit signs over the exits.
  Bulletin boards, large pictures and some posters are two cells wide: check every cell a hanging covers for wall
  behind it (`furnish.hang`), or its second half ends up across a door. Hang them toward the middle of a stretch
  of plain wall with a cell of wall either side, never hard against a window or door frame (`hang` refuses;
  vanilla has 12% of its hangings beside an opening at the median). The wall behind must be flush with the
  hanging's cell (`furnish.closes`): a picture across the open front of a built-in bookshelf, or half a block out
  from the hollow side of a half-thick wall, hangs in the air. On a half wall, hang it from the flush side.
  A hanging also wants room: `hang` refuses a cell with a cupboard or shelf in the cell above (a picture in the
  gap between a kitchen counter and its wall cupboards; 1% of vanilla's hangings), furniture in the cell beside
  it (9%) or a door within two cells along the wall (6%).
- **Never catch `Builder.put`'s error and carry on with an older kit.** A two-cell block whose second half has no
  room used to be half written: in game the missing half replaced the wall block in its cell, a one-block hole
  in the wall beside the picture. `put` now changes nothing when it fails, and `poi design` reports
  `multiblock-overlaps` (an error) on a prefab built the old way.
- Furniture runs along walls stop at doors. A row of cabinets across a back door is not a barricade
  (`furnish.blocked_doors(b)`; `tidy` clears them unless you list the door in `barricaded`).
- End every build script with `furnish.tidy(b)`: it takes junk off steps, takes down hangings with a door, a
  window, shelves, stair supports, a hollow wall face or nothing behind them and slides those jammed against a frame, under a
  cupboard, beside furniture or too near a door to the middle of their wall, clears
  furniture from in front of doors, and turns wreckage to fit what stands. It only removes, turns and slides
  along a wall, so a seeded build keeps its layout.
- Loot containers that look like junk (`cntTrashPile*`, bags, clothes piles) are wanted, a few to a room: see
  "Loot on the way in" under Loot room. They count toward the tier's loot containers; the decor ones above don't.

## Walked in game

Each of these came from a player walking a finished pack. `poi design` checks them (`layout.py`) and the
helpers avoid them, but plan for them rather than fixing findings afterwards.

- **Windows stay clear.** Nothing stands or hangs right in front of a window, inside or out: no TV, cabinet,
  shelf, stack of boxes or bench (`prop-in-front-of-window`; vanilla lets 8% of window cells be blocked, players
  notice every one). Glass blocks in a shop front are windows too. `furnish.face` / `back_to` raise rather than
  put a prop there, and `dress_room` hangs nothing on glass.
- **The wall over a door is the exit sign's.** No TV, picture, board, clock or mirror in front of a door or on
  its lintel (`mounted-over-door`; `hang` and `back_to` refuse). An exit sign goes in the cell over the door's
  top, as 98% of vanilla's do: `furnish.exit_sign(b, door, side)`. One on a blank wall is `exit-sign-off-doorway`.
- **Clocks hang high**: the third cell above the floor or higher (`clock-too-low`; `hang` refuses lower and
  `dress_room` puts them there).
- **Chain-link fences are panels on cell edges.** Each piece stands on the edge of its cell opposite its front
  (rotation 0 on the south edge, then west, north, east; seen in game), so two straight runs meeting at a corner
  leave a block-wide hole and one pokes past the other (`fence-corner`). A corner piece at rotation r joins the
  edges of rotations r - 1 and r; a gate turns the way its rails do. Build fences with
  `exterior.fence(b, path, y, gates=..., openings=...)`: a list of turning points (repeat the first to close a
  loop), panels on the outside of a loop, corner pieces where it turns, posts beside gates and openings. Never
  run a yard fence a block inside the lot's fence (`fence-doubled`), and close every line: `fence-gap` finds
  holes of up to three cells. The route walker takes `thin=` / `edges=` from `layout.thin_fences(g)` to walk
  fence cells as the open cells they are.
- **A door needs its wall.** A door with nothing either side is `door-in-the-open` (usually the wall was never
  built); a door or gate whose two sides a short walk joins without going through it is `door-walked-round` (a
  gap in the fence by a gate, a missing wall cell, a counter you can hop beside a door). A diagonal roll-up gate
  (`rollUpGate4x3DiagonalWhite`) closes the corner of a yard: its panel runs corner to corner of its 4x4
  footprint (north-west to south-east turned 0 or 2, south-west to north-east turned 1 or 3), so the walls must
  meet both ends of that diagonal.
- **Leave room to move.** Furniture from wall to wall with one-cell lanes between rows and along the walls is
  `cramped-room` (furniture on 25-75% of the floor, 60% of the rest one cell wide, half of it single-file lanes;
  nearly one vanilla POI in four has such a room, counting block shelving). Keep a two-wide main aisle and two-wide walkways along walls; fewer
  racks or shelves in wider rows.
- **The route is the way in.** `loot-room-from-outside` walks from the edge of the lot with locked doors shut, a
  switch- or key-opened door open only once its control can be reached without entering the loot room, and
  windows whole: if it reaches the loot room through one other room or none (a yard that doesn't close, the loot
  room's back door unlocked onto the lot), the player skips the building. A gated way back out from the loot room
  is fine. The loot room stops at an open arch (an opening up to 3 cells wide between wider spaces), so a hall an
  arch joins to the stash room is a room on the way, not loot room; traders are skipped. Stats
  `rooms_before_loot_from_outside` and `loot_room_walkable_from_outside` say what it found.
- **Footprints are lot sizes.** A town POI must be exactly 25x25, 42x42, 60x60 or 100x100 or world generation
  never places it (`poi lint`); grow the lot round the building and finish the strip as part of the lot.
- **Keep a door's way clear.** The cell straight in front of and behind every door stays empty to head height:
  a candle, lamp or TV there hangs on the door itself (`prop-hung-on-door`, 2 of 487 vanilla POIs) and furniture
  there is walked into (`furniture-at-door`). Vanilla stands a bed or a washer against a door it wants unused in
  a third of its POIs; if that's the point, lock the door. `face`, `back_to` and `hang` refuse the cell.
- **Two doors side by side are a double door.** A row of single doors reads as separate doors with no frame
  between them (`doors-side-by-side`; vanilla only builds bathroom stall rows that way). Every make the game
  has comes as a double: `furnish.double_of(b, "commercialDoorV2Grey")` names it and
  `furnish.double_door(b, (x, z), (x + 1, z), y, single, locked=...)` puts it in.
- **Glaze with framed panes.** Glass cubes (`glassBusinessBlock`, `glassBulletproofBlock`) in a wall read as dark
  flat sheets with no frame; vanilla glazes with them in one POI of 487 (`glass-cube-windows`), and an opening
  that mixes them with framed panes is a patchwork (`window-mixed-glazing`). Shop fronts, viewing windows and
  counter screens are `window01` panes (wood or steel, some broken), or
  `bulletproofShapes:windowIndustrial01BulletproofFull` where the glass must hold. A glass cube on a counter
  (a display case) or in a roof is fine.
- **Mats are plates; what stands on a mat stands on the floor.** A plate laid flat fills the bottom tenth of its
  cell, so a rail or rope put in the cell above floats a block over it (`on-flat-plate`). A boxing ring is a
  platform a block high with its posts and ropes on it. The walker steps onto flat plates (a roof's surface, a
  mat) as floor.
- **A bathroom needs floor.** Tub, toilet and sink filling the room wall to wall with the door opening onto a
  fixture is `bathroom-no-floor`. Make it at least 2x3 with full-thickness walls: the tub along one wall, the toilet
  and sink at either end, the cell inside the door clear. Half-thick partitions that meet at a corner leave gaps.
- **Shelving built from blocks is furniture.** `cramped-room` finds rooms by their floor and by the air over
  head height, so solid blocks short of the ceiling (half-cube shelves, crates, one-high shelving in a low room)
  count as furniture and a library or stock room packed with block shelving is caught like one packed with racks.
  Raked tiers, steps and platforms reached a step at a time are floor; auditorium seating is left to the seating
  checks.

## Paint direction

Some paints have a horizontal pattern: bands, boards or panels (`94 Concrete_trim`, `49 Adobe_trim_white`,
`51 Drywall_creme_baseboard`, `87 Metal_plate_wall`, `141 Garage_door2`, `177/178 wainscotting`, `39`, `57`, `88`).
Vanilla runs each of them hundreds of times as a band along a wall and almost never up a 1-wide column. On a pillar
or pilaster the bands stack like plates. Paint columns with `76 concrete_wall`, `161 Concrete_grey`,
`151 Concrete_white`, `169 GraniteBlack` or `118 oak`, or leave the shape's own texture; keep trim paints for
sills, slab edges, plinths and parapet caps. `poi design` flags `banded-paint-on-column`.

## Outside

Where a roof's box reaches over a neighbouring room, mark that room with `Builder.mark_inside` and call
`details.gable_roof(..., skip_inside=True)` so the overhang skips it. Leave `skip_inside` off over an attic
that is itself marked inside, or the roof over it goes missing. At different roof heights, stop the low roof at the taller wall. Avoid glazing where a slope
meets the wall. Check `roof-through-window` and inspect both sides of each join in a cutaway at
window height.

No vanilla building is pristine. Tier 3 medians: ~32% of window cells broken or boarded (p25 15%), 1.5% of the
outside surface made of destroyed or broken shapes (downtown and commercial lots run higher, p75 4.3%), ~30
pieces of junk on the lot.

- Windows: `window01Broken` / `Broken02` in whole windows, `woodShapes:windowBoarded` on the ground floor and
  wherever a window must not become a route.
- Walls: ragged patches of `brickShapes:brickDestroyed01-05` (they look like real holes but block movement), a
  crumbled run of parapet with its rubble on the roof, a cracked-through ceiling where a doorway is choked.
- **Wreckage fits what it touches.** A destroyed piece is what is left of a wall: its tall end goes against the
  wall that still stands, its broken end toward the gap, its base on what carries it. Never give one a random
  rotation. In vanilla the piece next to a standing wall leans on it 91% of the time and the median POI has none
  facing away. `furnish.put_wreck` picks the turn at which each face of the piece agrees with its neighbour's
  (`shapes.fit`, from the meshes), `furnish.settle_wreckage(b)` does it for every piece already placed, working
  outward from the standing wall, and `furnish.broken_wall` / `open_window` do it themselves.
- **A break steps down.** Away from the standing wall the pieces get smaller: in vanilla the second piece of a
  run is bigger than the first in only 8% of pairs, and it is never the same piece at the same turn. Two
  full-height pieces in a row read as a duplicate; put a full-height piece (`concreteHalfDestroyed05*`, `06`) only
  next to standing wall, then a half-height one (`07*`), then rubble (`08`) or nothing. At the far end of the gap
  the order mirrors.
- What is left of a thin wall or parapet stays flat against that wall's outer face:
  `furnish.settle_wreckage(b, toward={cell: "south"})`.
- Lot: junk, rubble, a burnt-out car (`burntSedan01`), dumpsters in the alley.
- Then `7dtd-kit poi edit weather` for worn paint and chipped trim.
