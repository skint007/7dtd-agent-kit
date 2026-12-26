# POI furnishing: facing, furniture and dressing

Which way props face, how rooms are laid out, and the dressing pass. The workflow is in `poi-design.md`;
the route, loot room and stairs in `poi-flow.md`.

## Which way props face

Props do **not** share a front. Each model was made facing its own way, so one rotation table gets about a
quarter of them backwards. At rotation 0 (measured over all 1105 vanilla POIs, confirmed by renders):

| Front at rotation 0 | Examples |
|---|---|
| North | sinks, TVs, vending machines, water coolers, couches, fridges, cabinets, lockers, shelves, desks, key racks, switches, pictures, posters, `chairWood01`, office chairs, restaurant booths, `parkBenchA`, vehicles (cars, vans, pickups, trucks, buses, forklifts, tractors, semi cabs, the traders' display 4x4/gyrocopter/bikes: nose north) |
| South | toilets, ATMs, `oldChair1*`, wall clocks, beds, `parkBenchB`, picture frames (`pictureFrame*`) |
| East / west | microwaves (`cntMicrowave*`, east), fast-food booth benches (east), `cntBookShelfSingleCapBottom*` (west), the backhoe's loader bucket and the excavators' booms (west), flatbed trailer pieces (`semiFlatbed*`, west), the wild west wagon's tongue (east) |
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
  wall — or a microwave turned 90° sideways against it), `device-facing-away` (monitors, laptops, radios, cash
  registers, microwaves or control panels facing away from their desk's open side or the chair beside them),
  `desk-facing-wall` (a desk's sitting side pushed into a solid wall), and `seat-facing-away` (seats beside a table
  facing another way, more than vanilla's ~6%).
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
| Anything else vanilla keeps off the floor | `fronts.off_floor(name)` says where it usually is (countertop sinks, `cntgasRange*`, `cntSodaFountain`, `cntCoffeeMaker*`, `cntMicrowave*`, `cntChemPile*`, `cntCashRegister*`, monitors, laptops, `radioHam`, `controlPanelTop*`, wall speakers `loudspeaker`/`speaker`, closets, shelf and armoire tops, range hoods). `furnish.face` / `back_to` refuse the floor for them (`prop-on-floor`). |
| Solid vs hollow counters | Use `cntCabinetBottom*` / `cntCabinetOldBottom*` for solid counters. `cntCounterHollowCabinet*` / `counterHollowCabinet*` have a rectangular hole in the top for `sinkKitchen` or `cntgasRange*` (round sinks need a round hole) (`hollow-counter-open`). Fill inside corners between perpendicular cabinet runs (`missing-corner-cabinet`). |
| Standing vs hanging lanterns & floating props | `lanternDecorLight*` and `lanternOld_01` sit on surfaces and float if hung in air; use `lanternOld_02` / `lanternOld_03` on walls and `lanternOld_04` hanging from a ceiling or beam anchored into the roof/walls at both ends. Resting props placed over empty air trigger `prop-floating`; `furnish.face` / `back_to` refuse air below them (`fronts.needs_support`). |
| Table umbrellas | `umbrellaTableUp*` / `umbrellaTableDown*` sit on a table (`decoTableRound`, `decoPicnicTable` or a table pillar), never on bare ground or air (`umbrella-without-table`). |
| Lamps switched on | `Builder.put` leaves `Class=Light` blocks at meta 0 (switched off). Call `b.light_on(x, y, z)` on lamps that should be lit (vanilla lights ~36% of a POI's lamps and never leaves all off; `lights-unlit`). Ceiling lights (`recessedLight`): cell under the slab, rotation 2. |
| Workstations and collectors | Never place live heat-generating player workstations/collectors (`cntApiary`, `cntDewCollector`, `workbench`, `chemistryStation`, `forge`, `cementMixer`, `campfire`) — they attract screamers (`live-workstation`). Use busted/collapsed variants (`cntWorkbenchBustedRandomLootHelper`, `cntCollapsed*`) or custom lootable blocks without `HeatMapStrength`. In a trader (`TraderArea`) players expect to loot them: place `cntWorkbenchBustedRandomLootHelper`, `cntForgeBustedRandomLootHelper`, `cntCementMixerBustedRandomLootHelper` and `cntChemistryStationBustedRandomLootHelper`, as all 5 vanilla traders do. A working one is an error (`trader-working-station`), and `cntCollapsedWorkbenchEmpty` has nothing to search (`trader-empty-station`). |

### Walls and counters that aren't full blocks

A prop, door or pane sits at a fixed depth in its own cell. Next to a half block, a plate, a post or a log the surface is
somewhere else in the neighbour's cell, and what you put there floats or can be looked past. Don't guess the depth:

- **Ask where the surface is.** `surfaces.surface(b, x, y, z, "north")` gives how far back a cell's face lies (`near`) and
  how much of it is flush; `surfaces.reach(name, rot)` does it for a shape. `surfaces.prop_box(b.game, name, rot)` gives
  the box of a prop, a door's leaf and frame included.
- **On the wall:** use the flush side of a half-thick wall, never the hollow one. `furnish.back_to` / `face` take the
  prop's HalfBlock or Offset variant when it reaches (elevator panels, conduits) and raise `ValueError` otherwise.
  `furnish.hang` returns False (`hanging-off-wall`).
- **On top:** the cell over a bottom half block or a flat plate starts above its surface, so a lamp, till, toilet or cabinet there
  hovers, also with its back to a full wall.
  Use a full block, or the half block turned to the top of its cell: `shapes.rot_toward("cubeHalf", "top")`
  (`floating-on-slab`). A roof slope carries nothing.
- **Doors:** `furnish.door(b, x, y, z, name, "south")`. Most doors stand at one face of their cell (north at rotation 0),
  glass and garage doors in the middle. In a half-thick wall only one turn seals, and it picks that one. `seal=True` makes
  the blocks beside and over the door full. Keep a wall block between a door and a window: a centred pane never meets the
  door's frame (`door-seen-past`). Trailer doors have no frame and leave a
  5 cm slit in any wall, which isn't reported.
  A sealed door can still stick out of a thin wall (`door-out-of-wall`): no turn fits a centred half wall (`cubeHalfCentered`), so
  build that wall of `cubeHalf` at the door's side. Don't fill only the blocks round the door, that leaves a bulge.
- **Tables:** `furnish.table(b, x0, z0, x1, z1, y, tex=..., top=...)` puts legs at the corners and thin plates between. A half block at the
  top of its cell hangs in the air (`hanging-in-air`), and its cell has no room for legs.
- **Sloping floors:** a wedge or ramp falls away under anything level. Put a full block in place of the wedge and let that be
  the seat, the plinth or the foot of the post (`hanging-in-air`).
- **Windows:** `furnish.window(b, lo, hi, outward)` picks the pane at the wall's depth: centred (`window01`,
  `windowIndustrial01Full`, `windowCentered`) in logs and thick walls, at the face (`windowStore*`,
  `windowIndustrial02Full`) on a half wall's or plate's solid side (`window-off-wall`).
- **Sinks:** `furnish.sink(b, x, y, z, back)` puts in the counter and the sink. `sinkKitchen` needs a square hole
  (`cntCounterHollowCabinet*`, `:plateCounterSquareHole`, `:counterWallMountSquare`), `counterMountedSinkCommercial` a
  round one (`cntCabinetGraniteSinkHoleRound`, `:plateCounterHole`, `:counterWallMountRound`), both at one rotation:
  2,102 of vanilla's 2,103 fit (`sink-misfit`).
- Call `surfaces.faults(b)` before `b.save`: it lists every one of these faults with its cell.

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
  "Loot on the way in" under Loot room in `poi-flow.md`. They count toward the tier's loot containers; the decor ones above don't.
