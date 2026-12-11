# Designing a POI that plays like a vanilla one

A POI that loads and passes `poi compare` can still feel wrong: chairs lined up beside desks, cabinets standing
in the open, a stair you have to jump off, a trap nobody can avoid, spotless walls. Everything below was either
measured on v3.4 vanilla POIs or came from a player walking a generated POI and saying what felt off.

## Workflow

1. `7dtd-kit poi tier-spec <tier>`: size, sleepers, loot, doors, lights to aim for. Render two or three of its
   typical examples (`poi render`) and look at how they are dressed and damaged before drawing anything.
2. Plan the **flow** first (below), as an ordered list of rooms and set pieces, then the floor plans.
3. Build with `prefab_builder.Builder` plus `furnish` (both in the kit's `sdtdkit/poi/scripts`; run your script
   with that folder on `sys.path` and `SEVEN_DAYS_TO_DIE` set). Seed `random.Random(<prefab name>)` so a rebuild
   is identical.
4. In the build script, walk the route with `furnish.walk`: every checkpoint reachable in order, and every
   shortcut you mean to prevent unreachable (walk with `off_limits=` the room or set piece that must not be
   skipped, `traps="avoid"`, or from outside). Fail the build when one breaks.
5. `7dtd-kit poi design <prefab>`: furniture, props facing the wrong way, stairs, false floors, dressing,
   exterior wear, banded paint on columns, the loot room's enclosure and gated-door wiring, against the vanilla
   band of the tier. Fix every
   finding, or know why it's deliberate (a collapsed flight shows as `stair-bottom-hangs`).
6. `poi edit weather` for worn paint and chipped trim, then render it from all four sides and cut-away floors
   (`--ymax`), and show the user.
7. In game: `prefab_place` on flat ground on a fresh instance, `stability` over its bounds (`would_fall` must be
   empty), then join with the agent client (`player_mode {god: true}`, zombies spawn) and `walk_to` through the
   places that matter, with `client shot`s. Places on already generated chunks keep the world's trees, so a tree
   inside the building is a test artifact, not the prefab.

## Flow

Vanilla POIs are a route, not a floor plan. Players expect:

- **One way through**, room after room, ending at the loot room, with a way back out (a drop, a ladder to the
  roof and a fire escape down).
- **A door that only opens from somewhere else**: the route meets a locked door, and the key rack or switch that
  opens it is in a side room or at the end of a detour (below).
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

## Loot room

The loot room fits the building. Vanilla tier 3: only 15 of 106 POIs have a vault door anywhere and about 5 put
the loot in a steel-walled room (army camps, bunkers, a bank). Everywhere else the loot room is built from the
building's own walls and is hidden by how you get to it:

- behind a locked door whose key rack or switch is elsewhere (the most common closed loot room);
- a back office, storeroom, staff room or manager's office off the last room of the route;
- an attic or cellar reached by a hatch or ladder, or a room you only reach by dropping through a floor;
- a room behind a breakable wall or a false bookcase, with the boss sleepers inside.

A steel vault in a library, house or shop reads as wrong to players; keep `vaultDoor01` and steel walls for banks,
gun shops, bunkers and the military. `poi design` flags `loot-room-vault` when the room round the biggest stash
cluster has a vault door or is mostly steel and the POI's tags don't call for it.

## Gated doors (key racks, switches)

Vanilla gates a door in about half of its tier 2-4 POIs (49 of 106 at tier 3): the door is locked (block meta 4)
and a source elsewhere fires it with `Unlock` set, which unlocks it and swings it open. Sources: `keyRackWood01`
(houses, old buildings), `keyRackBoxMetal01` (shops, offices, commercial), `powerSwitch01/02` (industrial, also
rolling gates and lights). The median distance between source and door is 10 blocks (p25 4, p75 18).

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
  `no-gated-door` (info) when there is none.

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
| Pictures, posters, bulletin boards, clocks | Back to the wall (`furnish.back_to`). Eye height: the cell above the floor cell. |
| Ceiling lights (`recessedLight`) | In the cell under the slab, rotation 2. |

