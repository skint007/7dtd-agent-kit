"""Building blocks for a POI made with prefab_builder.Builder: furniture placed the way vanilla places it, stairs
that don't need a jump, fire escapes with their rails on the outside, smashed walls whose wreckage leans on what
still stands, knocked-out and boarded windows, doors a key rack or switch opens, room dressing that keeps stairs
and doors clear, and a route walker that proves the intended path works and the shortcuts don't.

These conventions come from v3.4 and v3.5 vanilla POIs and player feedback (see the skill's references/poi-furnishing.md). Coordinates
are prefab-local: x east, y up, z north. Sides are "north", "east", "south", "west".

    from prefab_builder import Builder
    import furnish as f
    b = Builder(42, 24, 42); rng = random.Random("my_poi")
    f.desk(b, rng, 10, 4, 12, "north", monitor=True)
    f.door(b, 9, 4, 0, "interiorHouseDoorWhite", "south")  # in a wall of any thickness, its frame meeting the wall
    f.window(b, (4, 5, 0), (5, 6, 0), "south")            # a pane at the wall's depth
    f.sink(b, 2, 4, 9, "west")                            # a counter with the right hole and the sink in it
    f.back_to(b, 3, 4, 20, "cntToilet03", "west")         # each prop's own front, from fronts.json
    f.face(b, 8, 4, 14, "oldChair1Brown", "north")
    f.stair_flight(b, 5, 4, 9, "north", steps=6, width=2, rail="right")
    f.dress_room(b, rng, 5, 13, 8, 15, 4)
    f.gated_door(b, door=(9, 15, 25), source=(13, 16, 11), back="east", index=2)
    f.tidy(b)                                             # junk off the stairs, hangings off the doors, wreckage turned
    seen = f.walk(b, start, gates={(9, 15, 25): (13, 16, 11)})
"""
import functools
from collections import deque

import numpy as np

import fronts
import shapes
import surfaces
from fronts import UnknownFront  # noqa: F401  (re-exported for scripts)
from prefab_builder import BACK_TO, FACING, paint  # noqa: F401  (BACK_TO / FACING only hold for north-facing props)

STEP = {"north": (0, 1), "east": (1, 0), "south": (0, -1), "west": (-1, 0)}
OPPOSITE = {"north": "south", "south": "north", "east": "west", "west": "east"}
CLIMB_ROT = {"south": 0, "west": 1, "north": 2, "east": 3}      # block stairs: rotation r climbs this way
DESK_ROT = {"north": 0, "east": 1, "south": 2, "west": 3}       # desk rotation whose open (sitting) side faces that way

STAIR = "concreteShapes:stairsFilledVerticalUV"                 # vanilla's solid stair; sits on a cube without a notch
STAIR_RAIL = {"right": "concreteShapes:stairsFilledRailingMetalRight", "left": "concreteShapes:stairsFilledRailingMetalLeft"}
THIN_STAIR = "corrugatedMetalShapes:stairsRailingMetal"        # fire-escape stair, 1x2x1, a rail on both sides
# Catwalk plates by where their rails stand (shapes.edges): none, one edge, both long edges, two edges that meet.
# catwalkV2Rail is the two-rail piece, not a one-rail one: used along a platform's outer edge it puts a second
# rail down the middle of the walkway.
WALK, WALK_SINGLE, WALK_RAIL, WALK_CORNER = ("corrugatedMetalShapes:catwalkV2", "corrugatedMetalShapes:catwalkV2RailSingle",
                                             "corrugatedMetalShapes:catwalkV2Rail", "corrugatedMetalShapes:catwalkV2RailCorner")
RAIL_ONLY = "corrugatedMetalShapes:catwalkV2RailOnly"          # a rail and nothing else, on one edge of its own cell
HALF_WRECK = ("concreteHalfDestroyed05Left", "concreteHalfDestroyed05Right", "concreteHalfDestroyed06",
              "concreteHalfDestroyed07Left", "concreteHalfDestroyed07Right", "concreteHalfDestroyed08")
# the same broken edges in wood (vanilla breaks wood walls with these, painted like the wall)
WOOD_HALF_WRECK = tuple(n.replace("concrete", "wood", 1) for n in HALF_WRECK)
BRICK_WRECK = tuple(f"brickShapes:brickDestroyed0{i}" for i in range(1, 6))
FLOOR_RUBBLE = ("rubblePileConcreteSmall", "rubblePileCement", "rubblePileBricksSmall", "rubblePileConcreteSmall")
FLOOR_JUNK = (["garbage_decor1", "garbage_decor2", "garbage_decor3"] * 3 + [f"newspaperDecor0{i}" for i in range(1, 5)] * 3 +
              [f"rubbishDecor{i:02d}" for i in (1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13)] +
              ["bloodDecor01", "bloodDecor02", "bloodDecor05", "bloodDecor06"] + ["rubblePileConcreteSmall"] * 2)
PICTURES = ("pictureSmallRandomHelper", "pictureMediumRandomHelper", "paintingPictureRandomHelper", "pictureLargeRandomHelper")
WALL_HANG = (*PICTURES, "signPosterWantedMissing01", "signPosterWantedMissing02", "posterCalendarWorkingStiff",
             "signBulletinBoard01", "signBulletinBoard02")
CLOCKS = ("wallClock", "wallClockBroken")       # face south at rotation 0, unlike the hangings: fronts.py knows
# Things to search that lie about a room, in vanilla's proportions over every quest POI: trash piles, bags, clothes,
# coolers. Without them a building's loot is its furniture (much of which comes up empty) and the loot room.
LOOSE_LOOT = ([f"cntTrashPile0{i}" for i in (1, 1, 2, 3, 7)] * 2 + [f"cntTrashPile0{i}" for i in (4, 5, 6, 9)] +
              ["cntBagsRandomLootHelper"] * 5 + ["cntClothesPileFloor01"] * 2 + ["cntCoolerRandomLootHelper"] * 2 +
              ["cntSportsBag01RandomLootHelper", "cntSportsBag02RandomLootHelper", "cntLuggageMediumRandomLootHelper"])
HOUSE_LOOT = LOOSE_LOOT + ["cntbasketLaundryWhiteRandomLootHelper"] * 3 + ["cntShoesPileRandomLootHelper", "cntLuggagePileBRandomLootHelper"]


def _whole(place):
    """A placer of several steps that puts everything back when one of them raises, so a script that catches the error
    goes on from the prefab it had."""
    @functools.wraps(place)
    def run(b, *args, **kwargs):
        grids = {k: getattr(b, k).copy() for k in ("blocks", "density", "damage", "textures", "water")}
        maps = {k: dict(getattr(b, k)) for k in ("canvases", "reserved", "children_of", "triggers")}
        shared = {c: set(owners) for c, owners in b._shared.items()}
        try:
            return place(b, *args, **kwargs)
        except Exception:
            for k, v in grids.items():
                getattr(b, k)[...] = v
            for k, v in maps.items():
                getattr(b, k).clear()
                getattr(b, k).update(v)
            b._shared.clear()
            b._shared.update(shared)
            raise
    return run


# ---- small queries -------------------------------------------------------------------------------

def solid(b, x, y, z):
    n = b.name(x, y, z)
    return n not in ("air", "child") and b.game.props(n).get("Shape") != "ModelEntity"


def is_step(name):
    """Stairs, ramps and catwalks: things people walk up or along, where junk underfoot gets in the way."""
    n = name.lower()
    if "railonly" in n or "railing" in n and "stairs" not in n:
        return False                                     # a rail on its own is not something you walk on
    return "stairs" in n or "ramp" in n or "catwalk" in n or "ladder" in n


def free_floor(b, x, y, z):
    """Two empty cells with something solid under them that reaches the floor of the lower one: over a bottom half block
    or a plate laid flat, what is put down hovers."""
    return (b.is_air(x, y, z) and b.is_air(x, y + 1, z) and solid(b, x, y - 1, z)
            and surfaces.surface(b, x, y - 1, z, "top").near <= surfaces.SHORT)


def clear_of_steps(b, x, y, z):
    """False on a stair, a ramp or a catwalk, and on the floor cell at the head or foot of one: the cells a
    player has to pass through. Floor junk there catches feet (a player reported being stopped by rubbish on a
    stair's top step), and vanilla keeps its stairs clear."""
    if is_step(b.name(x, y - 1, z)):
        return False
    return not any(is_step(b.name(x + dx, yy, z + dz)) for dx, dz in STEP.values() for yy in (y - 1, y))


def covered_cells(b, x, y, z, name, rot):
    """Every cell a block takes up at a rotation: its own and those of its other halves."""
    return [(x, y, z)] + b.other_cells(x, y, z, name, rot)


def closes(b, x, y, z, side):
    """True when the block in a cell closes that cell's face on `side`: something a moulding can sit against or a
    picture hang on. A full cube does; a window pane, a pole, a piece of trim, the open front of a built-in
    bookshelf and the hollow side of a half-thick wall don't."""
    if not b.inb(x, y, z) or not solid(b, x, y, z):
        return False
    name, rot = b.name(x, y, z), b.rot(x, y, z)
    if not shapes.known(name) or rot >= 24:
        return True
    return shapes.covers(name, rot, side) >= 0.9


BEDS = ("bed02", "bedMadeNoFrame", "bedMessyNoFrame", "bedNoFrame")


def bed_backed(b, cells, front):
    """Check the whole headboard, including the second half of a double bed in any rotation."""
    dx, dz = STEP[front]
    return all((x - dx, y, z - dz) in cells or closes(b, x - dx, y, z - dz, front)
               and not b.name(*b.reserved.get((x - dx, y, z - dz), (x - dx, y, z - dz))).startswith("cnt")
               for x, y, z in cells)


def stair_backing(b, x, y, z):
    """A step or the solid fill under a flight that descends to the hanging's level.
    Stop at the foot of the flight so an upstairs stair cannot disqualify a wall downstairs."""
    for h in range(y, b.sy):
        n = b.name(x, h, z)
        if "stairs" in n.lower():
            r = b.rot(x, h, z)
            if r > 3:                                      # turned on its side or upside down as trim
                return False
            dx, dz = STEP[fronts.SIDES[r]]
            return all("stairs" in b.name(x - i * dx, h - i, z - i * dz).lower()
                       and b.rot(x - i * dx, h - i, z - i * dz) == r for i in range(1, h - y + 1))
        if not solid(b, x, h, z):
            break
    return False


def over_stairs(b, x, y, z):
    """Keep the steps and the space at the foot clear of wall art at eye height."""
    for h in (y, y - 1, y - 2):
        if h < y and closes(b, x, h, z, "top"):
            break                                          # a floor separates the art from the flight below
        if "stairs" in b.name(x, h, z).lower() and b.rot(x, h, z) < 4:
            return True
        for r, side in enumerate(fronts.SIDES):
            dx, dz = STEP[side]
            if "stairs" in b.name(x + dx, h, z + dz).lower() and b.rot(x + dx, h, z + dz) == r:
                return True
    return False


def plain_wall(b, x, y, z, face=None):
    """A wall block with nothing in it: not a window, a door or a gap. face: the side of it something is to hang
    on, which the block must close (closes)."""
    n = b.name(x, y, z)
    return (b.inb(x, y, z) and solid(b, x, y, z) and "window" not in n.lower() and not is_window(n) and "oor" not in n
            and (face is None or closes(b, x, y, z, face)) and not stair_backing(b, x, y, z))


def fills_cell(b, x, y, z):
    """A prop that takes up its cell (a cupboard, a counter, a shelf, a closet): not wall, a door, a light or
    floor junk. Cupboards and counters are shape blocks like walls are, and an armoire's doors make the walker
    take it for a door, so those go by their cnt name."""
    if not b.inb(x, y, z):
        return False
    cnt = b.name(*b.reserved.get((x, y, z), (x, y, z))).startswith("cnt")
    return kind(b, x, y, z) == "block" and (cnt or not solid(b, x, y, z)) or kind(b, x, y, z) == "door" and cnt


