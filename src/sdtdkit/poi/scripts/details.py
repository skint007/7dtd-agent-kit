"""Architectural detail for a POI made with prefab_builder.Builder: the trim, mouldings, parapets and roofs that
make a vanilla building read as a building and not a box of cubes.

Plain cubes are under half of a vanilla POI's structure (median 46%) and were 50-90% of the first scripted ones.
What vanilla puts where is measured (`7dtd-kit poi palette <theme>`, `poi shape <name>`); these helpers build the assemblies it
uses most, with every rotation solved from the shape's geometry (shapes.py) instead of guessed:

    import details as d
    d.window_trim(b, (10, 5, 0), (11, 6, 0), "south")              # sill, lintel and jambs on the outside
    d.trim_windows(b, 0, 15, 0, 10, 2, 8)                          # ... or every window in the outside walls at once
    d.baseboard(b, 1, 14, 1, 9, 1)                                 # the room's bottom wall course gets baseboards
    d.crown(b, 1, 14, 1, 9, 3)                                     # crown moulding under the ceiling
    d.course(b, 0, 15, 0, 10, 1)                                   # a plinth: the walls' bottom course, trimmed
    d.parapet(b, 0, 15, 0, 10, 5)                                  # a low wall round a flat roof
    d.gable_roof(b, -1, 16, -1, 11, 5, ridge="x")                  # a pitched roof with eaves and gable ends
    d.put_toward(b, 4, 3, 7, "woodShapes:plate", "top")            # any shape, by where its bulk should go
    d.put_facing(b, 4, 1, 7, "brickShapes:cubeTrimHalfSplit", "east")

Coordinates are prefab-local: x east, y up, z north; boxes are inclusive. Sides are "north", "east", "south",
"west", "top", "bottom". Run `7dtd-kit poi design <prefab>` afterwards: it grades each part of the building
against vanilla.
"""
import shapes
from furnish import OPPOSITE, STEP, closes  # noqa: F401  (closes is used here and by build scripts as d.closes)
from prefab_builder import FACES

LEFT_OF = {"north": "west", "east": "north", "south": "east", "west": "south"}     # one step anticlockwise
SIDE_FACE = ("south", "west", "north", "east")


# ---- single shapes ---------------------------------------------------------------------------------

def put_toward(b, x, y, z, name, *sides, tex=0):
    """Put a shape with its bulk toward the given sides, most important first: a plate "top" (against the
    ceiling), a trim strip "north", "west" (flat on the north wall, at the west end of the cell), a ramp "bottom",
    "east" (high side east)."""
    b.put(x, y, z, name, shapes.rot_toward(name, *sides), tex)


def put_facing(b, x, y, z, name, side, tex=0):
    """Put a shape with its front to `side`: a full cube's baseboard or trim face, a wall-hugging trim's open
    side."""
    b.put(x, y, z, name, shapes.rot_facing(name, side), tex)


def turn_paint(tex, rot, was=0):
    """The paint word that keeps each world face's paint when a block at rotation `was` (0-3) is replaced by one
    at rotation `rot` (0-3). Paint slots belong to the block's own faces, so they turn with it."""
    faces = [(tex >> (8 * i)) & 0xFF for i in range(6)]
    world = {SIDE_FACE[(i + was) % 4]: faces[FACES.index(s)] for i, s in enumerate(SIDE_FACE)}
    out = list(faces)
    for i, s in enumerate(SIDE_FACE):                    # local side i ends up on world side (i + rot) % 4
        out[FACES.index(s)] = world[SIDE_FACE[(i + rot) % 4]]
    return sum(v << (8 * i) for i, v in enumerate(out))


def _material(name):
    return name.split(":", 1)[0] if ":" in name else None


def _tex(b, x, y, z):
    return int(b.textures[z, y, x])


# ---- windows ---------------------------------------------------------------------------------------