## Stairs and walkways

- Solid stairs: `concreteShapes:stairsFilledVerticalUV` (the most used in vanilla) on full cubes. `stairsHollow`
  has a sloped underside: on a cube it leaves a triangular notch on every step's side; vanilla puts it on
  `rampInclineFiller`. `furnish.stair_flight` fills under the flight and clears headroom.
- The top step at height y leads onto a floor block **at y** (the landing's top is flush with the step). A landing
  one higher makes the player jump, the most noticeable mistake (`stair-top-needs-jump`).
- Railed stairs (`stairsFilledRailingMetalLeft/Right`) are 1x2x1: keep the top step plain where its rail would
  poke through the floor above. Rails go on the open side; check which side by climbing direction.
- Fire escapes: `corrugatedMetalShapes:stairsRailingMetal` (thin, 1x2x1, rail on the right when climbing, so run
  flights with the wall on the left). Its landing is a catwalk **one above** the top step. Catwalk plates
  (`catwalkV2`) sit at the bottom of their cell and you walk in that cell; edges use the combined
  `catwalkV2Rail` / `catwalkV2RailCorner` pieces (rail rotation 0 south, 1 west, 2 north, 3 east; corner r covers
  r - 1 and r). Anchor every platform to the wall: `stability` must not list it in `would_fall`.
- Rails: rail every open edge. A missing rail must read as broken (a snapped flight above it, rubble), never as
  forgotten.

## Dressing

Bands for tier 3 (from `poi design`, per 100 floor cells): floor debris p25 2.7 / median 4.6 / p75 8.0; wall
decor 3.3 / 5.6 / 9.8. `furnish.dress_room` defaults land near the median once set-piece rubble is counted.

- Floor: `garbage_decor1-3`, `newspaperDecor01-04`, `rubbishDecor01-13`, `bloodDecor01/02/05/06`, small rubble
  under damage, `glassBroken_01/02` under broken windows. Thin these round doorways and stair feet.
- Walls: pictures, paintings, wanted posters, calendars, bulletin boards, clocks, exit signs over the exits.
- Loot containers that look like junk (`cntTrashPile*`, book piles with `RandomLootHelper`) count against the
  tier's loot budget; the decor ones above don't.

## Paint direction

Some paints have a horizontal pattern: bands, boards or panels (`94 Concrete_trim`, `49 Adobe_trim_white`,
`51 Drywall_creme_baseboard`, `87 Metal_plate_wall`, `141 Garage_door2`, `177/178 wainscotting`, `39`, `57`, `88`).
Vanilla runs each of them hundreds of times as a band along a wall and almost never up a 1-wide column. On a pillar
or pilaster the bands stack like plates. Paint columns with `76 concrete_wall`, `161 Concrete_grey`,
`151 Concrete_white`, `169 GraniteBlack` or `118 oak`, or leave the shape's own texture; keep trim paints for
sills, slab edges, plinths and parapet caps. `poi design` flags `banded-paint-on-column`.

## Outside

No vanilla building is pristine. Tier 3 medians: ~20% of window cells broken or boarded (p25 12%), 1.5% of the
outside surface made of destroyed or broken shapes (downtown and commercial lots run higher, p75 4.3%), ~30
pieces of junk on the lot.

- Windows: `window01Broken` / `Broken02` in whole windows, `woodShapes:windowBoarded` on the ground floor and
  wherever a window must not become a route.
- Walls: ragged patches of `brickShapes:brickDestroyed01-05` (they look like real holes but block movement), a
  crumbled run of parapet with its rubble on the roof, a cracked-through ceiling where a doorway is choked.
- Lot: junk, rubble, a burnt-out car (`burntSedan01`), dumpsters in the alley.
- Then `7dtd-kit poi edit weather` for worn paint and chipped trim.
