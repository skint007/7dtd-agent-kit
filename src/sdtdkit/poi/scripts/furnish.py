"""Building blocks for a POI made with prefab_builder.Builder: furniture placed the way vanilla places it, stairs
that don't need a jump, fire escapes, smashed walls, knocked-out and boarded windows, doors a key rack or switch
opens, room dressing, and a route walker that proves the intended path works and the shortcuts don't.

Every convention here was measured on v3.4 vanilla POIs (see the skill's references/poi-design.md). Coordinates
are prefab-local: x east, y up, z north. Sides are "north", "east", "south", "west".

    from prefab_builder import Builder
    import furnish as f
    b = Builder(42, 24, 42); rng = random.Random("my_poi")
    f.desk(b, rng, 10, 4, 12, "north", monitor=True)
    f.back_to(b, 3, 4, 20, "cntToilet03", "west")         # each prop's own front, from fronts.json
    f.face(b, 8, 4, 14, "oldChair1Brown", "north")
    f.stair_flight(b, 5, 4, 9, "north", steps=6, width=2, rail="right")
    f.dress_room(b, rng, 5, 13, 8, 15, 4)
    f.gated_door(b, door=(9, 15, 25), source=(13, 16, 11), back="east", index=2)
    seen = f.walk(b, start, gates={(9, 15, 25): (13, 16, 11)})
"""
from collections import deque

import fronts
from fronts import UnknownFront  # noqa: F401  (re-exported for scripts)
from prefab_builder import BACK_TO, FACING, paint  # noqa: F401  (BACK_TO / FACING only hold for north-facing props)

STEP = {"north": (0, 1), "east": (1, 0), "south": (0, -1), "west": (-1, 0)}
OPPOSITE = {"north": "south", "south": "north", "east": "west", "west": "east"}
CLIMB_ROT = {"south": 0, "west": 1, "north": 2, "east": 3}      # block stairs: rotation r climbs this way
DESK_ROT = {"north": 0, "east": 1, "south": 2, "west": 3}       # desk rotation whose open (sitting) side faces that way
EDGE_ROT = {"south": 0, "west": 1, "north": 2, "east": 3}       # rails: rotation r puts the rail on this edge
CORNER_ROT = {frozenset(("south", "east")): 0, frozenset(("west", "south")): 1,
              frozenset(("north", "west")): 2, frozenset(("east", "north")): 3}

STAIR = "concreteShapes:stairsFilledVerticalUV"                 # vanilla's solid stair; sits on a cube without a notch
STAIR_RAIL = {"right": "concreteShapes:stairsFilledRailingMetalRight", "left": "concreteShapes:stairsFilledRailingMetalLeft"}
THIN_STAIR = "corrugatedMetalShapes:stairsRailingMetal"        # fire-escape stair, 1x2x1, rail on the right climbing
WALK, WALK_RAIL, WALK_CORNER = ("corrugatedMetalShapes:catwalkV2", "corrugatedMetalShapes:catwalkV2Rail",
                                "corrugatedMetalShapes:catwalkV2RailCorner")
HALF_WRECK = ("concreteHalfDestroyed05Left", "concreteHalfDestroyed05Right", "concreteHalfDestroyed06",
              "concreteHalfDestroyed07Left", "concreteHalfDestroyed07Right", "concreteHalfDestroyed08")
BRICK_WRECK = tuple(f"brickShapes:brickDestroyed0{i}" for i in range(1, 6))
FLOOR_RUBBLE = ("rubblePileConcreteSmall", "rubblePileCement", "rubblePileBricksSmall", "rubblePileConcreteSmall")
FLOOR_JUNK = (["garbage_decor1", "garbage_decor2", "garbage_decor3"] * 3 + [f"newspaperDecor0{i}" for i in range(1, 5)] * 3 +
              [f"rubbishDecor{i:02d}" for i in (1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13)] +
              ["bloodDecor01", "bloodDecor02", "bloodDecor05", "bloodDecor06"] + ["rubblePileConcreteSmall"] * 2)
