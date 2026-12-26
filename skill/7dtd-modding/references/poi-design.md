# Designing a POI that plays like a vanilla one

A POI that loads and passes `poi compare` can still feel wrong: chairs lined up beside desks, cabinets standing
in the open, a stair you have to jump off, a trap nobody can avoid, spotless walls. Everything here and in
`poi-flow.md` (route, fights, loot room, gated doors, stairs, what players noticed walking) and `poi-furnishing.md`
(which way props face, furniture, dressing) was either measured on v3.4 and v3.5 vanilla POIs or came from a
player walking a generated POI and saying what felt off. Read all three before building; each is short enough to
read in one go.

## Workflow

1. `7dtd-kit poi tier-spec <tier>`: size, sleepers, loot, doors, lights to aim for. Render two or three of its
   typical examples (`poi render`) and look at how they are dressed and damaged before drawing anything.
   `7dtd-kit poi palette <theme>` says what vanilla builds each part of such a building from (Shapes and detail,
   below), and `poi schemes <theme>` how vanilla finishes its outsides (Outside finish, below): choose the outside
   scheme, shapes and paints from them before writing the first `fill`.
2. Plan the **flow** first (`poi-flow.md`), as an ordered list of rooms and set pieces, then the floor plans.
3. Build with `prefab_builder.Builder` plus `furnish`, `exterior` and `details` (all in the kit's `sdtdkit/poi/scripts`; run
   your script with that folder on `sys.path` and `SEVEN_DAYS_TO_DIE` set). Seed `random.Random(<prefab name>)` so
   a rebuild is identical. Cubes are the frame, not the finish: every room and every outside wall gets its
   detail pass (`details`), and parts worth having ready-made come from `Builder.stamp`.
4. In the build script, walk the route with `furnish.walk`: every checkpoint reachable in order, and every
   shortcut you mean to prevent unreachable (walk with `off_limits=` the room or set piece that must not be
   skipped, `traps="avoid"`, or from outside). Fail the build when one breaks.
5. `7dtd-kit poi design <prefab>`: furniture, props facing the wrong way, stairs, false floors, dressing,
   exterior wear, banded paint on columns, the loot room's enclosure and gated-door wiring, what a player walking
   it notices (Walked in game, in `poi-flow.md`), and how plain each part of the building is, against the
   vanilla band of the tier. Fix every finding. Leave one only when it is a set piece you built on purpose (a
   collapsed flight shows as `stair-bottom-hangs`), and name it to the user when you hand over. Being under the
   tier's band for shapes, non-cube walls or wall decor is never deliberate: that is the boxy, plain look players
   notice first. If you think the user wants it plainer, quote the finding and ask.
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
| Outside walls (`wall_out`) | 40% houses, 39% shops, 27% industry | Houses: wood or brick, `windowTrim` + `windowTrimBottom` round windows, half blocks, poles. Shops: brick or concrete, half blocks, plates, `doorTrim1m`. Industry: plates, poles, I-beams, rust paint |
| Their top course (`wall_out_top`) | 1-6% | Never left as cubes. Houses: the eaves (`wedge60Tip`, `wedge60TipHalf`). Shops: a parapet of `cubeHalf`, `cubeQuarter`, plates |
| Their bottom course (`wall_out_base`) | 31-39% | `cubeTrimHalfSplit`, `cubeBaseboard`, half blocks, ramps and wedges for steps |
| Inside walls at the ceiling (`wall_in_top`) | 30-40% | `crown` (10% of those cells in houses, paint 121 Crown_oak), half-block bulkheads, floor joists, trusses |
| Inside walls at the floor (`wall_in_base`) | 28-40% | `cubeBaseboard` (also 4Sided, ChairRail), half blocks, plates |
| Ceilings | 49% houses, 59% shops | Houses: paint 62 Drywall_ceiling, wedges under a pitched roof. Shops: paint 106 Drop_ceiling01, half blocks and plates |
| Roofs | 9% houses, 39% shops | Houses: `wedge60Tip` 26%, `wedge60Incline` 12%, `wedge60` 11%, ramps; paint 66 Shingles_asphalt or 47 Clay_roof. Shops: flat, paint 148 Tarpaper, half blocks, plates |
| Floors | 61-85% | Mostly cubes; the paint does the work (75 polished wood, 36 carpet, 114 / 37 tile) |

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
  over it (lintel), and a `windowTrim` strip up each side, mirrored. In the median vanilla `residential` POI, 69%
  of the window cells have a trim piece next to them (`countryresidential` 69%, `oldwest` 83%). In the median
  `commercial` POI none do, and nine in ten frame under a fifth (shops band the wall blocks instead). Each piece runs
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
  open without stepped cubes hanging from ceilings), low side out, with `wedgeTipQuarter` / `gable3Quarter` on the
  ridge when the slopes meet on one cell. A ramp roof (one in one) takes `wedgeTipHalf` on the ridge. Eaves stick
  out one cell past the walls. Pass `ends=` and `inside_tex=` to `details.gable_roof` so gable end walls follow the
  slope and keep the interior wall paint inside instead of showing exterior siding slivers.