def height_above_floor(b, x, y, z):
    """Cells between the floor cell someone stands in and (x, y, z): 0 at foot level, 1 at eye level."""
    f = y - 1                                              # past a cabinet or a counter to the room's floor
    while f > 0 and (not solid(b, x, f, z) or b.name(*b.reserved.get((x, f, z), (x, f, z))).startswith("cnt")):
        f -= 1
    return y - f - 1


def over_door(b, x, y, z):
    """True when the wall cell (x, y, z) is the lintel over a door or a door itself: the cell's own block, or
    either of the two cells below it, is a door."""
    for h in (y, y - 1, y - 2):
        c = (x, h, z)
        n = b.name(*b.reserved.get(c, c))
        if kind(b, *c) == "door" and "Trim" not in n and not n.startswith("cnt"):
            return True
        if h < y and solid(b, *c):
            return False
    return False


CLOCK_HEIGHT = 2        # clocks hang in the third cell up (height_above_floor 2) or higher, over the pictures


def hang(b, x, y, z, name, side, tex=0, clear=1):
    """Hang a picture, poster, board or clock on the wall on `side` of the cell. Refuses (returns False) unless
    every cell it covers is empty and has plain wall behind it whose face is flush with the cell, and the wall
    stays plain for `clear` cells past each end: a two-wide board with one half across a door, a painting jammed
    against a window frame, one across the front of a built-in bookshelf or floating half a block off the hollow
    side of a half-thick wall is the mistake this stops. (A room corner is fine; an opening is not.) It also wants
    room round it, as vanilla gives its hangings: nothing standing in the cell above (1% of vanilla's are under
    a cupboard) or in the cells beside it (9%), and no door within two cells along the wall (6%), nor under it
    (the wall over a door is the exit sign's: exit_sign). A clock goes CLOCK_HEIGHT or more cells above the floor."""
    rot = fronts.rot_back_to(name, side)
    dx, dz = STEP[side]
    cells = covered_cells(b, x, y, z, name, rot)
    if name.startswith(CLOCKS) and min(height_above_floor(b, cx, cy, cz) for cx, cy, cz in cells) < CLOCK_HEIGHT:
        return False
    for cx, cy, cz in cells:
        if not b.inb(cx, cy, cz) or not b.is_air(cx, cy, cz) or not plain_wall(b, cx + dx, cy, cz + dz, OPPOSITE[side]):
            return False
        if over_stairs(b, cx, cy, cz) or fills_cell(b, cx, cy + 1, cz) or over_door(b, cx + dx, cy, cz + dz):
            return False
    if not name.startswith("signExit") and at_door(b, cells):
        return False                                       # in front of a door or on its lintel
    ax, az = abs(dz), abs(dx)                                 # one step along the wall
    for cx, cy, cz in cells:
        for sgn in (1, -1):
            for k in range(1, max(clear, 2) + 1):
                ex, ez = cx + sgn * k * ax, cz + sgn * k * az
                if (ex, cy, ez) in cells:                     # still under the hanging
                    continue
                if k == 1 and fills_cell(b, ex, cy, ez):
                    return False
                if solid(b, ex, cy, ez):                      # the corner wall: nothing further along this way
                    break
                if k <= clear and not plain_wall(b, ex + dx, cy, ez + dz):
                    return False
                w = (ex + dx, cy, ez + dz)
                if kind(b, *w) == "door" and "Trim" not in b.name(*b.reserved.get(w, w)):
                    return False                              # (the walker takes door trim for a door)
    b.put(x, y, z, name, rot, tex)
    return True


EXIT_SIGN = "signExitFrameMount"


def exit_sign(b, door, side, name=EXIT_SIGN):
    """Hang an exit sign on the wall right over a door (its parent cell `door`), on the `side` of the wall it is
    read from: the cell above the door's top, where vanilla hangs almost all of them. Returns False when that cell isn't
    free or the wall over the door doesn't close its face."""
    if kind(b, *door) != "door" or b.name(*door).startswith("cnt"):
        raise ValueError(f"{b.name(*door)} at {door} is not a door")
    cells = covered_cells(b, *door, b.name(*door), b.rot(*door))
    top = max(c[1] for c in cells)
    dx, dz = STEP[side]
    for cx, cy, cz in sorted(cells):
        if cy != top:
            continue
        sx, sy, sz = cx + dx, top + 1, cz + dz
        rot = fronts.rot_back_to(name, OPPOSITE[side])
        try:
            sign = covered_cells(b, sx, sy, sz, name, rot)
        except ValueError:
            continue
        if all(b.inb(*c) and b.is_air(*c) and closes(b, c[0] - dx, c[1], c[2] - dz, side) for c in sign):
            b.put(sx, sy, sz, name, rot)
            return True
    return False


# what may stand at a window (as design's layout check lets it): curtains and blinds, plants, a sink under it, signs
VIEW_OK = ("curtain", "blind", "plant", "vine", "tree", "mushroom", "cobweb", "spiderWeb", "light", "recessedLight", "sign",
           "sink", "shower", "tarp", "rollUp", "projector", "chainlink", "bandit", "questGenerator", "trapWindow", "sleeper",
           "infestedSleeper", "cntQuest")


def is_window(name):
    """A window: a window shape, or a pane of glass block (shop-front glassBusinessBlock, glassBulletproofBlock)."""
    n = name.lower()
    glass = n.startswith("glass") and n.endswith("block")
    return (glass or "window" in n) and not any(w in n for w in ("trim", "curtain", "blind", "shutter", "awning", "sill", "drapes"))


def at_window(b, cells):
    """A window beside any of the cells (a prop there stands in front of it). The window's own wall cells aside."""
    def name(c):                                           # a wide window's other panes are its children
        return b.name(*b.reserved.get(c, c))
    return next(((cx + dx, cy, cz + dz) for cx, cy, cz in cells for dx, dz in STEP.values()
                 if (cx + dx, cy, cz + dz) not in cells and is_window(name((cx + dx, cy, cz + dz)))
                 and "oor" not in name((cx + dx, cy, cz + dz))), None)


MOUNTED = ("tv", "picture", "painting", "poster", "signPoster", "signBulletin", "wallClock", "wallMirror", "calendar",
           "breakerBox")


def at_door(b, cells):
    """A door beside any of the cells, or under the wall cell beside one (its lintel)."""
    for cx, cy, cz in cells:
        for dx, dz in STEP.values():
            c = (cx + dx, cy, cz + dz)
            if c not in cells and b.inb(*c) and (kind(b, *c) == "door" and not b.name(*b.reserved.get(c, c)).startswith("cnt")
                                                 or over_door(b, *c)):
                return c
    return None


def door_way(b, cells):
    """A door whose way through any of the cells is in: the cell straight in front of or behind a door leaf, at the
    door's foot or head height. Returns the door's cell or None."""
    for cx, cy, cz in cells:
        for dx, dz in STEP.values():
            for dy in (0, -1):
                c = (cx + dx, cy + dy, cz + dz)
                if c in cells or not b.inb(*c) or kind(b, *c) != "door":
                    continue
                par = b.reserved.get(c, c)
                n = b.name(*par)
                if n.startswith("cnt") or "Trim" in n or "atch" in n:
                    continue
                leaf = [o for o in [par] + list(getattr(b, "children_of", {}).get(par, [])) if o[1] == par[1]]
                xs, zs = {o[0] for o in leaf}, {o[2] for o in leaf}
                along_x = len(xs) > 1 or len(zs) == 1 and b.rot(*par) % 2 == 0
                if (dz != 0) == along_x and 0 <= cy - par[1] <= 1:   # across the doorway, not along its wall
                    return c
    return None


def double_of(b, single):
    """The game's double door of the make `single` is (commercialDoorV2Grey -> commercialDoorDoubleV2Grey,
    interiorDoorOldOak -> interiorDoorOldDoubleOak, oldWoodDoor -> oldWoodDoorDouble), or None."""
    if "Double" in single:
        return single
    for i in sorted(range(len(single) + 1), key=lambda i: (single[:i].endswith("Door") is False, -i)):
        cand = single[:i] + "Double" + single[i:]
        if b.game.exists(cand) and (b.game.multidim(cand) or (1, 1, 1))[0] == 2:
            return cand
    return None


@_whole
def double_door(b, a, c, y, single, locked=False):
    """One double door across the two side-by-side cells a and c ((x, z) pairs) of a doorway at foot height y,
    the double of `single`'s make (double_of), turned the way its frame meets the walls beside it (raises when neither
    way does: see door). Clears the 2x2 opening first (refusing a block that reaches outside
    it) and moves a key rack's or switch's wiring from a door it replaces to the double. Returns the parent cell."""
    name = double_of(b, single) or single
    if (b.game.multidim(name) or (1, 1, 1))[:2] != (2, 2) or b.game.props(name).get("BlockTag") != "Door":
        raise ValueError(f"{single} has no double door in the game: set two doorways apart instead")
    (ax, az), (cx, cz) = sorted([tuple(a), tuple(c)])
    if abs(ax - cx) + abs(az - cz) != 1:
        raise ValueError(f"{a} and {c} are not side by side")
    want = {(ax, az), (cx, cz)}
    fits = [(px, pz, rot) for rot in ((0, 2) if az == cz else (1, 3)) for px, pz in sorted(want)
            if {(o[0], o[2]) for o in b.other_cells(px, y, pz, name, rot) if o[1] == y} | {(px, pz)} == want]
    if not fits:
        raise ValueError(f"no turn of {name} fits {sorted(want)}")
    gaps = [surfaces.door_gaps(b, px, y, pz, name, rot) for px, pz, rot in fits]
    fit = next((f for f, g in zip(fits, gaps) if not g), fits[0] if surfaces.is_loose(name) else None)
    if fit is None:
        raise ValueError(_door_open(b, name, (fits[0][0], y, fits[0][1]), gaps[0]))
    cells = [(x, h, z) for x, z in sorted(want) for h in (y, y + 1)]
    if not all(b.inb(*c) for c in cells):
        raise ValueError(f"{name} at {sorted(want)}, y {y} reaches outside the prefab")
    parents = {b.reserved.get(c, c) for c in cells}       # what stands there now, by its parent cell
    if any(p not in cells or any(k not in cells for k in b.children_of.get(p, ())) for p in parents):
        raise ValueError(f"the opening {sorted(want)} at y {y} holds part of a block that reaches outside it")
    wiring = [b.triggers[p] for p in sorted(parents) if p in b.triggers]       # a switch's or key rack's door
    locked = locked or any(int(b.blocks[p[2], p[1], p[0]]) >> 22 & 4 for p in parents)   # keeps its lock
    if len(set(wiring)) > 1:
        raise ValueError(f"the doors at {sorted(want)} are wired to different controls: one double door takes one")
    for p in parents:
        b.triggers.pop(p, None)
    for p in parents:                                     # clearing a parent frees its other halves
        if not b.is_air(*p):
            b.put(*p, "air")
    px, pz, rot = fit
    b.put(px, y, pz, name, rot)
    if locked:
        b.lock(px, y, pz)
    if wiring:
        b.triggers[(px, y, pz)] = wiring[0]               # the wiring moves to the double's parent
    return (px, y, pz)


def _door_open(b, name, cell, gaps):
    return (f"{name} at {cell} can be looked past ({', '.join(f'{v:.2f} at the {k}' for k, v in gaps.items())}) whichever "
            "way it is turned: the blocks beside and over it stop short of its frame. Make them full blocks (door(..., "
            "seal=True) does), use half blocks on the door's side of the cell, or leave a wall block between it and a window")