WALL_HANG = (["pictureSmallRandomHelper", "pictureMediumRandomHelper", "paintingPictureRandomHelper"] * 3 +
             ["pictureLargeRandomHelper", "signPosterWantedMissing01", "signPosterWantedMissing02", "posterCalendarWorkingStiff",
              "signBulletinBoard01", "signBulletinBoard02"])
CLOCKS = ("wallClock", "wallClockBroken")       # face south at rotation 0, unlike the hangings: fronts.py knows


# ---- small queries -------------------------------------------------------------------------------

def solid(b, x, y, z):
    n = b.name(x, y, z)
    return n not in ("air", "child") and b.game.props(n).get("Shape") != "ModelEntity"


def free_floor(b, x, y, z):
    """Two empty cells with something solid under them."""
    return b.is_air(x, y, z) and b.is_air(x, y + 1, z) and solid(b, x, y - 1, z)


def put_if_free(b, x, y, z, name, rot=0):
    if free_floor(b, x, y, z):
        try:
            b.put(x, y, z, name, rot)
            return True
        except ValueError:
            return False
    return False


def by_door(b, x, y, z):
    return any("oor" in b.name(x + dx, y, z + dz) for dx, dz in STEP.values())


# ---- furniture -----------------------------------------------------------------------------------

def face(b, x, y, z, name, toward, tex=0):
    """Put a prop so it faces `toward` (a seat toward its table, a TV or vending machine toward the room). Looks up
    the prop's own front (fronts.json); raises UnknownFront for props vanilla can't vouch for."""
    b.put(x, y, z, name, fronts.rot_facing(name, toward), tex)


def back_to(b, x, y, z, name, side, tex=0):
    """Put a prop with its back to `side` (toilets, sinks, cabinets, shelves, TVs, hangings), refusing open air
    there. `side` may be a pair of adjacent sides for corner pieces (couchModernCorner)."""
    for s in (side if isinstance(side, (tuple, list)) else (side,)):
        dx, dz = STEP[s]
        if b.is_air(x + dx, y, z + dz):
            raise ValueError(f"{name} at {(x, y, z)} would have open air behind it ({s})")
    b.put(x, y, z, name, fronts.rot_back_to(name, side), tex)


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
    b.lock(*door)
    b.put(*source, source_name, fronts.rot_back_to(source_name, back))
    b.trigger(*source, fires=(index,), unlock=True)
    b.trigger(*door, fired_by=(index,))

# ---- stairs and fire escapes ---------------------------------------------------------------------

def stair_flight(b, x, y, z, climb, steps, width=1, rail=None, name=STAIR, fill="concreteShapes:cube", tex=0, headroom=3):
    """Solid stairs: the first step at (x, y, z), `width` columns to the right of the climbing direction, filled under
    with `fill`. Clears headroom (through the slab it ends in). rail: "left"/"right" railed stairs (1x2x1) on that
    outer column; the top step stays plain so its rail doesn't poke through the floor. Returns the landing cell:
    the floor block there must be at the top step's height (a stair at y leads onto a block at y)."""
    dx, dz = STEP[climb]
    rx, rz = dz, -dx                                  # to the right when climbing
    rot = CLIMB_ROT[climb]
    for i in range(steps):
        for w in range(width):
            cx, cy, cz = x + dx * i + rx * w, y + i, z + dz * i + rz * w
            for h in range(1, headroom + 1):
                if cy + h <= y + steps - 1 and b.name(cx, cy + h, cz) != "air":
                    b.put(cx, cy + h, cz, "air")
            side = "left" if w == 0 else "right" if w == width - 1 else None
            if width == 1:
                side = rail
            railed = rail and side == rail and i < steps - 1
            b.put(cx, cy, cz, STAIR_RAIL[rail] if railed else name, rot, tex)
            for fy in range(y, cy):
                if b.is_air(cx, fy, cz):
                    b.put(cx, fy, cz, fill, 0, tex)
    return (x + dx * steps, y + steps - 1, z + dz * steps)


def thin_flight(b, x, y, z, climb, steps, broken=()):
    """Fire-escape stairs (rail on the right climbing, so climb with the open side on your right). Indices in
    `broken` are left out: a snapped-off foot makes a flight you can drop down but not climb. Returns the landing
    cell: a catwalk one above the top step's height."""
    dx, dz = STEP[climb]
    for i in range(steps):
        if i not in broken:
            b.put(x + dx * i, y + i, z + dz * i, THIN_STAIR, CLIMB_ROT[climb])
    return (x + dx * steps, y + steps, z + dz * steps)