def window_trim(b, lo, hi, outward, material="woodShapes", tex=0, sill=True, lintel=True, jambs=True):
    """Frame an opening the way vanilla frames a house window: a sill under it, a lintel over it and a strip up
    each side, all in the cells just outside the wall (vanilla: 84% of a house's window cells have a trim piece
    beside them, 14% of a shop's). lo, hi: opposite corners (x, y, z) of the opening in the wall; outward: the side the
    outside is on. Call it again with the opposite `outward` to frame the inside. Only fills empty cells that
    have wall behind them, except that a crown moulding in a side strip's cell gives way to it (a window that
    reaches the ceiling). A sill, lintel or side strip that can't run its whole length (furniture, a cupboard,
    the ceiling in the way) is left out: half a strip up a window reads as a mistake. Returns the cells it
    filled."""
    (x0, y0, z0), (x1, y1, z1) = [tuple(min(a, c) for a, c in zip(lo, hi)), tuple(max(a, c) for a, c in zip(lo, hi))]
    ox, oz = STEP[outward]
    wall = OPPOSITE[outward]
    along_x = outward in ("north", "south")
    if (z0 != z1) if along_x else (x0 != x1):
        raise ValueError(f"window_trim: the opening {lo}..{hi} is not flat in a wall facing {outward}")
    a0, a1 = (x0, x1) if along_x else (z0, z1)
    low, high = ("west", "east") if along_x else ("south", "north")

    def cell(a, y):
        return (a, y, z0 + oz) if along_x else (x0 + ox, y, a)

    done = []

    def plan(a, y, shape, *sides):
        """What goes in a cell: (cell, block, rotation, paint), or None when the piece can't go there."""
        c = cell(a, y)
        if not b.inb(*c):
            return None
        cur, rot = b.name(*c), shapes.rot_toward(shape, *sides)
        both = shapes.rot_toward("windowTrimSides", wall)
        if cur.endswith(":" + shape) and b.rot(*c) == rot or (shape, cur.split(":")[-1], b.rot(*c)) == ("windowTrim", "windowTrimSides", both):
            return c, None, rot, tex                       # already there (an earlier pass): nothing to add
        if not closes(b, c[0] - ox, c[1], c[2] - oz, outward):
            return None
        if cur == "air" or shape == "windowTrim" and cur.split(":")[-1].startswith("crown"):
            return c, f"{material}:{shape}", rot, tex
        if (shape == "windowTrim" and cur.endswith(":windowTrim")
                and b.rot(*c) == shapes.rot_toward(shape, wall, OPPOSITE[sides[1]])):
            # the next window's jamb, one block along: the cell takes a strip on both sides
            return c, cur + "Sides", both, _tex(b, *c)
        return None

    def member(pieces):
        if all(pieces):
            for c, name, rot, paint_ in pieces:
                if name:
                    b.put(*c, name, rot, paint_)
                    done.append(c)
    if sill:
        member([plan(a, y0 - 1, "windowTrimBottom", wall, "top") for a in range(a0, a1 + 1)])
    if lintel:
        member([plan(a, y1 + 1, "windowTrimBottom", wall, "bottom") for a in range(a0, a1 + 1)])
    if jambs:
        member([plan(a0 - 1, y, "windowTrim", wall, high) for y in range(y0, y1 + 1)])
        member([plan(a1 + 1, y, "windowTrim", wall, low) for y in range(y0, y1 + 1)])
    return done


def trim_windows(b, x0, x1, z0, z1, y0, y1, sides=("south", "west", "north", "east"), **trim):
    """Frame every window in the outside walls of a building: finds each group of window blocks (whole, broken,
    boarded or empty) in the walls of the outline x0..x1, z0..z1 between heights y0 and y1 and runs window_trim
    round it. sides: which walls (leave one out where a fire escape or a neighbour stands against it). Other
    arguments go to window_trim (material, tex, sill, lintel, jambs). Groups that aren't a rectangle are left
    alone and counted. Returns {"windows": groups it went round, "cells": trim pieces placed (none for a group
    whose every piece had something in the way), "irregular": groups left}."""
    out = {"windows": 0, "cells": 0, "irregular": 0}

    def is_window(x, y, z):
        n = b.name(x, y, z).lower()
        return "window" in n and "trim" not in n
    for side in sides:
        along_x = side in ("north", "south")
        fixed = {"south": z0, "north": z1, "west": x0, "east": x1}[side]
        a0, a1 = (x0, x1) if along_x else (z0, z1)

        def cell(a, y):
            return (a, y, fixed) if along_x else (fixed, y, a)
        todo = {(a, y) for a in range(a0, a1 + 1) for y in range(y0, y1 + 1) if is_window(*cell(a, y))}
        while todo:
            group, grow = set(), [todo.pop()]
            while grow:
                a, y = grow.pop()
                group.add((a, y))
                for n in ((a + 1, y), (a - 1, y), (a, y + 1), (a, y - 1)):
                    if n in todo:
                        todo.discard(n)
                        grow.append(n)
            lo = (min(a for a, _ in group), min(y for _, y in group))
            hi = (max(a for a, _ in group), max(y for _, y in group))
            if len(group) != (hi[0] - lo[0] + 1) * (hi[1] - lo[1] + 1):
                out["irregular"] += 1
                continue
            done = window_trim(b, cell(*lo), cell(*hi), side, **trim)
            out["windows"] += 1
            out["cells"] += len(done)
    return out


