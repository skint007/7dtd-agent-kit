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


# ---- chain-link fences -----------------------------------------------------------------------------------------
# Each piece is a panel on one edge of its cell, the edge opposite its front: rotation 0 on the south edge, then
# west, north, east. A corner piece at rotation r is the panels of rotations r - 1 and r meeting at a cell corner
# (0: south and east edges, joining runs to the west and the north). A gate turns the way its rails do. Measured on
# v3.5 vanilla: corners join their runs at exactly these rotations, runs keep one rotation along their length,
# posts come every few panels and stand either side of a gate.
CHAINLINK = dict(bottom="chainlinkFenceBottomPlain", top="chainlinkFenceTopPlainRail",
                 bottom_post="chainlinkFenceBottomPlainPoleLeft", top_post="chainlinkFenceTopPlainPoleLeft",
                 bottom_post2="chainlinkFenceBottomPlainPoleRight", top_post2="chainlinkFenceTopPlainPoleRight",
                 bottom_corner="chainlinkFenceBottomPlainCorner", top_corner="chainlinkFenceTopPlainCorner",
                 gate="chainlinkFenceDoor", gate2="chainlinkFenceDoorDouble")
EDGE_ROT = {"south": 0, "west": 1, "north": 2, "east": 3}
CORNER_ROT = {frozenset(("south", "east")): 0, frozenset(("south", "west")): 1, frozenset(("north", "west")): 2,
              frozenset(("north", "east")): 3}
_DIR = {(1, 0): "east", (-1, 0): "west", (0, 1): "north", (0, -1): "south"}
_RIGHT = {"east": "south", "south": "west", "west": "north", "north": "east"}
_LEFT = {v: k for k, v in _RIGHT.items()}