def platform(b, x0, x1, z0, z1, y, open_edges=()):
    """Catwalk (plate at the bottom of its cell: you walk in the cell itself), railed on every outer edge except
    those listed in open_edges as (x, z, side) - where stairs arrive or leave, or the wall is. Uses the combined
    catwalk+rail pieces so no rail floats."""
    skip = set(open_edges)
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            edges = [s for s, on in (("west", x == x0), ("east", x == x1), ("south", z == z0), ("north", z == z1))
                     if on and (x, z, s) not in skip]
            if not edges:
                b.put(x, y, z, WALK)
            elif len(edges) == 1:
                b.put(x, y, z, WALK_RAIL, EDGE_ROT[edges[0]])
            else:
                pair = frozenset(edges[:2])
                b.put(x, y, z, WALK_CORNER, CORNER_ROT.get(pair, EDGE_ROT[edges[0]]))


# ---- damage set pieces ---------------------------------------------------------------------------

def scatter(b, rng, cells, y, n, names=FLOOR_RUBBLE):
    cells = [c for c in cells if free_floor(b, c[0], y, c[1])]
    rng.shuffle(cells)
    for x, z in cells[:n]:
        b.put(x, y, z, rng.choice(names), rng.randrange(4))


def broken_wall(b, rng, along, fixed, a0, a1, y0, h=2, wreck=HALF_WRECK, wall_suffix=":cube"):
    """Smash a ragged hole through a wall instead of a door: cells a0..a1 along it, y0..y0+h-1 open; cells round
    the hole become broken shapes, rubble lands on both sides. along "x": a wall running along x at z = fixed."""
    def cell(a, y):
        return (a, y, fixed) if along == "x" else (fixed, y, a)
    for a in range(a0, a1 + 1):
        for y in range(y0, y0 + h):
            b.put(*cell(a, y), "air")
    for a in range(a0 - 1, a1 + 2):
        for y in range(y0, y0 + h + 1):
            if a0 <= a <= a1 and y < y0 + h:
                continue
            c = cell(a, y)
            if b.name(*c).endswith(wall_suffix) and rng.random() < 0.8:
                b.put(*c, rng.choice(wreck), rng.randrange(4))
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
                b.put(x + dx, yy, z + dz, rng.choice(BRICK_WRECK), rng.randrange(4), wall_tex)
    ox, oz = STEP[outward]
    if free_floor(b, x - ox, y, z - oz):
        b.put(x - ox, y, z - oz, rng.choice(("glassBroken_01", "glassBroken_02")), rng.randrange(4))


def board_window(b, x, z, ys, rot, window_name):
    """Board up a window (keeps a detour honest: nobody steps out of it onto the fire escape)."""
    for y in ys:
        if b.name(x, y, z) == window_name:
            b.put(x, y, z, "woodShapes:windowBoarded", rot)


# ---- dressing ------------------------------------------------------------------------------------

