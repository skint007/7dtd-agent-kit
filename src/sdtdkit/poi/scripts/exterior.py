"""Storefronts and parking based on store_electronics_02.

Start at the left edge nearest the street, at walking height (ground + 1).
Face the building. Width runs to your right, depth runs toward the building.
Build the sidewalk before the parking row so signs can stand on the curb.
"""
import random

import shapes
from prefab_builder import FACING, paint

CUBE = "concreteShapes:cube"
EDGE = "concreteShapes:cubeTrimQuarterEdgeTwoSided"
ROUND = "concreteShapes:cubeTrimCornerRound"
CURB = paint(top=97, east=139)  # the trim uses the block's local east paint slot
PAVERS = paint(top=70)
SIDEWALK = paint(top=97)


def _position(start, facing, offset):
    if facing not in FACING:
        raise ValueError(f"Expected a compass direction, got {facing!r}")
    dx, dy, dz = shapes.turn_offset(offset, FACING[facing])
    x, y, z = start
    return x + dx, y + dy, z + dz


def _level_terrain(b, pos):
    x, y, z = pos
    return b.game.props(b.name(*pos)).get("Shape") == "Terrain" and b.density[z, y, x] == -128


def _clearance(b, start, facing, x, z):
    """Check the space a person or vehicle will occupy before laying the surface."""
    for height in (0, 1):
        pos = _position(start, facing, (x, height, z))
        if not b.inb(*pos) or not b.is_air(*pos):
            raise ValueError(f"Need clear space at {pos}")
        px, py, pz = pos
        if b.density[pz, py, px] != 127:
            raise ValueError(f"Uneven ground at {pos}")


def _place(b, start, facing, pieces):
    """Turn the north-facing layout as a unit. Check every footprint before changing the builder."""
    pending = []
    taken = set()
    for dx, dy, dz, name, rot, tex in pieces:
        pos = _position(start, facing, (dx, dy, dz))
        rot = shapes.turn(rot, FACING[facing])
        if not b.game.exists(name):
            raise ValueError(f"Unknown block {name}")
        for cell in [pos, *b.other_cells(*pos, name, rot)]:
            if not b.inb(*cell) or cell in taken:
                raise ValueError(f"{name} at {pos} needs space at {cell}")
            taken.add(cell)
            old = b.name(*cell)
            x, y, z = cell
            if old == "air" and b.density[z, y, x] == 127:
                continue
            if dy != -1 or not _level_terrain(b, cell):
                raise ValueError(f"{name} at {pos} would overwrite {old} at {cell}")
        if name != "terrAsphalt" or b.name(*pos) != name:
            pending.append((pos, name, rot, tex))
    for pos, name, rot, tex in pending:
        b.put(*pos, name, rot, tex)


def parking_row(b, start, facing, spaces, *, accessible=(), wheel_stops=True, weathering=0.0):
    """Lay 3*spaces+1 by 5 cells of asphalt and flat white lines. Accessible bay indices start at zero.
    Their signs stand one row farther in, on an existing sidewalk or level ground. Weathering (0..1)
    is the chance of a crooked or broken stop, repeatable for the same layout."""
    if spaces < 1 or not 0 <= weathering <= 1:
        raise ValueError("Need at least one space and weathering between 0 and 1")
    accessible = set(accessible)
    if not accessible.issubset(range(spaces)):
        raise ValueError(f"Accessible spaces must be numbered 0 through {spaces - 1}")
    rng = random.Random(f"{start}:{facing}")
    pieces = []
    for x in range(3 * spaces + 1):
        for z in range(5):
            _clearance(b, start, facing, x, z)
            pieces.append((x, -1, z, "terrAsphalt", 0, 0))
            if x % 3 == 0:
                pieces.append((x, 0, z, "concreteShapes:roadPaintDashCNTR", 1, paint(north=151)))
    for i in range(spaces):
        x = 3 * i + 1
        if wheel_stops:
            wear = rng.choice(("Crooked1", "Crooked2", "Broken")) if rng.random() < weathering else ""
            colour = "Blue" if i in accessible else "Yellow"
            pieces.append((x, 0, 4, f"parkingBlock{wear}{colour}", 2, 0))
        if i in accessible:
            support = _position(start, facing, (x, -1, 5))
            ground = b.name(*support)
            if ground == "air":
                pieces.append((x, -1, 5, CUBE, 0, SIDEWALK))
            elif ground not in (CUBE, EDGE, ROUND) and not _level_terrain(b, support):
                raise ValueError(f"Parking sign needs level ground at {support}")
            pieces.append((x, 0, 5, "signHandicapParking", 2, 0))
    _place(b, start, facing, pieces)


def sidewalk(b, start, facing, width, depth=3, *, rounded=True):
    """A flush concrete walk with a yellow curb along the street and optional rounded returns."""
    if width < 2 or depth < 1:
        raise ValueError("Sidewalk needs width >= 2 and depth >= 1")
    pieces = []
    for x in range(width):
        for z in range(depth):
            _clearance(b, start, facing, x, z)
            if rounded and x in (0, width - 1):
                if z == 0:
                    pieces.append((x, -1, z, ROUND, 2 if x == 0 else 1, CURB))
                else:
                    pieces.append((x, -1, z, EDGE, 3 if x == 0 else 1, CURB))
            elif z == 0:
                pieces.append((x, -1, z, EDGE, 2, CURB))
            else:
                pieces.append((x, -1, z, CUBE, 0, SIDEWALK))
    _place(b, start, facing, pieces)


def entrance(b, start, facing, width=5, depth=3, *, bollards=True):
    """A clear brick path with a yellow curb on each side. Total width is width + 2."""
    if width < 1 or depth < 1:
        raise ValueError("Entrance needs positive width and depth")
    pieces = []
    for z in range(depth):
        for x in range(1, width + 1):
            _clearance(b, start, facing, x, z)
            pieces.append((x, -1, z, CUBE, 0, PAVERS))
        pieces.append((0, -1, z, ROUND if z == 0 else EDGE, 1, CURB))
        pieces.append((width + 1, -1, z, ROUND if z == 0 else EDGE, 2 if z == 0 else 3, CURB))
    if bollards:
        for x in (0, width + 1):
            pieces.append((x, 0, 0, "decoMetalBollard", 0, 0))
    _place(b, start, facing, pieces)