@_whole
def door(b, x, y, z, name, facing, locked=False, seal=False):
    """Put a door into a wall with its frame meeting the wall: (x, y, z) is the wall cell at its foot (a wide door's
    parent cell), `facing` the side of the wall its front goes to when both sides seal. Most doors stand at one face of their
    cell and glass doors in its middle, so in a half-thick wall only one turn closes the opening: this takes that one
    (surfaces.door_gaps measures it). Clears the wall blocks in the opening. When no turn seals, raises ValueError, or
    with seal=True makes the half blocks, plates and logs beside and over the door full blocks of their own material and
    paint (never a window: it raises there). A refusal changes nothing. A trailer door has no frame and is narrower than its
    cell, so it keeps a slit of 5 cm in any wall, in vanilla too: take a framed door where that would show. Returns (parent cell, cells it made full)."""
    if not surfaces.is_door(b.game, name):
        raise ValueError(f"{name} is not a door the kit has measured: set it with Builder.put and look at it")
    first = fronts.SIDES.index(OPPOSITE[facing])           # a door's front is north at rotation 0: rotation r turns it
    lo, hi = surfaces.prop_box(b.game, name, 0)
    out = -int(np.floor((lo[2] + hi[2]) / 2))              # a trailer door's leaf is in the cell behind its own
    fits = []
    for rot in ((first + k) % 4 for k in (0, 2)):
        d = shapes.ROT[rot] @ np.array((0, 0, out))
        at = (x + int(d[0]), y, z + int(d[2]))
        cells = [at] + b.other_cells(*at, name, rot)
        hole = cells + [(c[0] - int(d[0]), c[1], c[2] - int(d[2])) for c in cells if out]
        if all(b.inb(*c) and (b.is_air(*c) or c not in b.reserved and c not in b.children_of and solid(b, *c)
                              and (not out or c not in cells)) for c in hole):
            was = {c: b.blocks[c[2], c[1], c[0]] for c in hole}      # measured with the opening cut
            for c in hole:
                b.blocks[c[2], c[1], c[0]] = 0
            gaps, proud = surfaces.door_gaps(b, *at, name, rot), surfaces.door_proud(b, *at, name, rot)
            for c, v in was.items():
                b.blocks[c[2], c[1], c[0]] = v
            fits.append((rot, at, hole, gaps, proud))
    if not fits:
        raise ValueError(f"{name} at {(x, y, z)}: the opening is taken by something other than wall, or leaves the prefab")
    # sealed first, then the turn whose frame is in the wall rather than sticking out of it
    rot, at, hole, gaps, _ = min((f for f in fits if not f[3]), key=lambda f: f[4], default=fits[0])
    full = []
    if surfaces.is_loose(name):                            # bars, a chain-link gate: its edges show in any wall
        gaps = {}
    if gaps and seal:
        foot = {c for c in hole if not out or c not in [at, *b.other_cells(*at, name, rot)]}      # the opening in the wall
        across = STEP[fronts.SIDES[(rot + 1) % 4]]         # one step along the wall
        for cx, cy, cz in sorted(foot):
            for c in ((cx + across[0], cy, cz + across[1]), (cx - across[0], cy, cz - across[1]), (cx, cy + 1, cz)):
                if c in foot or c in full or not b.inb(*c) or not solid(b, *c) or not surfaces.known(b.name(*c)):
                    continue
                if is_window(b.name(*c)) or ":" not in b.name(*c):
                    raise ValueError(f"{name} at {(x, y, z)} stands right beside {b.name(*c)} at {c}, whose pane its frame "
                                     "doesn't meet: leave a wall block between a door and a window")
                full.append(c)
        full = [c for c in full if min(surfaces.surface(b, *c, s).flush for s in surfaces.OPPOSITE) < 0.98]
        cubes = {c: b.name(*c).split(":", 1)[0] + ":cube" for c in full}
        if missing := sorted({n for n in cubes.values() if not b.game.exists(n)}):
            raise ValueError(f"{name} at {at}: there is no {', '.join(missing)} to seal it with")
        was = {c: b.blocks[c[2], c[1], c[0]] for c in {*full, *hole}}      # measured first, so a refusal changes nothing
        for c in was:
            b.blocks[c[2], c[1], c[0]] = b._id(cubes[c]) if c in cubes else 0
        gaps = surfaces.door_gaps(b, *at, name, rot)
        for c, v in was.items():
            b.blocks[c[2], c[1], c[0]] = v
        if gaps:
            raise ValueError(_door_open(b, name, at, gaps))
        for c in full:
            b.put(*c, cubes[c], 0, turn_paint(int(b.textures[c[2], c[1], c[0]]), b.rot(*c), 0))
    if gaps:
        raise ValueError(_door_open(b, name, at, gaps))
    for c in hole:
        if not b.is_air(*c):
            b.put(*c, "air")
    b.put(*at, name, rot)
    if locked:
        b.lock(*at)
    return at, full


# window panes of one style by where they stand in their cell: at its middle, at its face
PANES = (("window01", "windowStoreFourSidedFull"), ("windowIndustrial01Full", "windowIndustrial02Full"),
         ("windowCentered", "windowPlateRoundedSquare4SidedFull"),
         ("windowIndustrial01BulletproofFull", "windowIndustrial02BulletproofFull"))


@_whole
def window(b, lo, hi, outward, name="woodShapes:window01", tex=0):
    """Glaze the opening lo..hi (opposite corners, one cell thick) in a wall whose outside is on `outward`, with a pane that
    meets the wall round it: `name` when it does, else the same style at the cell's face (PANES), its frame to the outside
    or the inside. A centred pane suits full, round-log and centred walls; one at the face suits a half wall's or a plate's
    solid side. Clears wall blocks in the opening. Raises ValueError when no pane meets the wall (surfaces.window_gaps), and
    right beside a door.
    Returns (block, rotation)."""
    (x0, y0, z0), (x1, y1, z1) = [tuple(f(a, c) for a, c in zip(lo, hi)) for f in (min, max)]
    if (z0 != z1) if outward in ("north", "south") else (x0 != x1):
        raise ValueError(f"window: the opening {lo}..{hi} is not flat in a wall facing {outward}")
    cells = [(x, y, z) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1) for z in range(z0, z1 + 1)]
    if not all(b.inb(*c) for c in cells):
        raise ValueError(f"window: the opening {lo}..{hi} reaches outside the prefab")
    if held := next((c for c in cells if not b.is_air(*c) and (c in b.reserved or not solid(b, *c))), None):
        raise ValueError(f"window: {held} holds {b.name(*b.reserved.get(held, held))}, not wall")
    material, shape = name.split(":", 1) if ":" in name else (None, name)
    kin = next((k for k in PANES if shape in k), (shape,))
    first = fronts.SIDES.index(outward)
    axis = 2 if outward in ("north", "south") else 0
    worst = {}
    beside = {(x + i, y + j, z + k) for x, y, z in cells for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)}
    doors = {p for p in (b.reserved.get(c, c) for c in beside) if surfaces.is_door(b.game, b.name(*p))
             and not surfaces.is_loose(b.name(*p))}
    ax, az = (1, 0) if axis == 2 else (0, 1)               # one step along the wall
    for x, y, z in cells:
        for c in ((x + ax, y, z + az), (x - ax, y, z - az)):
            if (d := b.reserved.get(c, c)) in doors:
                raise ValueError(f"window: {(x, y, z)} is right beside the door at {d}, whose frame a pane doesn't meet: "
                                 "leave a wall block between them")
    sealed = {d: surfaces.door_gaps(b, *d) for d in doors}

    def opened(block, rot):
        """The doors nearby that can be looked past with this pane beside them."""
        was = {c: b.blocks[c[2], c[1], c[0]] for c in cells}
        for x, y, z in cells:
            b.blocks[z, y, x] = b._id(block) | rot << 16
        out = [d for d in doors if set(surfaces.door_gaps(b, *d)) - set(sealed[d])]
        for (x, y, z), v in was.items():
            b.blocks[z, y, x] = v
        return out
    for s in dict.fromkeys((shape, *kin)):
        full = f"{material or 'woodShapes'}:{s}"
        if not surfaces.known(full):
            raise ValueError(f"{full} is not a shape the kit has measured")
        if not b.game.exists(full):
            continue
        # the turns whose pane lies along the wall, the one nearest the outside first
        turns = [(r, p) for r in range(4) if (p := surfaces.pane(full, r)) and p[0] == axis]
        out = 1 if outward in ("north", "east") else -1
        turns.sort(key=lambda t: (-out * round(t[1][1] + t[1][2], 2), t[0] != first, t[0]))
        for rot, _ in turns:
            gaps = {}
            for c in cells:
                for side, w in surfaces.window_gaps(b, *c, full, rot, strict=True).items():
                    v = shapes.VEC[side]
                    if (c[0] + v[0], c[1] + v[1], c[2] + v[2]) not in cells:       # the next pane, not the wall
                        gaps[side] = max(w, gaps.get(side, 0))
            if not gaps and (past := opened(full, rot)):
                gaps = f"opens a slit at the door at {past[0]}: leave a wall block between them"
            if not gaps:
                for c in cells:
                    b.put(*c, full, rot, tex)
                return full, rot
            worst[full] = gaps
    raise ValueError(f"no pane in the style of {name} meets the wall round {lo}..{hi} ({worst}): make the wall blocks beside "
                     "it full, or pick a window at their depth (surfaces.pane tells where one stands)")


SINK_COUNTERS = {"sinkKitchen": "cntCounterHollowCabinetRandomLootHelper", "counterMountedSinkCommercial": "cntCabinetGraniteSinkHoleRound"}


@_whole
def sink(b, x, y, z, back, name="sinkKitchen", counter=None, tex=0):
    """Put a sink into a counter the way vanilla pairs them: the counter block with its hole at (x, y, z), its back to
    `back`, and the sink in the cell above, turned the same way. sinkKitchen fits a square hole (counter defaults to
    cntCounterHollowCabinetRandomLootHelper; ...Taupe..., ...Old..., "woodShapes:plateCounterSquareHole"), and
    counterMountedSinkCommercial a round one (cntCabinetGraniteSinkHoleRound; ":plateCounterHole",
    ":counterWallMountRound"). Replaces the plain counter in that cell. Raises ValueError for a pair that leaves black
    gaps round the basin (surfaces.sink_fit). Returns the sink's cell."""
    if name not in SINK_COUNTERS:
        raise ValueError(f"{name} is not a sink that sits in a counter ({', '.join(SINK_COUNTERS)}): stand it on the floor "
                         "with back_to")
    counter = counter or SINK_COUNTERS[name]
    rot = fronts.rot_back_to(name, back)
    hole = surfaces.counter_hole(counter, rot)
    if not hole:
        raise ValueError(f"{counter} has no hole in its top for a sink: use one like {SINK_COUNTERS[name]}")
    dx, dz = STEP[back]
    if not b.inb(x, y, z) or not b.game.exists(counter):
        raise ValueError(f"{counter} can't go at {(x, y, z)}: outside the prefab, or no such block")
    if b.is_air(x + dx, y, z + dz):
        raise ValueError(f"{counter} at {(x, y, z)} would have open air behind it ({back})")
    if not b.inb(x, y + 1, z) or not b.is_air(x, y + 1, z) and not b.name(x, y + 1, z).startswith(name):
        raise ValueError(f"the cell over the counter at {(x, y, z)} is taken by {b.name(x, y + 1, z)}")
    was = b.name(x, y, z), b.rot(x, y, z), int(b.textures[z, y, x])
    if was[0] == "child":
        raise ValueError(f"{(x, y, z)} is part of {b.name(*b.reserved[(x, y, z)])}")
    b.put(x, y, z, counter, rot, tex)
    fit = surfaces.sink_fit(b, x, y + 1, z, name, rot)
    if fit and fit[2]:
        b.put(x, y, z, *was) if was[0] != "air" else b.put(x, y, z, "air")
        raise ValueError(f"{name} leaves {fit[2]:.0%} of the top of {counter} open round it: use {SINK_COUNTERS[name]} or "
                         f"another counter with a {surfaces.SINKS[name]} hole")
    b.put(x, y + 1, z, name, rot)
    return (x, y + 1, z)