# ---- rooms -----------------------------------------------------------------------------------------

def _room_walls(x0, x1, z0, z1):
    """(wall cell x, z, side of the room the wall is on) for every cell of the four walls round a room."""
    for x in range(x0, x1 + 1):
        yield x, z0 - 1, "south"
        yield x, z1 + 1, "north"
    for z in range(z0, z1 + 1):
        yield x0 - 1, z, "west"
        yield x1 + 1, z, "east"


def baseboard(b, x0, x1, z0, z1, y, strip=0):
    """Give a room baseboards: the bottom course of its walls (the plain cubes at height y round the room's floor
    cells x0..x1, z0..z1) becomes cubeBaseboard, face to the room, material and paint kept. A wall cell that
    already shows a baseboard to the room behind it takes cubeBaseboard4Sided (the two-sided shape has its boards
    on faces that meet at a corner, not on opposite ones). Vanilla: 61% of the bottom course of
    inside walls is something other than a plain cube. strip: paint for the baseboard itself (0 keeps the
    shape's own white board; 118 oak and 51 are vanilla's usual). Returns the cells changed."""
    done = []
    for x, z, side in _room_walls(x0, x1, z0, z1):
        if not b.inb(x, y, z):
            continue
        name = b.name(x, y, z)
        mat = _material(name)
        face = OPPOSITE[side]                              # the wall is on `side` of the room: it faces back in
        if mat and name.endswith(":cube") and b.rot(x, y, z) < 4:
            rot = shapes.rot_facing("cubeBaseboard", face)
            tex = turn_paint(_tex(b, x, y, z), rot, b.rot(x, y, z))
            tex = (tex & ~(0xFF << 8)) | ((strip & 0xFF) << 8)        # the board is drawn from the bottom slot
            b.put(x, y, z, f"{mat}:cubeBaseboard", rot, tex)
            done.append((x, y, z))
        elif mat and name.endswith(":cubeBaseboard") and b.rot(x, y, z) == shapes.rot_facing("cubeBaseboard", side):
            b.put(x, y, z, f"{mat}:cubeBaseboard4Sided", b.rot(x, y, z), _tex(b, x, y, z))
            done.append((x, y, z))
    return done


def course(b, x0, x1, z0, z1, y, shape="cubeTrimHalfSplit", strip=None):
    """Turn one course of a building's outside walls into a trim course: the plain cubes at height y on the
    outline x0..x1, z0..z1 become `shape`, face out, material and paint kept. cubeTrimHalfSplit or cubeBaseboard
    at the foot makes the plinth vanilla gives most walls (63% of the bottom course of its outside walls is
    something other than a plain cube); the same one or two courses under the roof makes a cornice. A corner
    takes the shape's 4Sided form where it has one, so the band turns the corner. strip: paint for the trim band
    itself (drawn from the bottom slot), None keeps the shape's own. Returns the cells changed."""
    done = []
    corner = shape + "4Sided" if shapes.known(shape + "4Sided") else shape
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            side = "south" if z == z0 else "north" if z == z1 else "west" if x == x0 else "east" if x == x1 else None
            name = b.name(x, y, z) if side and b.inb(x, y, z) else ""
            mat = _material(name)
            if not mat or not name.endswith(":cube") or b.rot(x, y, z) >= 4:
                continue
            rot = shapes.rot_facing(shape, side)
            tex = turn_paint(_tex(b, x, y, z), rot, b.rot(x, y, z))
            tex = (tex & ~(0xFF << 8)) | (((strip or 0) & 0xFF) << 8)
            b.put(x, y, z, f"{mat}:{corner if x in (x0, x1) and z in (z0, z1) else shape}", rot, tex)
            done.append((x, y, z))
    return done