**Helpers** (`details.py`, on top of `Builder`):

| Call | Builds |
|---|---|
| `d.window_trim(b, lo, hi, outward)` | Sill, lintel and side strips round an opening, outside the wall; call again with the other side for the inside (before or after `d.crown`) |
| `d.trim_windows(b, x0, x1, z0, z1, y0, y1, sides)` | The same round every window group in a building's outside walls; leave out a side where a fire escape runs |
| `d.baseboard(b, x0, x1, z0, z1, y)` | The room's bottom wall course as `cubeBaseboard`, face in, paint kept |
| `d.crown(b, x0, x1, z0, z1, y)` | Crown moulding round the room's top cells, with inside corners |
| `d.course(b, x0, x1, z0, z1, y, shape)` | One course of the outside walls as a trim cube facing out: a plinth, a cornice |
| `d.parapet(b, x0, x1, z0, z1, y)` | A low wall round a flat roof (default `cubeHalf`) |
| `d.gable_roof(b, x0, x1, z0, z1, y, ridge, pitch, ends="woodShapes", inside_tex=...)` | A pitched roof with eaves, ridge pieces and closed gable ends (interior paint on the inside face) |
| `d.put_toward(b, x, y, z, name, *sides)` / `d.put_facing(...)` | Any one shape, by where its bulk or its front goes |

A one-thick wall has one bottom block: it can carry a baseboard inside or a plinth outside, not both. Paint
the pieces (`tex=paint(...)`) from the palette's paints for the part.

**Ready-made parts.** The game ships about 600 small prefabs in `Data/Prefabs/Parts`: porches, sheds, rooftop
clutter (`greeble_rooftop`), signs, fences, bus stops, doorways with trim, furniture groups, driveways.
`7dtd-kit poi parts [search]` lists them with sizes, `poi render <part> x.png` shows one, and
`b.stamp("part_porch_01", x, y, z, turns=0..3)` turns the part and returns what fitted. It copies blocks,
water and sign canvases. Ship the generated `_signs.xml` beside the prefab. Sleeper volumes and triggers stay
behind. Existing cells are kept unless you pass `replace=True`; onto a roof's plates that drops the part's base and
leaves the rest hovering, and `stamp` warns and lists those blocks in `floating`.