def _roomy(b, x, y, z, limit=12):
    """At least `limit` floor cells can be walked from here without passing a door: a room, not a closet."""
    seen, todo = {(x, z)}, [(x, z)]
    while todo and len(seen) < limit:
        cx, cz = todo.pop()
        for dx, dz in STEP.values():
            c = (cx + dx, cz + dz)
            if c not in seen and b.inb(c[0], y, c[1]) and b.is_air(c[0], y, c[1]) and b.is_air(c[0], y + 1, c[1]):
                seen.add(c)
                todo.append(c)
    return len(seen) >= limit


def blocked_doors(b):
    """[(door cell, [cells of furniture in its way])] for doors with furniture standing in the cell right in front
    of or behind them, on a side that opens into a room. Rubble and wreckage don't count (a choked doorway is a
    set piece), nor does a shelf in a closet behind its door."""
    out = []
    for z, y, x in (tuple(int(v) for v in c) for c in np.argwhere(b.blocks != 0)):
        n = b.name(x, y, z)
        if b.game.props(n).get("BlockTag") != "Door" or n.startswith("cnt") or (b.game.multidim(n) or (1, 1, 1))[1] != 2:
            continue                                       # two-high blocks the game tags Door; armoires are too, hence cnt
        floor = [c for c in [(x, y, z)] + b.children_of.get((x, y, z), []) if c[1] == y]
        xs, zs = [c[0] for c in floor], [c[2] for c in floor]

        def wall(cx, cz):                                  # wall or frame, not a cabinet standing in the way
            return solid(b, cx, y, cz) and not b.name(cx, y, cz).startswith("cnt")
        in_x = wall(min(xs) - 1, z) and wall(max(xs) + 1, z)
        in_z = wall(x, min(zs) - 1) and wall(x, max(zs) + 1)
        along_x = len(set(xs)) > 1 or len(set(zs)) == 1 and (in_x or not in_z and b.rot(x, y, z) % 2 == 0)
        in_way = []
        for dx, dz in ((0, 1), (0, -1)) if along_x else ((1, 0), (-1, 0)):
            for cx, cy, cz in floor:
                c = (cx + dx, cy, cz + dz)
                if not b.inb(*c):
                    continue
                c = b.reserved.get(c, c)
                m = b.name(*c)
                furniture = b.game.props(m).get("Shape") == "ModelEntity" or m.startswith("cnt")
                collide = b.game.props(m).get("Collide")   # a flat tyre or a rug is walked over
                mounted = m.startswith(HANGINGS + KEY_RACKS + SWITCHES + ("pushButton", "light", "recessedLight", "sign"))
                if (furniture and m != "air" and (collide is None or "movement" in collide) and not m.startswith(FLOOR_DECOR + ("sleeper", "infestedSleeper", "rubble"))
                        and b.game.props(m).get("Class") not in ("Sleeper", "Light") and c not in in_way
                        and ("oor" not in m or m.startswith("cnt") and b.game.props(m).get("BlockTag") == "Door")   # an armoire
                        and not mounted and c not in b.triggers and _roomy(b, *c)):
                    in_way.append(c)
        if in_way:
            out.append(((x, y, z), in_way))
    return out


RAIL_PIECES = (RAIL_ONLY, "corrugatedMetalShapes:catwalkV2RailOnlyCorner", "corrugatedMetalShapes:catwalkV2RailOnlyDouble")


def rail_opening(b, x0, x1, z0, z1, y):
    """Rail off a hole in a floor (a stairwell): within the box, at walking level y, every edge between a cell
    with no floor and a cell with floor gets a rail, standing on the floor cell's edge. The one edge left open is
    where the top step meets the floor. Rails already standing out over the hole are taken away. Walls need
    none. Returns the floor cells that got a rail."""
    def is_rail(n):
        return "RailOnly" in n
    def no_floor(x, z):                                    # nothing there, or the rail half of a railed stair below
        under = b.name(x, y - 1, z)
        return under == "air" or under == "child" and is_step(b.name(*b.reserved[(x, y - 1, z)]))
    hole = {(x, z) for x in range(x0, x1 + 1) for z in range(z0, z1 + 1)
            if no_floor(x, z) and (b.is_air(x, y, z) or is_rail(b.name(x, y, z)))}
    for x, z in hole:
        if is_rail(b.name(x, y, z)):
            b.put(x, y, z, "air")
    want = {}
    for x, z in hole:
        for side, (dx, dz) in STEP.items():
            n = (x + dx, z + dz)
            below = b.name(n[0], y - 1, n[1])
            if n in hole or not solid(b, n[0], y - 1, n[1]) or is_step(below):
                continue                                   # more hole, no floor, or the top step: the way in
            want.setdefault(n, set()).add(OPPOSITE[side])
    done = []
    for (x, z), edges in sorted(want.items()):
        cur = b.name(x, y, z)
        if is_rail(cur) and shapes.known(cur) and b.rot(x, y, z) < 4:
            edges |= shapes.edges(cur, b.rot(x, y, z))
        elif cur != "air" and not cur.startswith(FLOOR_DECOR):
            continue                                       # a wall, furniture: nothing to rail (litter gives way)
        for name in RAIL_PIECES:
            try:
                rot = shapes.rot_edges(name, edges)
            except shapes.UnknownShape:
                continue
            b.put(x, y, z, name, rot)
            done.append((x, y, z))
            break
    return done


def out_of_the_way(b, x, y, z):
    """True when something set down in this floor cell leaves the cells round it joined: of the eight cells about
    it, those a player can stand in (level, or one step up or down with the headroom to take it) form one
    unbroken run (or all eight). A corner, a spot along a wall or the middle of open floor passes; the cell in
    front of a door, an aisle one cell wide, the foot of a step in one or the way into a nook doesn't. A rule
    about the cells next to the spot, not a route search: prove the route with walk() once the rooms are dressed."""
    ring = [(0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1)]
    walk = ("free", "door", "ladder", "catwalk")
    free = [standable(b, x + dx, y, z + dz)
            or standable(b, x + dx, y + 1, z + dz) and kind(b, x, y + 2, z) in walk
            or standable(b, x + dx, y - 1, z + dz) and kind(b, x + dx, y + 1, z + dz) in walk for dx, dz in ring]
    return sum(1 for i in range(8) if free[i] and not free[i - 1]) <= 1


def standable(b, x, y, z):
    """A cell a player can stand in: room for feet and head and something under them (a drop beside a raised
    walkway is no way round)."""
    walk = ("free", "door", "ladder", "catwalk")
    here = kind(b, x, y, z)
    return (b.inb(x, y, z) and here in walk and kind(b, x, y + 1, z) in walk and not flat_on_floor(b, x, y + 1, z)
            and (here in ("ladder", "catwalk") or kind(b, x, y - 1, z) not in ("free", "door")))


def put_if_free(b, x, y, z, name, rot=0):
    if free_floor(b, x, y, z):
        try:
            b.put(x, y, z, name, rot)
            return True
        except ValueError:
            return False
    return False


def by_door(b, x, y, z):
    """Reserve the threshold and a second walking cell on either face of a door, including double doors."""
    for dx, dz in STEP.values():
        for distance in (1, 2):
            cell = x + dx * distance, y, z + dz * distance
            parent = b.reserved.get(cell, cell)
            n = b.name(*parent)
            if n == "air":
                continue
            tagged = b.game.props(n).get("BlockTag") == "Door"
            if distance == 1:
                if "oor" in n or tagged:
                    return True
                if solid(b, *cell) and kind(b, *cell) not in ("catwalk", "ladder", "door") and "RailOnly" not in n:
                    break                                  # a wall in between: a door beyond it is not this cell's
            if tagged and not n.startswith("cnt") and (b.rot(*parent) % 2 == 0) == bool(dz):
                return True
    return False


# ---- furniture -----------------------------------------------------------------------------------

MEDICINE = ("cntMedicineCabinet", "cntPillCase")
FRIDGES = ("cntFridge", "cntRetroFridge")


def fridge_blocked(b, x, y, z, front):
    """Keep a standing space in front of an upright fridge, even when the bar is only one block high."""
    dx, dz = STEP[front]
    a, c = x + dx, z + dz
    for h in (y, y + 1):
        n = b.name(a, h, c)
        if n == "child":
            n = b.name(*b.reserved[a, h, c])
        cell = kind(b, a, h, c)
        if cell not in ("floor", "block") and not (cell == "door" and n.startswith("cnt")):
            continue                                       # a cabinet door is not a passage
        if n.startswith(("calendar", "curtain", "sign", "decoSodaCan")) or "LootPile" in n:
            continue
        if shapes.known(n) and b.rot(a, h, c) < 24:
            lo, hi = shapes.box(n, b.rot(a, h, c))
            # Allow floor plates and trim at the sides or far edge, but not a plate across the fridge doors.
            across, along = (0, 2) if dz else (2, 0)
            far = lo[along] >= 0.85 if dx + dz > 0 else hi[along] <= 0.15
            if hi[1] + h - y <= 0.2 or hi[across] <= 0.15 or lo[across] >= 0.85 or far:
                continue
        return True
    return False


def _not_on_floor(b, x, y, z, name, cells=None):
    """Raise when a prop vanilla keeps off the floor would stand on it (fronts.off_floor): a modular closet's
    garment bag hangs from its rail, and set on the floor it sinks through it."""
    v = fronts.off_floor(name) if not fronts.FLOOR_EXEMPT.match(name) else None
    foot = [c for c in (cells or ((x, y, z),)) if c[1] == y]
    for cx, _, cz in foot:
        under = b.name(*b.reserved.get((cx, y - 1, cz), (cx, y - 1, cz)))
        if fronts.is_not_floor(under):
            return
    foot_set = set(foot)
    perim = {(cx + dx, y, cz + dz) for cx, _, cz in foot for dx, dz in STEP.values()} - foot_set
    # the floor, not a counter top, a mantel or a ledge along a wall: someone could stand right beside it on the
    # same level, and nowhere beside it is the floor a step lower
    if ((v or name.startswith(MEDICINE)) and solid(b, x, y - 1, z)
            and any(standable(b, px, y, pz) and solid(b, px, y - 1, pz) for px, _, pz in perim)
            and not any(standable(b, px, y - 1, pz) for px, _, pz in perim)):
        if name.startswith(MEDICINE):
            raise ValueError(f"{name} at {(x, y, z)} would stand on the floor. Mount it one cell higher over a sink or clear floor.")
        raise ValueError(f"{name} at {(x, y, z)} would stand on the floor, where vanilla has "
                         f"{'the blocks with its model' if v.get('pooled') else 'it'} in {v['floor']} of {v['n']} "
                         f"placements (usually {v['usual']}): put it higher")


def _in_a_closet(b, x, y, z, name):
    """Raise when a modular closet piece (a rail, a shelf and a hanger: the inside of a reach-in closet) would
    stand out in a room: vanilla has walls or more closet pieces on three of its four sides in 395 of 409
    placements. Two are asked for here, so a run can be laid from its wall end."""
    if name.startswith("cntModularCloset"):
        held = sum(1 for dx, dz in STEP.values() if b.inb(x + dx, y, z + dz)
                   and (solid(b, x + dx, y, z + dz) or b.name(x + dx, y, z + dz).startswith("cntModularCloset")))
        if held < 2:
            raise ValueError(f"{name} at {(x, y, z)} would stand in the open: it is the inside of a reach-in closet, "
                             "and vanilla sets it in a recess (wall behind and beside it, or the next closet piece). "
                             "Build the recess first, or use an armoire or a dresser")


