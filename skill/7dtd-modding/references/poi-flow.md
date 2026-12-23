# POI flow: route, fights, loot and stairs

How a POI plays: the route, how its rooms wake, the loot room, gated doors, stairs, and what players
noticed walking generated POIs. The workflow and the building itself are in `poi-design.md`; props and
rooms in `poi-furnishing.md`.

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

| Tier | Total | Loot-room fight | Biggest other fight |
| --- | ---: | ---: | ---: |
| 1 | 8 | 3 | 2 |
| 2 | 15 | 4 | 3 |
| 3 | 23 | 6 | 4 |
| 4 | 43 | 8 | 6 |
| 5 | 176 | 12 | 11 |

Totals are medians for V3.5 clear POIs, scripted waves counted. All are counts in the `.xml`; from tier 3 the game
spawns nine tenths of them, of vanilla's too. Vanilla's total hardly grows with the floor in tiers 1
to 4, so a much bigger building than vanilla's feels empty: keep it near vanilla's size, or pass
`total=sleeper_total(tier, floor_cells)`, which goes up to vanilla's fullest POIs. The planner reserves about a quarter
of areas as quiet and refuses budgets that exceed the remaining capacity.

**The loot-room fight is everything that wakes together**: every volume in the room and those linked to them. A third
of vanilla tier 3 to 5 loot rooms are linked to a volume outside. Link a small loot room to a closet, balcony or back
room reached from it with `b.sleeper_volume(..., link=1)` on both, never to the room before it, or the stash wakes
early. From tier 4 most vanilla loot rooms use a tougher group: `GroupZomBadass`, or one that fits the place
(`GroupZomSoldier`, `ZomUtilityWorker`, `GroupSpecialInfected`).

For a finished POI run `7dtd-kit poi edit rebalance-sleepers <src> <out>`: it raises the loot-room fight and the total
within the spawn spots, adds spots on free floor and changes nothing else. `poi design` reports `few-sleepers` under
nine in ten vanilla POIs and `light-loot-encounter` under the target.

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
- `poi design` reports `trigger-unwired` (a channel nobody fires or hears), `gate-key-behind-its-door`,
  `weak-gated-door` (a gated door of <=100 HP — glass, screen, sliding or closet leaf — that breaks in a couple of
  hits; use `commercialDoor*` 1000 HP, `commercialBulletproofGlassDoor` 3250 HP or `ironDoor*` 5000 HP), and
  `many-door-controls` (info) for unusually frequent stops.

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
- **A door needs its wall and steps.** A door with nothing either side is `door-in-the-open` (usually the wall was never
  built); a door or gate whose two sides a short walk joins without going through it is `door-walked-round` (a
  gap in the fence by a gate, a missing wall cell, a counter you can hop beside a door). Ground-level exterior
  doors opening onto a 1-2 block drop outside need steps, a ramp or a porch (`exterior-door-no-steps`). A diagonal roll-up gate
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