**Built wrong, found by walking** (`poi design` flags each; vanilla tier 3 trips them in about 5 POIs of 106):
`rail-across-walkway`, `wreck-facing-away`, `debris-on-stairs`, `hanging-over-door`, `loot-volume-wider-than-room`,
`hanging-beside-opening` (over a third of the hangings), `hanging-off-wall` (a picture, key rack, lamp, shelf or
moulding out from the hollow side of a half wall, a post or a pane; 47 of 387 vanilla tier 1-3 POIs), `door-seen-past`
(27 of 1,105), `door-out-of-wall` (25 of 487), `hanging-in-air` (a table without legs, a post over a slope; 18 of 487), `window-off-wall` (5 of 1,105), `sink-misfit` (1 of 1,105; all three in poi-furnishing.md, "Walls and
counters that aren't full blocks"), `prop-on-floor` (a prop vanilla hangs,
set on the floor: a modular closet's garment bag sinks through it; 8 of 387), `quest-loot-at-stash` (4 of 387), `window-frame-cut-short` (a side strip that stops where crown moulding or a
cupboard holds the next cell up the window; 10 of 387), `window-crowded` (33 of 387), `closet-in-the-open` (a
modular closet piece without walls round it: a hanger floating in the bedroom; 9 of 387), `hanging-crowded` (a picture right under a cupboard; 29 of 387), `hollow-counter-open`, `missing-corner-cabinet`,
`umbrella-without-table`, `prop-floating`, `device-facing-away`, `desk-facing-wall`, `lights-unlit`,
`live-workstation` (in a trader `trader-working-station` and `trader-empty-station`), `exterior-door-no-steps`, `weak-gated-door`, `post-cap-off-centre` (a pole in a corner of a
post's top or a half-depth bar sticking up; finish posts flush with `pillar100` or a cube; 1 of 387),
`floating-on-slab` (a block or prop over a plate laid flat, a bottom half block or a slope; 39 of 387. Only an info when it is just bags and piles),
`sign-letters-off-board` (letters whose board doesn't touch them: a sheet on the far side of its cell; vanilla 2 of 679 letters),
`hung-off-ceiling` (a ceiling light, pendant, lantern 4 or hanging fern with nothing meeting the top of its cell;
hang it in the cell right under the ceiling; 2 of 1,105), `ladder-over-stairs` (rungs or a ladder in the space over
a flight's steps; 3 of 1,105), and
`multiblock-overlaps` (an error: 13 of 1,105 vanilla POIs, where truck parts and rubble ramps are laid over each
other).
Two are listed for a person to judge, because vanilla does them on purpose too: `door-blocked` (4% of vanilla
doors are barricaded with furniture) and `stair-opening-part-railed`.

**Checked by `poi design`**: `mostly-plain-cubes` and `few-shapes` (against the tier), one `plain-<part>` finding
per part of the building that is plainer than nine in ten vanilla POIs, each naming what vanilla puts there for
the POI's theme, and `windows-unframed`. About one vanilla POI in ten trips each of these, so one finding on an
unusual building is fine; several mean the detail pass was skipped.

## Paint direction

Some paints have a horizontal pattern: bands, boards or panels (`94 Concrete_trim`, `49 Adobe_trim_white`,
`51 Drywall_creme_baseboard`, `87 Metal_plate_wall`, `141 Garage_door2`, `177/178 wainscotting`, `39`, `57`, `88`).
Vanilla runs each of them hundreds of times as a band along a wall and almost never up a 1-wide column. On a pillar
or pilaster the bands stack like plates. Paint columns with `76 concrete_wall`, `161 Concrete_grey`,
`151 Concrete_white`, `169 GraniteBlack` or `118 oak`, or leave the shape's own texture; keep trim paints for
sills, slab edges, plinths and parapet caps. `poi design` flags `banded-paint-on-column`. `16 Log_cabin` and
`125 Wood_barricade` belong on wall corners and door jambs (log and board ends) but never on a free-standing post,
where they read as flat logs on a cube: use 12 Wood_black or 11 Rough_cut_wood. On stair steps those two and 57, 88,
141 and 177 stack up the flight (`banded-paint-on-stairs`); vanilla's wooden steps mostly take 118, 12 or 11.

## Outside finish

The outside is the first thing a player sees, and grey concrete with some brick and broken parts is the look players
complain about: every POI of a pack reads as the same building. Vanilla v3.5 outside walls (body and bottom
course) were measured, counting only faces that look at outdoor air. The median house or farm shows 1-5% bare
concrete, the median shop or factory 11-12%, and downtown 18%. Nine in ten POIs of a theme stay under 23-33%
(downtown 42%, oldwest 2%). Bridges, tunnels and culverts are not buildings and are left out. The first scripted pack ran 27-96%, with a median of 64%.

**Choose the scheme before the first `fill`.** `7dtd-kit poi schemes <theme>` lists each vanilla POI's outside walls,
finishes most used first (material, paint, share of the wall faces), with its bottom course and roof.
`main_finishes` counts how many POIs use each finish as their main one. Use `--material wood` (or brick,
corrugatedMetal) to filter, and `poi render <poi> x.png` to see one. A scheme is:

- **A main finish** on a third to a half of the wall faces.
- **A second finish** on a lower storey, a wing, a gable, the side and back walls, or a porch. Three in five vanilla
  POIs use two or three materials among their top three finishes, such as brick below wood siding, or stucco with a
  wood trim colour.
- **Trim and base** in a third paint: sills, plinths, corner boards.
- **A roof** from the theme's roof paints.

| Theme | Main wall finishes vanilla uses | Roof |
|---|---|---|
| residential | wood siding (`woodShapes` paint 19 blue, 20 green, 21 white, 22 yellow, 38 tan), 12 Wood_black, 23/25/35 painted wood; brick (unpainted, 65 BrickBrown, 84 Brick_decayed); stucco 45 Adobe_tan, 46 peach, 48 white, 68 Plaster on brick or concrete | 66 Shingles_asphalt, 47 Clay_roof over stucco, 172 diamond shingles |
| countryresidential, rural | wood siding 19-22, 38, 12 Wood_black, 125 barricade boards; barns and sheds in `corrugatedMetalShapes` 133 beige striped, 15 Rust_black or unpainted | 66, 148 Tarpaper on sheds, 55 Shingles_old, 136 Green_metal_roof, 183 metal_roof, 82 Wrought_iron_metal |
| commercial, countrytown | brick 65, 100 Paintedbrick, 64 Brick01, 150 Tanbrick02, 84; stucco 48, 45, 46 on concrete or brick; corrugated metal fronts | 148 Tarpaper, flat |
| downtown | brick (48 whitewashed, 84, 65, unpainted), concrete 48 Adobe_white, unpainted corrugated metal panels | 148 Tarpaper |
| industrial | corrugated metal 15 Rust_black, 133, 54, 89 Smokestack_white, 140 Blue_metal_roof; brick unpainted, 100, 84; `steelShapes` 15 | 148, unpainted metal |
| oldwest | `woodShapes` 12 Wood_black, 86 WoodPaneling_burnt, 181 wood_western | 17 Shingles_wood |

- **Build each wall in the material its paint shows.** Vanilla puts 98% of its siding paints on `woodShapes`, and
  stucco on concrete, brick or wood. The material sets hit points, what a zombie breaks through, and the broken
  pieces: `furnish.broken_wall` breaks a `woodShapes` wall into wood pieces and keeps each wall block's paint.
- **Save the grey concrete paints** (2, 6, 76, 151, 161, 162, 182) for sills, plinths, parapet caps, foundation
  lines, loading docks and an industrial base, not whole walls. `details.parapet` and the `exterior` paving default
  to unpainted concrete. Pass `name=` / `tex=` from the scheme for a parapet.
- **In a pack, give each POI its own main finish and roof.** Make neighbours on one street differ: brick beside stucco
  beside siding. `poi design` flags `bare-concrete-outside` when the walls show more bare concrete than nine in
  ten vanilla POIs of the theme and over 20%. Before dressing, run `7dtd-kit poi pack <folder or prefabs>`. It
  lists every POI's walls, base and roof side by side and holds the pack against random packs of vanilla POIs of
  the same size and themes (all of vanilla for a theme with too few POIs). `pack-looks-alike` means the POIs share more of their walls than 99 in 100 vanilla
  packs and over 35%; it lists the most alike pairs to change first. `pack-shared-finish` names one finish that too many of
  them are built in. Fix both like `poi design` findings.
- Damage follows the material: `brickShapes:brickDestroyed*` in brick, `woodHalfDestroyed*` and `plateDestroyed*`
  in wood and metal siding. `poi edit weather` wears each paint by what lies under it.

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