# Appliance pairs can be intentional in commercial kitchens. Don't apply this to modular
# cabinets, seats, lockers, sinks or other fixtures routinely placed in rows.
APPLIANCES = FRIDGES + ("cntDishwasher", "cntMicrowave", "cntStove", "cntwallOven", "cntCoffeeMaker", "cntToaster")


def matching_appliance(b, x, y, z, name, rot):
    if name.startswith(APPLIANCES):
        for dx, dz in STEP.values():
            pos = (x + dx, y, z + dz)
            if b.name(*pos) == name and b.rot(*pos) == rot:
                return pos
    return None


def _not_floating(b, x, y, z, name, cells):
    """Raise when a resting prop (standing lantern, countertop appliance, control panel top, shelf prop) would
    float over empty air, or a table umbrella would sit without a table underneath."""
    if name.startswith("umbrellaTable"):
        under = "air" if y == 0 else b.name(*b.reserved.get((x, y - 1, z), (x, y - 1, z)))
        if under == "air" or under.startswith("terr") or under.endswith(":cube"):
            raise ValueError(f"{name} at {(x, y, z)} needs a table underneath (such as decoTableRound or decoPicnicTable), "
                             f"found {under}")
    if name.startswith("controlPanelTop") and y > 0:
        if b.is_air(x, y - 1, z) and not any(
                solid(b, x + dx, y, z + dz) and kind(b, x + dx, y, z + dz) in ("floor", "block")
                for dx, dz in STEP.values()):
            raise ValueError(f"{name} at {(x, y, z)} would float over empty air: rest it on a controlPanelBase / "
                             "counter or mount it against a wall")
    if fronts.needs_support(name) and y > 0:
        bottom = [c for c in cells if c[1] == y]
        if all(b.is_air(cx, y - 1, cz) for cx, _, cz in bottom):
            raise ValueError(f"{name} at {(x, y, z)} would float over empty air: vanilla rests it on a floor, counter, "
                             "table or shelf (for hanging lanterns use lanternOld_04, for wall lanterns lanternOld_02/03)")


def meet_wall(b, x, y, z, name, rot):
    """The block to put at a cell so its back meets the wall there: `name`, or its Offset / Centered / HalfBlock variant
    when the wall's surface is back in its own cell and that one reaches it. Raises ValueError when none does, and for a
    prop that would hover over what is under it."""
    g = surfaces.off_wall(b, x, y, z, name, rot)
    if g:
        side = fronts.back_at(name, rot)
        dx, dz = STEP[side]
        w = (x + dx, y, z + dz)
        if other := surfaces.reaching(b, x, y, z, name, rot, side):
            return other
        wall = b.name(*b.reserved.get(w, w))
        raise ValueError(f"{name} at {(x, y, z)} would hang {g.recess:.2f} blocks off the wall ({side}): {wall} at {w} doesn't "
                         f"reach this cell. Put it on the wall's flush side, turn {wall} so its solid side faces "
                         f"{OPPOSITE[side]}, or make the wall full there (surfaces.surface shows where a face is)")
    g = surfaces.hovers(b, x, y, z, name, rot)
    if g:
        under = b.name(*b.reserved.get((x, y - 1, z), (x, y - 1, z)))
        raise ValueError(f"{name} at {(x, y, z)} would hover {g.recess:.2f} blocks over {under}, which doesn't reach the top of "
                         "its cell. Stand it on a full block, or turn the half block or plate to the top of its cell "
                         "(shapes.rot_toward(shape, \"top\"))")
    return name


def _place_prop(b, x, y, z, name, rot, tex, allow_pair):
    cells = covered_cells(b, x, y, z, name, rot)
    if name.startswith(BEDS) and not bed_backed(b, cells, fronts.facing_at(name, rot)):
        raise ValueError(f"{name} at {(x, y, z)} needs a wall across the whole headboard")
    if name == "piano" and not bed_backed(b, [c for c in cells if c[1] == y], fronts.facing_at(name, rot)):
        raise ValueError(f"{name} at {(x, y, z)} needs a wall behind both halves")
    _not_floating(b, x, y, z, name, cells)
    _not_on_floor(b, x, y, z, name, cells)
    _in_a_closet(b, x, y, z, name)
    name = meet_wall(b, x, y, z, name, rot)
    under = b.name(*b.reserved.get((x, y - 1, z), (x, y - 1, z)))
    on_desk = (under.startswith("cnt") or b.game.props(under).get("Shape") == "ModelEntity") and not name.startswith("tv")
    if not name.startswith(VIEW_OK) and not on_desk and (w := at_window(b, cells)):
        raise ValueError(f"{name} at {(x, y, z)} would stand in front of the window at {w}: put it on a plain stretch of "
                         "wall (a TV, a cabinet or boxes block the view in and out)")
    if name.startswith(MOUNTED) and (d := at_door(b, cells)):
        raise ValueError(f"{name} at {(x, y, z)} would hang in front of or over the door at {d}: the wall over a door "
                         "is the exit sign's (exit_sign)")
    if not name.startswith(FLOOR_DECOR + ("signExit", "rubble", "sleeper")) and (d := door_way(b, cells)):
        raise ValueError(f"{name} at {(x, y, z)} would stand or hang in the way through the door at {d}: keep the cell "
                         "either side of a door clear to head height")
    if not allow_pair and matching_appliance(b, x, y, z, name, rot):
        raise ValueError(f"{name} at {(x, y, z)} duplicates its neighbour. Use allow_pair=True for a deliberate pair")
    if name.startswith(FRIDGES) and (front := fronts.facing_at(name, rot)) and fridge_blocked(b, x, y, z, front):
        raise ValueError(f"{name} at {(x, y, z)} needs a clear aisle one cell wide in front")
    b.put(x, y, z, name, rot, tex)


def face(b, x, y, z, name, toward, tex=0, *, allow_pair=False):
    """Put a prop so it faces `toward` (a seat toward its table, a TV or vending machine toward the room). Looks up
    the prop's own front (fronts.json); raises UnknownFront for props vanilla can't vouch for, and ValueError for
    a bed off the wall, a blocked fridge, a wall prop set on the floor or a modular closet piece out in the open.
    Use allow_pair=True to put matching kitchen appliances together."""
    _place_prop(b, x, y, z, name, fronts.rot_facing(name, toward), tex, allow_pair)


def back_to(b, x, y, z, name, side, tex=0, *, allow_pair=False):
    """Put a prop with its back to `side` (toilets, sinks, cabinets, shelves, TVs, hangings), refusing open air
    there, a wall that stops short of its cell (a half-thick wall's hollow side: it takes the prop's Offset variant when
    that reaches), a half block or a plate under it that it would hover over, a blocked fridge, the floor under a prop
    vanilla keeps off it and a modular closet piece outside a recess. Use allow_pair=True for matching appliances. `side` may be a pair of adjacent sides for corner pieces (couchModernCorner)."""
    for s in (side if isinstance(side, (tuple, list)) else (side,)):
        dx, dz = STEP[s]
        if b.is_air(x + dx, y, z + dz):
            raise ValueError(f"{name} at {(x, y, z)} would have open air behind it ({s})")
    _place_prop(b, x, y, z, name, fronts.rot_back_to(name, side), tex, allow_pair)


@_whole
def stall_row(b, x, y, z, back, count):
    """Build complete bathroom stalls against an existing wall. Start at the first toilet, facing
    the back wall, then work right. Allow 2*count+1 wide, 3 deep and 3 high, plus an aisle in front."""
    if count < 1:
        raise ValueError("A stall row needs at least one toilet")
    dx, dz = STEP[back]
    rot = fronts.SIDES.index(back)
    plan = []
    for i in range(-1, 2 * count):
        cx, cz = x + i * dz, z - i * dx
        if not all(plain_wall(b, cx + dx, h, cz + dz, OPPOSITE[back]) for h in (y, y + 1)):
            raise ValueError(f"Stall row needs a back wall at {(cx + dx, y, cz + dz)}")
        for depth in range(3):
            a, c = cx - depth * dx, cz - depth * dz
            if not free_floor(b, a, y, c) or not b.inb(a, y + 2, c) or not b.is_air(a, y + 2, c):
                raise ValueError(f"Stall row needs three clear cells over a floor at {(a, y, c)}")
            if i % 2:
                if depth == 2:
                    end = "Left" if i == -1 else "Right" if i == 2 * count - 1 else ""
                    plan.append((a, y, c, "bathroomStallSupport" + end, rot))
                else:
                    plan.append((a, y, c, "bathroomStallWall", (rot + 2) % 4))
                    plan.append((a, y + 2, c, "bathroomStallCTRBeam", (rot + 1) % 4))
            elif depth == 0:
                plan.append((a, y, c, "cntToilet03", fronts.rot_back_to("cntToilet03", back)))
            elif depth == 2:
                if not standable(b, a - dx, y, c - dz):
                    raise ValueError(f"Stall door at {(a, y, c)} needs a clear aisle in front")
                plan.append((a, y, c, "bathroomStallDoor", rot))
                plan.append((a, y + 2, c, "bathroomStallSCTRBeam", rot))
    for placement in plan:
        b.put(*placement)


@_whole
def table(b, x0, z0, x1, z1, y, mat="woodShapes:", tex=0, top=None):
    """A table over the cells (x0, z0)-(x1, z1) on the floor at y - 1: legs at its corners and a thin top between them, the
    way vanilla builds one (prepTableCorner, tableDynamic and plates). A bare half block at the top of its cell is not a
    table: with nothing under it, it hangs in the air. Its cell is taken, so legs can't be added below it either. tex, top:
    the paint word of the whole table and the paint id of its top. What stands on it goes at y + 1."""
    x0, x1, z0, z1 = min(x0, x1), max(x0, x1), min(z0, z1), max(z0, z1)
    long_x, long_z = x1 > x0, z1 > z0
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            if not b.is_air(x, y, z):
                raise ValueError(f"({x}, {y}, {z}) is taken by {b.name(x, y, z)}")
            if surfaces.surface(b, x, y - 1, z, "top").far > surfaces.SHORT:
                raise ValueError(f"The floor under a table has to be level and full: ({x}, {y - 1}, {z}) is {b.name(x, y - 1, z)}")
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            ends = [s for s, here in (("west", long_x and x == x0), ("east", long_x and x == x1),
                                      ("south", long_z and z == z0), ("north", long_z and z == z1)) if here]
            if not long_x and not long_z:
                name, rot = "table", 0
            elif len(ends) == 2:
                name, rot = "prepTableCorner", _leg_rot("prepTableCorner", ends)
            elif ends and not (long_x and long_z):       # the end of a table one block wide: both legs
                name, rot = "tableDynamic", _leg_rot("tableDynamic", ends)
            else:
                name, rot = "plate", shapes.rot_toward("plate", "top")
            b.put(x, y, z, mat + name, rot, tex if top is None else _top_paint(tex, top, rot))


def _top_paint(word, top, rot):
    """A paint word with paint id `top` on whichever of the block's own faces looks up at this rotation."""
    up = next(s for s, v in shapes.VEC.items() if tuple(int(q) for q in shapes.ROT[rot] @ np.array(v)) == shapes.VEC["top"])
    at = 8 * shapes.COVER.index(up)
    return word & ~(0xFF << at) | (top & 0xFF) << at


def _leg_rot(name, sides):
    """The upright rotation that puts a table piece's legs at these sides of its cell."""
    def at(rot):
        feet = np.argwhere(surfaces.depth("woodShapes:" + name, rot, "bottom") <= surfaces.FLUSH).mean(0) / surfaces.N - 0.5
        return sum(feet[0] * shapes.VEC[s][0] + feet[1] * shapes.VEC[s][2] for s in sides)
    return max(range(4), key=at)