def dress_room(b, rng, x0, x1, z0, z1, y, floor_rate=0.05, wall_every=5, clock_share=0.12):
    """Junk on the floor (garbage, papers, rubbish decals, blood, small rubble) and hangings at eye height on bare
    wall. Defaults land near vanilla tier 2-4 medians (4.6 debris and 5.6 wall decor per 100 floor cells) once
    set-piece rubble is counted; check with `7dtd-kit poi design`."""
    cells = [(x, z) for x in range(x0, x1 + 1) for z in range(z0, z1 + 1) if free_floor(b, x, y, z) and not by_door(b, x, y, z)]
    rng.shuffle(cells)
    for x, z in cells[:max(2, round(len(cells) * floor_rate))]:
        b.put(x, y, z, rng.choice(FLOOR_JUNK), rng.randrange(4))
    spots, used = [], set()
    hy = y + 1
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            if not (b.is_air(x, hy, z) and b.is_air(x, hy + 1, z)) or by_door(b, x, y, z):
                continue
            for side, (dx, dz) in STEP.items():
                if solid(b, x + dx, hy, z + dz) and solid(b, x + dx, hy + 1, z + dz) and "window" not in b.name(x + dx, hy, z + dz):
                    spots.append((x, z, side))
    rng.shuffle(spots)
    for x, z, side in spots[:max(1, len(spots) // wall_every)]:
        if any(abs(x - ux) + abs(z - uz) < 3 for ux, uz in used):
            continue
        try:
            n = rng.choice(CLOCKS) if rng.random() < clock_share else rng.choice(WALL_HANG)
            b.put(x, hy, z, n, fronts.rot_back_to(n, side))
            used.add((x, z))
        except ValueError:
            pass                                          # a 2-wide hanging that doesn't fit here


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
    if n == "air" or cls == "Sleeper" or cls == "Light" or "RailOnly" in n or n.startswith(WALK_THROUGH):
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
    return "block"


def walk(b, start, traps="fall", off_limits=None, gates=None, closed=()):
    """Every cell a player can reach on foot from `start` (feet cell): steps up one, drops any height, ladders,
    doors open, catwalks. traps "fall" (a false floor gives way under you) or "avoid" (nobody steps on one).
    off_limits(cell) -> True for cells the walker may not enter. gates {door parent cell: source cell}: that door
    stays shut until the walker stands within GATE_REACH of its key rack / switch. closed: door parent cells that
    never open (locked with no key: the player would have to break them). Returns {cell: previous cell}."""
    gates = dict(gates or {})
    shut = set(closed) | set(gates)
    while True:
        seen = _walk(b, start, traps, off_limits, _door_cells(b, shut))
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
        if kind(b, *c) in ("block", "floor", "door"):
            return False
    return True


def _walk(b, start, traps, off_limits, shut):
    K = {}

    def k(x, y, z):
        c = (x, y, z)
        if c not in K:
            K[c] = kind(b, x, y, z)
        return K[c]

    def passable(x, y, z):
        return k(x, y, z) in ("free", "door", "ladder", "catwalk") and (x, y, z) not in shut

    def can_stand(x, y, z):
        return passable(x, y, z) and passable(x, y + 1, z) and (k(x, y - 1, z) in ("floor", "trap", "block", "ladder")
                                                               or k(x, y, z) in ("ladder", "catwalk"))
    seen = {start: None}
    q = deque([start])
    while q:
        c = q.popleft()
        x, y, z = c
        nexts = []
        for dx, dz in STEP.values():
            for dy in (0, 1):
                nxt = (x + dx, y + dy, z + dz)
                if dy == 1 and not passable(x, y + 2, z):
                    continue
                if b.inb(*nxt) and can_stand(*nxt):
                    nexts.append(nxt)
            nx, nz = x + dx, z + dz
            if b.inb(nx, y, nz) and passable(nx, y, nz) and passable(nx, y + 1, nz) and not can_stand(nx, y, nz):
                fy = y
                while fy > 0 and passable(nx, fy - 1, nz) and k(nx, fy - 1, nz) != "ladder" and k(nx, fy, nz) != "catwalk":
                    fy -= 1
                if can_stand(nx, fy, nz):
                    nexts.append((nx, fy, nz))
            if traps == "fall" and b.inb(nx, y - 1, nz) and k(nx, y - 1, nz) == "trap" and passable(nx, y, nz):
                fy = y - 1
                while fy > 0 and (passable(nx, fy - 1, nz) or k(nx, fy - 1, nz) == "trap"):
                    fy -= 1
                nexts.append((nx, fy, nz))
        if k(x, y, z) == "ladder" or k(x, y - 1, z) == "ladder":
            for dy in (1, -1):
                nxt = (x, y + dy, z)
                if b.inb(*nxt) and passable(*nxt) and passable(x, y + dy + 1, z):
                    nexts.append(nxt)
        if traps == "avoid":
            nexts = [n for n in nexts if k(n[0], n[1] - 1, n[2]) != "trap"]
        if off_limits:
            nexts = [n for n in nexts if not off_limits(n)]
        for nxt in nexts:
            if nxt not in seen:
                seen[nxt] = c
                q.append(nxt)
    return seen