def fence(b, path, y, *, gates=(), openings=(), hand=None, post_every=4, kit=CHAINLINK):
    """A two-high chain-link fence along `path`, a list of (x, z) cells where the line turns; repeat the first cell
    at the end to close a loop. y is the ground cell the fence stands in. Each panel goes on the edge of its cell on
    the `hand` ("left" / "right") side of the way the path runs; a closed loop defaults to its outside edge and an
    open path to the right. A corner where the line turns away from that side gets a corner piece; one where it
    turns toward it is left empty, the two runs meeting at the cell's corner. `gates`: cells on the path that get a
    gate instead (two side by side make a double gate), with a post either side; `openings`: cells left open (a
    driveway), with a post either side. Cells already holding a block, or with one over them (a wall the fence
    runs up to), are left alone. A gate can't go on a turn. Everything is checked before anything is built, so a
    ValueError leaves the builder as it was. Returns {"cells": [...], "gates": [gate parent cells]}."""
    pts = [tuple(p) for p in path]
    if len(pts) < 2:
        raise ValueError("A fence path needs at least two points")
    closed = pts[0] == pts[-1]
    if hand is None:
        area = sum(a[0] * b_[1] - b_[0] * a[1] for a, b_ in zip(pts, pts[1:]))
        hand = ("right" if area > 0 else "left") if closed else "right"
    side = _RIGHT if hand == "right" else _LEFT
    cells = []                                             # (x, z, direction in, direction out)
    for a, b_ in zip(pts, pts[1:]):
        if a[0] != b_[0] and a[1] != b_[1]:
            raise ValueError(f"Fence segment {a} -> {b_} is not straight along x or z")
        n = max(abs(b_[0] - a[0]), abs(b_[1] - a[1]))
        d = ((b_[0] > a[0]) - (b_[0] < a[0]), (b_[1] > a[1]) - (b_[1] < a[1]))
        for k in range(n):
            cells.append([a[0] + k * d[0], a[1] + k * d[1], _DIR[d], _DIR[d]])
    if closed:
        cells[0][2] = cells[-1][3]
    else:
        last = cells[-1][3]
        cells.append([pts[-1][0], pts[-1][1], last, last])
    for i in range(1, len(cells)):
        cells[i][2] = cells[i - 1][3]
    seen_cells = [(x, z) for x, z, _, _ in cells]
    if len(set(seen_cells)) != len(seen_cells):
        raise ValueError(f"The fence path crosses itself at {sorted({c for c in seen_cells if seen_cells.count(c) > 1})}")
    missing = [n for n in kit.values() if not b.game.exists(n)]
    if missing:
        raise ValueError(f"Unknown fence blocks: {missing}")
    gates = {tuple(c) for c in gates}
    openings = {tuple(c) for c in openings}
    off_path = sorted((gates | openings) - set(seen_cells))
    if off_path:
        raise ValueError(f"Gates or openings not on the fence path: {off_path}")
    turns = {(x, z) for x, z, d_in, d_out in cells if d_in != d_out}
    inside = [i for i, (x, z, d_in, d_out) in enumerate(cells) if d_in != d_out and d_out == side[d_in]]
    beside = {(cells[j][0], cells[j][1]) for i in inside for j in (i - 1, (i + 1) % len(cells))}
    if openings & (beside | {(cells[i][0], cells[i][1]) for i in inside}):                                  # the runs meet at that corner's point: no end to post
        raise ValueError(f"Keep openings off the cells beside an inside corner: {sorted(openings & beside)}")
    if gates & turns:
        raise ValueError(f"A gate can't go where the fence turns: {sorted(gates & turns)}")
    plan, placed, gate_parents, run = [], [], [], 0       # check everything, then build: a refusal changes nothing
    for i, (x, z, d_in, d_out) in enumerate(cells):
        if not b.is_air(x, y, z) or not b.is_air(x, y + 1, z):
            if (x, z) in gates:
                raise ValueError(f"Gate cell {(x, y, z)} needs two clear cells")
            run = 0                                        # a wall the fence runs up to, or something over the cell
            continue
        if (x, z) in gates or (x, z) in openings:
            run = 0
            continue
        e_in, e_out = side[d_in], side[d_out]
        if e_in != e_out:
            if d_out == side[d_in]:                        # turned toward the panels' side: the runs meet at a corner
                continue
            r = CORNER_ROT[frozenset((e_in, e_out))]
            plan += [((x, y, z), kit["bottom_corner"], r), ((x, y + 1, z), kit["top_corner"], r)]
            run = 0
        else:
            r = EDGE_ROT[e_in]
            nxt = cells[(i + 1) % len(cells)] if closed or i + 1 < len(cells) else None
            prv = cells[i - 1] if closed or i > 0 else None
            by_gate = any(c and ((c[0], c[1]) in gates or (c[0], c[1]) in openings) for c in (nxt, prv))
            post = by_gate or (post_every and run % post_every == post_every - 1)
            plan += [((x, y, z), kit["bottom_post"] if post else kit["bottom"], r),
                     ((x, y + 1, z), kit["top_post"] if post else kit["top"], r)]
            run += 1
        placed.append((x, y, z))
    todo = [(x, z, d) for x, z, d, _ in cells if (x, z) in gates]
    taken = {c for c, _, _ in plan}
    while todo:
        x, z, d = todo.pop(0)
        r = EDGE_ROT[side[d]]
        step = {"east": (1, 0), "west": (-1, 0), "north": (0, 1), "south": (0, -1)}[d]
        pair = next(((ox, oz, od) for ox, oz, od in todo
                     if od == d and (abs(ox - x), abs(oz - z)) == (abs(step[0]), abs(step[1]))), None)
        if pair and b.game.exists(kit["gate2"]):
            todo.remove(pair)
            for px, pz in ((x, z), (pair[0], pair[1])):    # the parent whose other leaf lands on the partner cell
                if [(c[0], c[2]) for c in b.other_cells(px, y, pz, kit["gate2"], r) if c[1] == y] == \
                        [(pair[0], pair[1]) if (px, pz) == (x, z) else (x, z)]:
                    plan.append(((px, y, pz), kit["gate2"], r))
                    gate_parents.append((px, y, pz))
                    break
            else:
                raise ValueError(f"No rotation puts a double gate's leaves on {(x, z)} and {pair[:2]}")
        else:
            plan.append(((x, y, z), kit["gate"], r))
            gate_parents.append((x, y, z))
    claimed = {}                                           # every cell of every piece must be free, in bounds and
    for pos, name, r in plan:                              # no other piece's (two wide gates can overlap)
        for c in [pos, *b.other_cells(*pos, name, r)]:
            if not b.inb(*c) or (c != pos and c in taken) or not b.is_air(*c) or c in claimed:
                raise ValueError(f"{name} at {pos} needs the cell {c}"
                                 + (f", which {claimed[c][1]} at {claimed[c][0]} takes" if c in claimed else ""))
            claimed[c] = (pos, name)
    for pos, name, r in plan:
        b.put(*pos, name, r)
    return {"cells": placed, "gates": gate_parents}