@_whole
def desk(b, rng, x, y, z, open_side, chair="officeChair01Black", monitor=False, name="cntDeskMetalGreyRandomLootHelper"):
    """A 2-wide desk (parent at x, z; the other half is x - 1 at rotation 0, turned with it). The chair goes on the
    open side facing the desk, as vanilla seats ~80% of desk chairs; one in five is pushed back a step and some are
    turned, so a row doesn't look laid out with a ruler. Never parks a chair in front of a door."""
    r = DESK_ROT[open_side]
    b.put(x, y, z, name, r)
    if monitor:
        b.put(x, y + 1, z, "decoComputerMonitorKeyboardMouse", r)       # vanilla: same rotation as the desk
    if not chair:
        return
    ux, uz = STEP[open_side]
    face = fronts.rot_facing(chair, OPPOSITE[open_side])
    roll = rng.random()
    dist = 2 if roll < 0.2 else 1
    turned = (face + rng.choice((1, 3))) % 4 if 0.2 <= roll < 0.4 else face
    for cx, cz, fr in ((x + ux * dist, z + uz * dist, turned), (x + ux, z + uz, face)):
        if not by_door(b, cx, y, cz) and put_if_free(b, cx, y, cz, chair, fr):
            return


def against_wall(b, x, y, z, name, back):
    """File cabinets, single shelves, fridges, lockers: back to a wall (vanilla: ~95% of them). Refuses open air."""
    back_to(b, x, y, z, name, back)



# ---- gated doors (key racks, power switches) -----------------------------------------------------

KEY_RACKS = ("keyRackWood01", "keyRackBoxMetal01")       # vanilla's usual door key: houses wood, commercial metal box
SWITCHES = ("powerSwitch01", "powerSwitch02")            # industrial, military, labs; also opens rolling gates
GATE_REACH = 2                                           # key rack ActivationDistance; switches are about the same


@_whole
def gated_door(b, door, source, back, index, source_name="keyRackWood01"):
    """A locked door that a key rack or power switch elsewhere unlocks and swings open, the way vanilla gates ~46%
    of tier 3 POIs (median 10 blocks between the two). `door` is the parent cell of a door already placed;
    `source` is the cell for the key rack / switch, at eye height (the cell above the floor-level cell), back to
    `back` (rotation table as for cabinets). `index` is a trigger channel 1-255 not used by anything else.
    Put the source where the player gets to before the door they need to open (a side office, the far end of a
    detour), never behind the door it opens: check with walk(..., gates={door: source})."""
    n = b.name(*door)
    cls = b.game.props(n).get("Class", "")
    if cls not in ("CompositeTileEntity", "PoweredDoor"):
        raise ValueError(f"{n} at {door} is not a door that reacts to triggers (class {cls})")
    if source_name not in KEY_RACKS + SWITCHES and not source_name.startswith("pushButtonSwitch"):
        raise ValueError(f"{source_name} is not a key rack, power switch or push button")
    dx, dz = STEP[back]
    if b.is_air(source[0] + dx, source[1], source[2] + dz):
        raise ValueError(f"{source_name} at {source} would have open air behind it ({back})")
    rot = fronts.rot_back_to(source_name, back)
    source_name = meet_wall(b, *source, source_name, rot)  # raises off a wall that stops short of it
    b.lock(*door)
    b.put(*source, source_name, rot)
    b.trigger(*source, fires=(index,), unlock=True)
    b.trigger(*door, fired_by=(index,))

# ---- stairs and fire escapes ---------------------------------------------------------------------

def blocked_approach(b, x, y, z, climb):
    """A player needs one clear cell with headroom before stepping onto the first tread."""
    for h in (y, y + 1):
        cell = kind(b, x, h, z)
        n = b.name(x, h, z)
        if n == "child":
            n = b.name(*b.reserved[x, h, z])
        if cell == "door" and n.startswith("cnt"):          # an armoire, not a passage
            return True
        if cell == "catwalk" and h > y:
            return True
        if ("RailOnly" in n or cell == "catwalk") and shapes.known(n) and b.rot(x, h, z) < 4:
            if climb in shapes.edges(n, b.rot(x, h, z)):
                return True                               # rail between the approach and the first tread
        if cell in ("block", "floor", "trap"):
            if h == y and shapes.known(n) and b.rot(x, h, z) < 24 and shapes.box(n, b.rot(x, h, z))[1][1] <= 0.2:
                continue                                   # a thin plate underfoot
            return True
    return False


@_whole
def stair_flight(b, x, y, z, climb, steps, width=1, rail=None, name=STAIR, fill="concreteShapes:cube", tex=0, headroom=3,
                 guard=True):
    """Solid stairs: the first step at (x, y, z), `width` columns to the right of the climbing direction, filled under
    with `fill`. A long side can touch a wall. Leave a clear cell at each end across the full width.
    Clears headroom through the slab it ends in. rail: "left"/"right" railed stairs (1x2x1) on that
    outer column; the top step stays plain so its rail doesn't poke through the floor. guard: rail off the hole it
    cut in the floor above on every side but the top step's (rail_opening); build the upper floor first. Returns
    the landing cell: the floor block there must be at the top step's height (a stair at y leads onto a block at y)."""
    dx, dz = STEP[climb]
    rx, rz = dz, -dx                                  # to the right when climbing
    rot = CLIMB_ROT[climb]
    for w in range(width):                             # check every lane before cutting the upper floor
        foot = (x - dx + rx * w, y, z - dz + rz * w)
        if blocked_approach(b, *foot, climb):
            raise ValueError(f"Leave a clear space at {foot} before the bottom stair, including headroom")
    cut = []
    for i in range(steps):
        for w in range(width):
            cx, cy, cz = x + dx * i + rx * w, y + i, z + dz * i + rz * w
            for h in range(1, headroom + 1):
                if cy + h <= y + steps - 1 and b.name(cx, cy + h, cz) != "air":
                    b.put(cx, cy + h, cz, "air")
                    cut.append((cx, cy + h, cz))
            side = "left" if w == 0 else "right" if w == width - 1 else None
            if width == 1:
                side = rail
            railed = rail and side == rail and i < steps - 1
            b.put(cx, cy, cz, STAIR_RAIL[rail] if railed else name, rot, tex)
            for fy in range(y, cy):
                if b.is_air(cx, fy, cz):
                    b.put(cx, fy, cz, fill, 0, tex)
    top = [c for c in cut if c[1] == y + steps - 1]       # the slab cells it opened: the hole in the floor above
    if guard and top and y + steps < b.sy:                 # a flight up to the prefab's top layer has no room for rails
        rail_opening(b, min(c[0] for c in top) - 1, max(c[0] for c in top) + 1, min(c[2] for c in top) - 1,
                     max(c[2] for c in top) + 1, y + steps)
    return (x + dx * steps, y + steps - 1, z + dz * steps)


@_whole
def thin_flight(b, x, y, z, climb, steps, broken=()):
    """Fire-escape stairs (a rail on both sides). Indices in `broken` are left out: a snapped-off foot makes a
    flight you can drop down but not climb. Returns the landing cell: a catwalk one above the top step's
    height."""
    dx, dz = STEP[climb]
    for i in range(steps):
        if i not in broken:
            b.put(x + dx * i, y + i, z + dz * i, THIN_STAIR, CLIMB_ROT[climb])
    return (x + dx * steps, y + steps, z + dz * steps)


def walk_piece(edges):
    """(block, rotation) of the catwalk plate whose rails stand on exactly these edges of its cell, or None when
    no single piece does (three or four edges)."""
    for name in (WALK, WALK_SINGLE, WALK_RAIL, WALK_CORNER):
        try:
            return name, shapes.rot_edges(name, edges)
        except shapes.UnknownShape:
            continue
    return None


@_whole
def platform(b, x0, x1, z0, z1, y, open_edges=()):
    """Catwalk (plate at the bottom of its cell: you walk in the cell itself), railed on every outer edge except
    those listed in open_edges as (x, z, side) - where stairs arrive or leave, or the wall is. Each cell gets the
    plate whose rails stand on exactly its outer edges (shapes.edges), so no rail lands between two cells of the
    walkway. A cell with three or more outer edges (the end of a one-wide platform) takes the corner piece and a
    rail-only block in the empty cell beyond its third edge. Returns the edges it could not rail."""
    skip = set(open_edges)
    missing = []
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            edges = [s for s, on in (("south", z == z0), ("west", x == x0), ("north", z == z1), ("east", x == x1))
                     if on and (x, z, s) not in skip]
            extra = []
            piece = walk_piece(edges)
            if piece is None:                              # three or four outer edges: a corner, rail-only for the rest
                keep = next([s, t] for s in edges for t in edges if t not in (s, OPPOSITE[s]))
                extra = [s for s in edges if s not in keep]
                piece = walk_piece(keep)
            b.put(x, y, z, *piece)
            for side in extra:
                dx, dz = STEP[side]
                if b.inb(x + dx, y, z + dz) and b.is_air(x + dx, y, z + dz):
                    b.put(x + dx, y, z + dz, RAIL_ONLY, shapes.rot_edges(RAIL_ONLY, {OPPOSITE[side]}))
                else:
                    missing.append((x, z, side))
    return missing


# ---- damage set pieces ---------------------------------------------------------------------------

def shows(b, x, y, z, side):
    """(squares, weight) for shapes.fit: what the block in a cell shows on its `side` face, and how much a
    mismatch with it costs. Air and props show nothing; a block the shapes table doesn't know counts as a cube."""
    if not b.inb(x, y, z) or not solid(b, x, y, z):
        return frozenset(), 1
    name, rot = b.name(x, y, z), b.rot(x, y, z)
    if not shapes.known(name) or rot >= 24:
        return shapes.FULL_FACE, 2
    return shapes.faces(name, rot)[side], 2


def put_wreck(b, x, y, z, name, tex=0, toward=None):
    """Put a destroyed shape (brickDestroyed03, concreteHalfDestroyed06...) turned so each of its faces agrees with
    what it touches: its tall end against the wall that still stands, its broken end toward the gap or toward a
    lower piece, its base on what carries it (shapes.fit). A random turn leaves chunks facing into the hole they
    were broken out of, or two pieces in a row repeating the same outline like saw teeth. A Left / Right piece is
    swapped for its mirror twin when that one fits better. toward: a side to keep a thin piece flat against (the
    outer face of a thin wall or parapet). Returns the rotation.

    Choose the pieces so the break steps down away from the standing wall: in vanilla the second piece of a run is
    bigger than the first in only 8% of pairs, and never the same piece at the same turn."""
    rot = 0
    if shapes.known(name):
        around = {side: shows(b, x + v[0], y + v[1], z + v[2], _OPPOSITE6[side]) for side, v in shapes.VEC.items()}
        cost, rot = shapes.fit_cost(name, around, toward)
        twin = name.replace("Left", "Right") if "Left" in name else name.replace("Right", "Left")
        if twin != name and b.game.exists(twin) and shapes.known(twin):
            # the pieces come in mirrored pairs (concreteHalfDestroyed05Left / Right): at the other end of a gap
            # the mirror image is the one that fits upright
            other, turn = shapes.fit_cost(twin, around, toward)
            if other < cost:
                name, rot = twin, turn
    b.put(x, y, z, name, rot, tex)
    return rot


_OPPOSITE6 = {"top": "bottom", "bottom": "top", **OPPOSITE}
_PAINT_FACES = ("top", "bottom", "north", "west", "south", "east")      # paint byte order (prefab_builder.FACES)


def _slot_facing(rot):
    """world side -> the paint slot of a block's own face that a turn puts there."""
    m = shapes.ROT[rot]
    out = {}
    for i, own in enumerate(_PAINT_FACES):
        v = tuple(int(round(c)) for c in m @ np.array(shapes.VEC[own]))
        out[next(w for w, wv in shapes.VEC.items() if wv == v)] = i
    return out