def crown(b, x0, x1, z0, z1, y, material="woodShapes", tex=0):
    """Crown moulding round a room: in the top cells of the room (height y, right under the ceiling) along every
    wall, with corner pieces where two walls meet. Vanilla: crown is the most used shape where inside walls meet
    the ceiling (10% of those cells in houses, 4.5% in shops). Skips cells that are taken (a window's side strip
    reaching the ceiling: the crown stops at the frame), have no full wall face behind (a window) or no ceiling
    right above. Returns the cells filled."""
    done = []

    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            sides = [s for s, (dx, dz) in STEP.items()
                     if (x + dx < x0 or x + dx > x1 or z + dz < z0 or z + dz > z1) and closes(b, x + dx, y, z + dz, OPPOSITE[s])]
            if not sides or not b.is_air(x, y, z) or not closes(b, x, y + 1, z, "bottom"):
                continue
            pair = next(((s, t) for s in sides for t in sides if LEFT_OF[s] == t), None)
            if pair:
                b.put(x, y, z, f"{material}:crownInsideCorner", shapes.rot_toward("crownInsideCorner", *pair, "top"), tex)
            else:
                b.put(x, y, z, f"{material}:crown", shapes.rot_toward("crown", sides[0], "top"), tex)
            done.append((x, y, z))
    return done


# ---- roofs -----------------------------------------------------------------------------------------

def parapet(b, x0, x1, z0, z1, y, name="concreteShapes:cubeHalf", tex=0, height=1):
    """A low wall round a flat roof: a ring at height y on the roof's edge cells (x0..x1, z0..z1), `height` cells
    of full blocks with `name` on top (default a half block: vanilla caps 99% of outside walls with something
    other than a plain cube, in shops mostly cubeHalf, cubeQuarter and plates). Only fills empty cells; returns
    them."""
    done = []
    full = f"{_material(name)}:cube" if _material(name) else name
    ring = [(x, z) for x in range(x0, x1 + 1) for z in range(z0, z1 + 1) if x in (x0, x1) or z in (z0, z1)]
    for x, z in ring:
        for i in range(height):
            top = i == height - 1
            if b.inb(x, y + i, z) and b.is_air(x, y + i, z):
                n = name if top else full
                rot = shapes.rot_toward(n, "bottom") if top and abs(shapes.lean(n)).max() >= 0.02 else 0
                b.put(x, y + i, z, n, rot, tex)
                done.append((x, y + i, z))
    return done


PITCH = {
    # the shapes along one course from the eave inward (solid, shell), and the ridge piece for when the two
    # slopes meet on a single cell at that step (these run north-south at rotation 0)
    # under: what vanilla puts beneath the first piece of each course above the eaves in an open roof, and beneath
    # a ridge piece that starts a level. They close the step seen from the attic and hold the course up: the game
    # carries a block through its six faces, and without them a course only touches the one below along an edge.
    "low": dict(steps=("wedge60Tip", "wedge60"), shell=("wedge60Tip", "wedge60Incline"),
                ridge=("wedgeTipQuarter", "gable3Quarter"), under="wedge60Tip", ridge_under="cubeHalfgableInvertedQuarter"),
    "steep": dict(steps=("ramp",), shell=("rampIncline",), ridge=("wedgeTipHalf",), under="rampInclineFiller",
                  ridge_under="gableInvertedHalfHalfOffset"),
}