def turn_paint(word, old_rot, new_rot):
    """A texture word for a block turned from old_rot to new_rot that keeps the paint each world side showed: a
    wall piece put back at another turn still shows the siding outside and the drywall inside."""
    if old_rot >= 24 or new_rot >= 24 or old_rot == new_rot:
        return word
    a, b = _slot_facing(old_rot), _slot_facing(new_rot)
    out = 0
    for side in _PAINT_FACES:
        out |= ((int(word) >> (8 * a[side])) & 0xFF) << (8 * b[side])
    return out
WRECKAGE = ("Destroyed",)                 # brickDestroyed01, concreteDestroyed05, concreteHalfDestroyed06, plateDestroyed...


def settle_wreckage(b, toward=None):
    """Turn every destroyed piece already in the prefab so its faces agree with what stands round it (put_wreck),
    keeping its paint. Pieces next to standing wall are settled first and the rest outward from them, twice over,
    so a run of pieces lines up end to end. Run it once the damage is in. Full cubes with a damaged face
    (cubeTrimDestroyed), windows, multi-block pieces and props that aren't shapes (a broken street light) are left
    alone. toward:
    {cell: side} for pieces that must keep their bulk on one side. Returns how many pieces it turned."""
    toward = toward or {}
    cells = {}
    for z, y, x in (tuple(int(v) for v in c) for c in np.argwhere(b.blocks != 0)):
        n = b.name(x, y, z)
        if (any(w in n for w in WRECKAGE) and "window" not in n.lower() and "cubeTrim" not in n and shapes.known(n)
                and not b.game.multidim(n)):               # a wide piece turned on the spot would land in its neighbours
            cells[(x, y, z)] = n

    def standing(c):                                       # intact blocks beside or under it
        return sum(1 for v in shapes.VEC.values() if v[1] <= 0 and (c[0] + v[0], c[1] + v[1], c[2] + v[2]) not in cells
                   and solid(b, c[0] + v[0], c[1] + v[1], c[2] + v[2]) and v != (0, -1, 0))
    order, seen = [], set()
    ring = sorted((c for c in cells if standing(c)), key=lambda c: (-standing(c), c))
    while ring:
        order += ring
        seen.update(ring)
        ring = sorted({(c[0] + dx, c[1], c[2] + dz) for c in ring for dx, dz in STEP.values()} & set(cells) - seen)
    order += sorted(set(cells) - seen)
    start = {c: (b.name(*c), b.rot(*c)) for c in cells}
    for _ in range(2):
        for c in order:
            x, y, z = c
            tex, damage, was = int(b.textures[z, y, x]), int(b.damage[z, y, x]), b.rot(x, y, z)
            rot = put_wreck(b, x, y, z, b.name(x, y, z), tex, toward.get(c))
            tex = turn_paint(tex, was, rot)                # each side keeps the paint it showed
            b.textures[z, y, x] = tex
            b.damage[z, y, x] = damage
    return sum(1 for c in cells if (b.name(*c), b.rot(*c)) != start[c])


FLOOR_DECOR = ("garbage_decor", "newspaperDecor", "rubbishDecor", "bloodDecor", "glassBroken", "rubblePile", "paperDecor")
# what tidy takes off doors and windows; not exit signs, which belong on a door frame
HANGINGS = ("picture", "painting", "poster", "signPoster", "signBulletin", "wallClock", "wallMirror")


def _recentre(b, x, y, z):
    """Move a hanging that sits where hang() would refuse it (against a window or door frame, under a cupboard,
    beside furniture, too near a door) to the middle of its stretch of plain wall, or as near it as it fits.
    Returns the new cell, or None when it stays."""
    n, rot, tex, damage = b.name(x, y, z), b.rot(x, y, z), int(b.textures[z, y, x]), int(b.damage[z, y, x])
    meta = np.uint32(int(b.blocks[z, y, x]) & 0xBFE00000)   # a lit sign's bit and the like stay with it
    back = fronts.back_at(n, rot)
    dx, dz = STEP[back]
    ax, az = abs(dz), abs(dx)

    def kept(cx, cz):
        b.damage[cz, y, cx] = damage
        b.blocks[cz, y, cx] |= meta
    b.put(x, y, z, "air")
    if hang(b, x, y, z, n, back, tex):                     # already clear of every opening
        kept(x, z)
        return None
    run = [(x, z)]
    for sgn in (1, -1):
        k = 1
        while b.is_air(x + sgn * k * ax, y, z + sgn * k * az) and plain_wall(b, x + sgn * k * ax + dx, y, z + sgn * k * az + dz, OPPOSITE[back]):
            run.append((x + sgn * k * ax, z + sgn * k * az))
            k += 1
    mid = (sum(c[0] for c in run) / len(run), sum(c[1] for c in run) / len(run))
    def hung(cx, cz):                                      # another hanging, or the second half of one
        c = b.reserved.get((cx, y, cz), (cx, y, cz))
        return b.inb(*c) and b.name(*c).startswith(HANGINGS)
    for cx, cz in sorted(run, key=lambda c: (abs(c[0] - mid[0]) + abs(c[1] - mid[1]), c)):
        near = any(hung(cx + i * ax, cz + i * az) for i in (-2, -1, 1, 2))
        if not near and hang(b, cx, y, cz, n, back, tex):
            kept(cx, cz)
            return (cx, y, cz)
    b.put(x, y, z, n, rot, tex)                            # nowhere better: leave it where it was
    kept(x, z)
    return None


def tidy(b, toward=None, barricaded=()):
    """A last pass over a finished build, for the mistakes players noticed walking scripted POIs: takes floor
    junk off stairs, ramps and catwalks and the cells at their head and foot; takes down hangings that have a
    door, a window, shelves, stair fill, the hollow side of a half-thick wall or nothing behind any of their cells, and moves
    those jammed against a window or door frame to
    the middle of their stretch of wall; removes furniture standing right in front of or behind a door (list the
    door cells you barricaded on purpose in `barricaded`); turns every destroyed piece so its faces agree with what
    it touches (settle_wreckage; toward: {cell: side} is passed on). It removes, turns and slides along a wall,
    nothing else, so the rest of a seeded build stays as it was. Returns what it did; `7dtd-kit poi design` reports the same things on a prefab."""
    junk, hangings, keep = [], [], []
    for z, y, x in sorted(tuple(int(v) for v in c) for c in np.argwhere(b.blocks != 0)):
        n = b.name(x, y, z)
        if n in ("air", "child"):
            continue
        if n.startswith(FLOOR_DECOR) and not clear_of_steps(b, x, y, z):
            junk.append((x, y, z))
        elif n.startswith(HANGINGS) and not n.startswith("pictureDesk") and b.rot(x, y, z) < 4:    # not a desk photo
            back = fronts.back_at(n, b.rot(x, y, z))
            if not back:
                continue
            dx, dz = STEP[back]
            if all(not over_stairs(b, cx, cy, cz) and plain_wall(b, cx + dx, cy, cz + dz, OPPOSITE[back])
                   for cx, cy, cz in covered_cells(b, x, y, z, n, b.rot(x, y, z))):
                keep.append((x, y, z))
            else:
                hangings.append((x, y, z))
    for c in junk + hangings:
        b.put(*c, "air")
    cleared = []
    for door, in_way in blocked_doors(b):
        for c in () if door in barricaded else in_way:
            if b.name(*c) not in ("air", "child"):
                cleared.append((c, b.name(*c)))
                b.put(*c, "air")
    moved = [(c, to) for c in keep for to in [_recentre(b, *c)] if to]
    return {"junk_off_steps": junk, "hangings_removed": hangings, "hangings_moved": moved, "doors_cleared": cleared,
            "wreckage_turned": settle_wreckage(b, toward)}


def scatter(b, rng, cells, y, n, names=FLOOR_RUBBLE):
    cells = [c for c in cells if free_floor(b, c[0], y, c[1]) and clear_of_steps(b, c[0], y, c[1])]
    rng.shuffle(cells)
    for x, z in cells[:n]:
        b.put(x, y, z, rng.choice(names), rng.randrange(4))


def broken_wall(b, rng, along, fixed, a0, a1, y0, h=2, wreck=None, wall_suffix=":cube"):
    """Smash a ragged hole through a wall instead of a door: cells a0..a1 along it, y0..y0+h-1 open; cells round
    the hole become broken shapes, rubble lands on both sides. along "x": a wall running along x at z = fixed.
    Each broken piece keeps the paint each side of the wall block it replaces showed, and a wood wall breaks into wood pieces
    (WOOD_HALF_WRECK), anything else into HALF_WRECK; pass wreck= to choose. Vanilla paints nine in ten of these
    pieces: unpainted, a hole in a sided or brick wall shows a ring of grey concrete."""
    def cell(a, y):
        return (a, y, fixed) if along == "x" else (fixed, y, a)
    for a in range(a0, a1 + 1):
        for y in range(y0, y0 + h):
            b.put(*cell(a, y), "air")
    ragged = []
    for a in range(a0 - 1, a1 + 2):
        for y in range(y0, y0 + h + 1):
            if a0 <= a <= a1 and y < y0 + h:
                continue
            c = cell(a, y)
            wall = b.name(*c)
            if wall.endswith(wall_suffix) and rng.random() < 0.8:
                pieces = wreck or (WOOD_HALF_WRECK if wall.startswith("woodShapes:") else HALF_WRECK)
                ragged.append((c, rng.choice(pieces), int(b.textures[c[2], c[1], c[0]]), b.rot(*c)))
                b.put(*c, "air")
    for c, name, tex, was in ragged:                       # once the whole edge is cut, so each piece leans on wall
        rot = put_wreck(b, *c, name, tex)
        b.textures[c[2], c[1], c[0]] = turn_paint(tex, was, rot)     # each side keeps the paint it showed
    side = [(a, d) for a in range(a0 - 1, a1 + 2) for d in (-2, -1, 1, 2)]
    scatter(b, rng, [(a, fixed + d) if along == "x" else (fixed + d, a) for a, d in side], y0, 5)


def open_window(b, rng, x, y, z, outward, wall="brickShapes:cube", wall_tex=0, height=3):
    """Knock a window out down to the floor (y = the floor-level cell) so it can be climbed through; brick round it
    turns ragged, broken glass lands inside. outward: the side the outside is on."""
    for yy in range(y, y + 2):
        b.put(x, yy, z, "air")
    lateral = ((1, 0), (-1, 0)) if outward in ("north", "south") else ((0, 1), (0, -1))
    for yy in range(y, y + height):
        for dx, dz in lateral:
            if b.name(x + dx, yy, z + dz) == wall and rng.random() < 0.7:
                put_wreck(b, x + dx, yy, z + dz, rng.choice(BRICK_WRECK), wall_tex)
    ox, oz = STEP[outward]
    if free_floor(b, x - ox, y, z - oz):
        b.put(x - ox, y, z - oz, rng.choice(("glassBroken_01", "glassBroken_02")), rng.randrange(4))


def board_window(b, x, z, ys, rot, window_name):
    """Board up a window (keeps a detour honest: nobody steps out of it onto the fire escape)."""
    for y in ys:
        if b.name(x, y, z) == window_name:
            b.put(x, y, z, "woodShapes:windowBoarded", rot)


# ---- dressing ------------------------------------------------------------------------------------

def dress_room(b, rng, x0, x1, z0, z1, y, floor_rate=0.05, wall_every=7, clock_share=0.12, loot_rate=0.03, loot=LOOSE_LOOT, *, keep_clear=()):
    """Junk on the floor (garbage, papers, rubbish decals, blood, small rubble), a few things to search lying
    about (`loot`: trash piles, bags, clothes, coolers; HOUSE_LOOT adds laundry baskets, shoes and luggage) and
    hangings at eye height. Try one hanging per wall_every candidate spots, with no minimum. Limit
    pictures to one per 80 floor cells, rounded up. Pass (x, z) pairs in keep_clear to reserve aisles and
    open thresholds for this floor. Aim for vanilla's 1.6-2.9 loose containers per 100
    floor cells (at least one a room; loot_rate=0 for none); check with `7dtd-kit poi design`."""
    cells = [(x, z) for x in range(x0, x1 + 1) for z in range(z0, z1 + 1)
             if (x, z) not in keep_clear and free_floor(b, x, y, z) and not by_door(b, x, y, z) and clear_of_steps(b, x, y, z)]
    rng.shuffle(cells)
    junk = max(2, round(len(cells) * floor_rate))
    for x, z in cells[:junk]:
        b.put(x, y, z, rng.choice(FLOOR_JUNK), rng.randrange(4))
    spots, used = [], set()
    hy = y + 1
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            if (x, z) in keep_clear or not (b.is_air(x, hy, z) and b.is_air(x, hy + 1, z)) or by_door(b, x, y, z):
                continue
            for side, (dx, dz) in STEP.items():
                if (solid(b, x + dx, hy, z + dz) and solid(b, x + dx, hy + 1, z + dz)
                        and not is_window(b.name(x + dx, hy, z + dz)) and not is_window(b.name(x + dx, hy + 1, z + dz))):
                    spots.append((x, z, side))
    rng.shuffle(spots)
    pictures = (len(cells) + 79) // 80
    for x, z, side in spots[:len(spots) // wall_every if wall_every else 0]:
        if any(abs(x - ux) + abs(z - uz) < 3 for ux, uz in used):
            continue
        n = rng.choice(CLOCKS) if rng.random() < clock_share else rng.choice(WALL_HANG)
        if n in PICTURES and not pictures:
            continue
        at = y + CLOCK_HEIGHT if n in CLOCKS else hy       # a clock over head height, the rest at eye level
        if any((cx, cz) in keep_clear or by_door(b, cx, y, cz) for cx, _, cz in covered_cells(b, x, at, z, n, fronts.rot_back_to(n, side))):
            continue
        if hang(b, x, at, z, n, side):                    # False: a two-wide one that would cross a door or window
            used.add((x, z))
            if n in PICTURES:
                pictures -= 1
    left = max(1, round(len(cells) * loot_rate)) if loot_rate else 0     # last: the junk and hangings come out as before
    for x, z in cells[junk:]:
        if left and out_of_the_way(b, x, y, z):           # some of it can't be walked through; judged as each lands
            try:
                name, rot = rng.choice(loot), rng.randrange(4)
                if any((a, c) in keep_clear or by_door(b, a, y, c) or not clear_of_steps(b, a, y, c)
                       for a, _, c in b.other_cells(x, y, z, name, rot)):
                    continue
                b.put(x, y, z, name, rot)
                left -= 1
            except ValueError:                             # a two-cell container with no room for its other half
                pass


# ---- route walker --------------------------------------------------------------------------------

WALK_THROUGH = ("newspaper", "gore", "cntBookPile0", "garbage_decor", "rubbishDecor", "bloodDecor", "glassBroken", "rubblePile",
                "picture", "painting", "wallClock", "signPoster", "posterCalendar", "signExit", "signBulletin", "rubbleRamp")


def kind(b, x, y, z):
    """How a walker sees a cell: free, door, ladder, catwalk (stand in it), trap (false floor), floor, block."""
    if not b.inb(x, y, z):
        return "free" if y >= b.sy else "block"
    n = b.name(x, y, z)
    if n == "child":
        px, py, pz = b.reserved[(x, y, z)]
        n = b.name(px, py, pz)
        if py < y and "stairs" in n.lower():
            return "free"                                 # the rail half of a 1x2x1 railed stair
    p = b.game.props(n)
    cls = p.get("Class")
    if n == "air" or cls in ("Sleeper", "Light") or "RailOnly" in n or n.startswith(WALK_THROUGH) or n.endswith(":roadPaintDashCNTR"):
        return "free"
    if n.startswith("corrugatedMetalShapes:catwalkV2") or n.startswith("steelShapes:catwalkV2") and "RailOnly" not in n:
        return "catwalk"
    if cls == "TrapDoor":
        return "trap"
    if p.get("BlockTag") == "Door" or ("oor" in n and cls != "TrapDoor" and (p.get("MultiBlockDim") or "1,2,1").split(",")[1] == "2"):
        return "door"
    if cls == "Ladder":
        return "ladder"
    if n.startswith("terr") or n.endswith((":cube", ":cubeHalf")) or "stairs" in n.lower():
        return "floor"
    if flat_on_floor(b, x, y, z, n):
        return "catwalk"                                  # a mat, a roof's surface plate: you walk on it, not over it
    collide = p.get("Collide")
    if p.get("Shape") == "ModelEntity" and collide is not None and "movement" not in collide:
        return "free"                                     # the game lets a player through it: trash piles, bags
    return "block"


FLAT = 0.25            # a shape no taller than this, lying on the bottom of its cell, is walked on like a floor


def flat_on_floor(b, x, y, z, name=None):
    """A shape lying flat on the bottom of its cell (a plate laid as a mat or a roof's surface, a floor strip): a
    player steps onto it and stands in its cell, with the rest of the cell's height above."""
    n = name or b.name(x, y, z)
    if ":" not in n or not shapes.known(n) or not hasattr(b, "rot"):
        return False
    rot = b.rot(x, y, z)
    if rot >= 24:
        return False
    lo, hi = shapes.box(n, rot)
    return lo[1] < 0.05 and hi[1] <= FLAT


def walk(b, start, traps="fall", off_limits=None, gates=None, closed=(), thin=(), edges=(), cost=None):
    """Every cell a player can reach on foot from `start` (a feet cell, or a list of them to walk from all at once:
    seen then keeps the order cells were reached, nearest first): steps up one, drops any height, ladders,
    doors open, catwalks. traps "fall" (a false floor gives way under you) or "avoid" (nobody steps on one).
    off_limits(cell) -> True for cells the walker may not enter. gates {door parent cell: source cell}: that door
    stays shut until the walker stands within GATE_REACH of its key rack / switch. closed: door parent cells that
    never open (locked with no key: the player would have to break them). thin: cells someone can stand in
    although a block is there (a chain-link panel on one edge of its cell), with `edges` the moves between two
    neighbouring cells that the panels stop (frozensets of the two cells); design's layout.thin_fences makes both.
    cost(cell) -> 0 or 1: the price of stepping into a cell (indoors 1, outdoors 0); the walk then takes the
    cheapest way to each cell (a 0-1 search) instead of the shortest, and keeps that order.
    Returns {cell: previous cell}."""
    gates = dict(gates or {})
    shut = set(closed) | set(gates)
    while True:
        seen = _walk(b, start, traps, off_limits, _door_cells(b, shut), set(thin), set(edges), cost)
        opened = {d for d in shut & set(gates) if _reaches(b, seen, gates[d])}
        if not opened:
            return seen
        shut -= opened
        gates = {d: s for d, s in gates.items() if d not in opened}


def _door_cells(b, doors):
    cells = set()
    kids = getattr(b, "children_of", {})
    for d in doors:
        cells.add(tuple(d))
        cells.update(kids.get(tuple(d), ()))
        if not kids:                                      # a grid without the child map: the door is 1 wide, 2 tall
            cells.add((d[0], d[1] + 1, d[2]))
    return cells


def _reaches(b, seen, source):
    """Can someone standing in a seen cell use `source`: within GATE_REACH and in sight of it (not through a wall)."""
    sx, sy, sz = source
    for x, y, z in seen:
        if abs(x - sx) <= GATE_REACH and abs(z - sz) <= GATE_REACH and -1 <= sy - y <= 2 and _sight(b, (x, y, z), source):
            return True
    return False


def _sight(b, feet, target):
    """Line from eye height (feet + 1.6) to the middle of `target` crosses no block, floor or door cell."""
    ex, ey, ez = feet[0] + 0.5, feet[1] + 1.6, feet[2] + 0.5
    tx, ty, tz = target[0] + 0.5, target[1] + 0.5, target[2] + 0.5
    for i in range(1, 16):
        f = i / 16
        c = (int(ex + (tx - ex) * f), int(ey + (ty - ey) * f), int(ez + (tz - ez) * f))
        if c in (tuple(target), tuple(feet), (feet[0], feet[1] + 1, feet[2])):
            continue
        if kind(b, *c) in ("block", "floor", "door") or flat_on_floor(b, *c):
            return False
    return True


def _walk(b, start, traps, off_limits, shut, thin=frozenset(), edges=frozenset(), cost=None):
    K = {}

    def k(x, y, z):
        c = (x, y, z)
        if c not in K:
            K[c] = "free" if c in thin else kind(b, x, y, z)
        return K[c]

    def passable(x, y, z):
        return k(x, y, z) in ("free", "door", "ladder", "catwalk") and (x, y, z) not in shut

    def head(x, y, z):                                    # room for a head: a mat laid in the cell is a ceiling
        return passable(x, y, z) and ((x, y, z) in thin or not flat_on_floor(b, x, y, z))

    def can_stand(x, y, z):
        return passable(x, y, z) and head(x, y + 1, z) and (k(x, y - 1, z) in ("floor", "trap", "block", "ladder")
                                                            or k(x, y, z) in ("ladder", "catwalk"))
    if start is not None and len(start) == 0:
        return {}
    starts = [tuple(s) for s in start] if isinstance(start[0], (tuple, list)) else [tuple(start)]
    seen = dict.fromkeys(starts)
    dist = dict.fromkeys(starts, 0)
    q = deque(starts)
    while q:
        c = q.popleft()
        x, y, z = c
        nexts = []
        for dx, dz in STEP.values():
            for dy in (0, 1):
                nxt = (x + dx, y + dy, z + dz)
                if dy == 1 and not head(x, y + 2, z):
                    continue
                if b.inb(*nxt) and can_stand(*nxt):
                    nexts.append(nxt)
            nx, nz = x + dx, z + dz
            if b.inb(nx, y, nz) and passable(nx, y, nz) and head(nx, y + 1, nz) and not can_stand(nx, y, nz):
                fy = y
                while fy > 0 and passable(nx, fy - 1, nz) and k(nx, fy - 1, nz) != "ladder" and k(nx, fy, nz) != "catwalk":
                    fy -= 1
                if can_stand(nx, fy, nz):
                    nexts.append((nx, fy, nz))
            if traps == "fall" and b.inb(nx, y - 1, nz) and k(nx, y - 1, nz) == "trap" and passable(nx, y, nz):
                fy = y - 1
                while fy > 0 and k(nx, fy, nz) != "catwalk" and (passable(nx, fy - 1, nz) or k(nx, fy - 1, nz) == "trap"):
                    fy -= 1
                nexts.append((nx, fy, nz))
        if k(x, y, z) == "ladder" or k(x, y - 1, z) == "ladder":
            for dy in (1, -1):
                nxt = (x, y + dy, z)
                if b.inb(*nxt) and passable(*nxt) and head(x, y + dy + 1, z):
                    nexts.append(nxt)
        if traps == "avoid":
            nexts = [n for n in nexts if k(n[0], n[1] - 1, n[2]) != "trap"]
        if off_limits:
            nexts = [n for n in nexts if not off_limits(n)]
        if edges:                                         # a move across a fence panel, at either end's height
            nexts = [n for n in nexts if n[0] == x and n[2] == z or
                     frozenset({c, (n[0], y, n[2])}) not in edges and frozenset({(x, n[1], z), n}) not in edges]
        for nxt in nexts:
            if cost is None:
                if nxt not in seen:
                    seen[nxt] = c
                    q.append(nxt)
                continue
            d = dist[c] + cost(nxt)                       # 0-1 search: free steps go to the front of the queue
            if nxt not in dist or d < dist[nxt]:
                dist[nxt] = d
                seen[nxt] = c
                (q.appendleft if d == dist[c] else q.append)(nxt)
    if cost is not None:                                  # cheapest first, as the plain walk keeps nearest first
        return {c: seen[c] for c in sorted(seen, key=lambda c: dist[c])}
    return seen