def gable_roof(b, x0, x1, z0, z1, y, ridge="x", pitch="low", material="woodShapes", tex=0, shell=True, ends=None,
               ends_tex=0, inset=1, skip_inside=False, inside_tex=None):
    """A pitched roof over the box x0..x1, z0..z1 with its eaves at height y, rising to a ridge along `ridge`
    ("x": the ridge runs east-west, the slopes fall north and south). Include the overhang in the box (vanilla
    eaves stick out one cell).

    pitch "low" rises one cell every two (wedge60Tip then wedge60: 49% of the roof cells of vanilla houses);
    "steep" rises one per cell (ramp). shell=True leaves the attic open (wedge60Incline / rampIncline carry the
    slope, on the filler pieces vanilla sets under each course: 74% of its rampInclines stand on a
    rampInclineFiller); False fills the roof solid. tex: paint, e.g. paint(66) asphalt shingles or paint(47) clay tiles,
    vanilla's two usual house roofs. ends: a material to close the two gable ends with ("woodShapes"), `inset`
    cells in from the roof's ends (the overhang); the end walls follow the slope with the same wedges, painted
    ends_tex with the roof's paint on top. Pass `inside_tex` (a paint word, e.g. paint(51)) to paint the inward
    face of both gable-end walls with the interior wall colour so exterior siding doesn't show inside the loft.
    None leaves the ends open. skip_inside=True leaves out every cell marked
    inside (Builder.mark_inside): use it when the roof's box reaches over a neighbouring room, so an overhang can't
    come through that room's wall or window; leave it off over an attic you marked as a room, or its roof goes
    missing. Only fills empty cells. Returns the ridge height."""
    spec = PITCH[pitch]
    along_x = ridge == "x"
    a0, a1 = (z0, z1) if along_x else (x0, x1)             # across the ridge
    r0, r1 = (x0, x1) if along_x else (z0, z1)             # along it
    low_side, high_side = ("south", "north") if along_x else ("west", "east")
    period = len(spec["steps"])
    span = a1 - a0 + 1
    ends = (_material(ends) or ends) if ends else None
    end_rows = {r0 + inset, r1 - inset} if ends else set()
    inward_of = ({r0 + inset: "east", r1 - inset: "west"} if along_x
                 else {r0 + inset: "north", r1 - inset: "south"}) if ends else {}
    end_paint = (ends_tex & ~0xFF) | (tex & 0xFF)          # wall paint on the sides, the roof's on the slope
    roof = tex & 0xFF

    def end_face_paint(base_word, r, rot=0):               # paint only the inward face of a gable-end block
        if inside_tex is None or r not in inward_of or rot >= 4:
            return base_word
        inward = inward_of[r]
        val = (inside_tex >> (8 * FACES.index(inward))) & 0xFF
        # local side i ends up on world side (i + rot) % 4, so the local side ending up on `inward` is index - rot
        local_side = SIDE_FACE[(SIDE_FACE.index(inward) - rot) % 4]
        local_slot = FACES.index(local_side)
        return (base_word & ~(0xFF << (8 * local_slot))) | (val << (8 * local_slot))

    def ridge_paint(name, paint_):                         # the roof's paint on a ridge piece's two slopes: wedgeTip
        if name.startswith("wedgeTip"):                    # shapes draw them from their own west and east faces,
            return (paint_ & ~(0xFF << 24) & ~(0xFF << 40)) | (roof << 24) | (roof << 40)
        return paint_                                      # gable3Quarter from its top

    def put(a, r, yy, name, rot, paint_):
        c = (r, yy, a) if along_x else (a, yy, r)
        if b.inb(*c) and b.is_air(*c) and not (skip_inside and b.inside[c[2], yy, c[0]]):
            b.put(*c, name, rot, paint_)

    top = y
    for i in range((span + 1) // 2):
        level = y + i // period
        top = max(top, level)
        low, high = a0 + i, a1 - i
        for r in range(r0, r1 + 1):
            end = r in end_rows
            solid = end or not shell
            mat, paint_ = (ends, end_paint) if end else (material, tex)
            starts = level > y and i % period == 0          # the first piece of a course above the eaves
            if low == high:                                 # the slopes meet on one cell: a ridge piece
                piece = spec["ridge"][i % period]
                rot = 1 if along_x else 0
                p_ = end_face_paint(paint_, r, rot) if end else paint_
                put(low, r, level, f"{mat}:{piece}", rot, ridge_paint(piece, p_))
                if starts and not solid:
                    put(low, r, level - 1, f"{mat}:{spec['ridge_under']}", 0 if along_x else 1, paint_)
            else:
                names = spec["steps"] if solid else spec["shell"]
                for a, outward in ((low, low_side), (high, high_side)):
                    # every roof wedge's front is its low side; the incline pieces turn with them
                    rot = shapes.rot_facing(spec["steps"][0], outward)
                    p_ = end_face_paint(paint_, r, rot) if end else paint_
                    put(a, r, level, f"{mat}:{names[i % period]}", rot, p_)
                    if starts and not solid:
                        under = spec["under"]               # the tip upside down, thick end out; the filler as its incline
                        put(a, r, level - 1, f"{mat}:{under}", shapes.rot_toward(under, "top", outward)
                            if under == names[0] else shapes.rot_facing(spec["steps"][0], outward), paint_)
            if solid:
                cube_paint = end_face_paint(ends_tex, r, 0) if end else tex
                for a in {low, high}:
                    for yy in range(y, level):
                        put(a, r, yy, f"{mat}:cube", 0, cube_paint)
        if low == high:
            break
    return top
