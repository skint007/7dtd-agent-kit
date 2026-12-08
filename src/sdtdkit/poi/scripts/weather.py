"""Wears a prefab's walls down a little, so a base doesn't look freshly built.

Usage: python3 -I weather.py <source prefab base path> <output prefab base path> [--amount 1.0] [--seed N] [--no-cracks]
Run it after the base script and the remove_* scripts, before unlock_doors.py.

What it does, the way the game's own run-down POIs are made:
  patches   clusters of wall faces repainted as what is under the finish: broken concrete, raw stained
            concrete, old brick; rust on steel. Flat walls wear face by face; the shaped pieces a wall
            is trimmed or clad with (ramps, wedges, half blocks, plates, pillars) wear a whole piece at
            a time
  chips     at the edge of a patch, and here and there on clean wall, the cube is swapped for a
            cubeTrimDestroyed one: still a full cube with full hit points, but that one face shows a
            ragged-edged piece of the patch instead of a square of it
  crumbles  where a masonry wall is two blocks thick, a few outer cubes inside a broken-concrete patch
            become concreteDestroyed05/06 (the front broken away); the cube behind keeps the wall shut
  rubble    a small rubble pile on the ground at the foot of some of those patches
  cracks    some of the patched cubes are saved part-damaged, which the game draws as cracks

What it never does: open a hole (every chip is a whole cube, every crumble has a whole cube behind it),
touch a floor, roof, door, railing or anything that isn't a plain wall cube, or put anything on a built
floor (rubble goes on terrain only, away from doors and never in a one-wide lane).

The same prefab always wears the same way: the dice are seeded from its name.
"""
import os
import random
import re
import sys
import xml.etree.ElementTree as ET
import zlib
from collections import Counter

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run with python3 -I
from poi_edit import Edit, rotate
from gamedata import GAME

args = [a for a in sys.argv[1:] if not a.startswith("--")]
SRC, OUT = args[0], args[1]


def option(name, default):
    return type(default)(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


AMOUNT = option("--amount", 1.0)
CRACKS = "--no-cracks" not in sys.argv

# ---- how much (at --amount 1) ----
COVER_OUT, COVER_IN = 0.12, 0.025       # share of outside / inside wall faces that end up in a patch
LONE_CHIPS_OUT, LONE_CHIPS_IN = 0.018, 0.004
EDGE_CHIP = 0.5                         # chance that a face on a patch's edge becomes a chip
CRUMBLE = 0.15                          # chance per face that can crumble
RUBBLE = 0.5                            # chance per patch that reaches the ground
CRACKED = 0.2                           # share of patched cubes saved damaged
CRACK_RANGE = (0.12, 0.42)              # of the block's hit points

# ---- paints (painting.xml ids) ----
BROKEN, RAW, BARE, OLD_BRICK, TAN, RUST, BARE_METAL, PLATE = 182, 76, 2, 84, 45, 15, 144, 87
GREY = {2, 6, 76, 91, 94, 98, 99, 151, 161, 162, 89, 68}            # concrete, block, plaster, whitewash
COLOURED = {139, 152, 153, 155, 156, 158, 159, 160, 166, 88}          # painted concrete
ADOBE = {45, 46, 48, 49}
BRICK = {1, 64, 65, 96, 100, 150}
METAL_OK = {112, 4, 54, 140, 87, 52, 90, 144, 57, 110, 111, 18, 123, 133, 136, 137, 183, 2, 139, 151, 152, 153, 161, 162}
MASONRY_BASES = ("concreteShapes", "cobblestoneShapes", "brickShapes", "flagstoneShapes", "stoneShapes")
METAL_BASES = ("steelShapes", "corrugatedMetalShapes", "ironShapes", "scrapIronShapes")
# What a patch can be, by what the face is now: (paint, weight, largest size or None).
PALETTE = {
    "concrete": ((BROKEN, 5, None), (RAW, 4, None), (OLD_BRICK, 1, 3)),
    "painted": ((BARE, 4, None), (BROKEN, 4, None), (RAW, 2, None)),
    "adobe": ((TAN, 3, None), (BROKEN, 3, None), (OLD_BRICK, 3, 6)),
    "brick": ((OLD_BRICK, 5, None), (BROKEN, 3, None)),
    "metal": ((RUST, 8, None), (PLATE, 1, 3)),
}
CHIP_PAINT = {"concrete": BROKEN, "painted": BROKEN, "adobe": OLD_BRICK, "brick": BROKEN, "metal": RUST}

# cubeTrimDestroyedNN: a cube whose north face carries a ragged piece textured as its BOTTOM face.
# Measured from the models: share of the north face it covers, then how much of the face's bottom,
# top, west and east edge it touches, then how far it wraps onto the west face.
CHIPS = {
    "cubeTrimDestroyed01": (0.92, 0.96, 0.96, 0.36, 1.00, 0.00),
    "cubeTrimDestroyed02": (0.50, 0.54, 0.53, 1.00, 0.00, 0.00),
    "cubeTrimDestroyed03": (0.25, 0.49, 0.03, 0.89, 0.00, 0.25),
    "cubeTrimDestroyed04": (0.61, 0.92, 0.08, 0.96, 0.06, 0.00),
    "cubeTrimDestroyed05": (0.44, 0.24, 0.18, 0.99, 0.00, 0.00),
    "cubeTrimDestroyed06": (0.64, 0.11, 0.31, 0.21, 0.28, 0.00),
    "cubeTrimDestroyed07": (0.43, 0.22, 0.18, 0.99, 0.00, 0.44),
    "cubeTrimDestroyed08": (0.50, 0.54, 0.53, 1.00, 0.00, 0.49),
    "cubeTrimDestroyed09": (0.61, 0.92, 0.08, 0.96, 0.06, 0.61),
    "cubeTrimDestroyed10": (0.17, 0.49, 0.00, 0.47, 0.00, 0.17),
}
CRUMBLES = ("concreteDestroyed05", "concreteDestroyed06")
# Shaped blocks that are part of a wall's bulk or its cladding. Not floors' fittings, rails, stairs, poles.
PIECE = re.compile(r"(cube|ramp|wedge|pyramid|gable|cornerRound|3mTunnel|arch|pillar100|pillar50|halfPillar|halfBlockPole|quarterCenteredWall"
                   r"|plate|sphere|arrowSlit|poleQuarterCenteredPlate|polePlate)(?!.*(Destroyed|Broken|Baseboard|Hole))")
PILES = {BROKEN: "rubblePileConcreteSmall", OLD_BRICK: "rubblePileBricksSmall"}

FACES = [(0, 1, 0), (0, -1, 0), (0, 0, 1), (-1, 0, 0), (0, 0, -1), (1, 0, 0)]       # T B N W S E, as paint bytes
TOP, BOTTOM, NORTH, WEST, SOUTH, EAST = range(6)
SIDES = (NORTH, WEST, SOUTH, EAST)
# rotation -> {world direction: the block's own face that points there}
LOCAL = [{rotate(d, r): f for f, d in enumerate(FACES)} for r in range(24)]
# (world direction of the north face, of the bottom face) -> rotation
TURN = {(rotate(FACES[NORTH], r), rotate(FACES[BOTTOM], r)): r for r in range(24)}

e = Edit(SRC)
p = e.prefab
game = e.game
dice = random.Random(zlib.crc32(os.path.basename(SRC).encode()) ^ option("--seed", 0))
rnd = dice.random          # only random() is used, so a Python upgrade can't change the result


def pick(items):
    return items[int(rnd() * len(items))]


def weighted(pairs):
    total = sum(w for _item, w in pairs)
    at = rnd() * total
    for item, w in pairs:
        at -= w
        if at < 0:
            return item
    return pairs[-1][0]


paint_for_texture = {}
for paint in ET.parse(f"{GAME}/Data/Config/painting.xml").getroot().iter("paint"):
    for prop in paint.findall("property"):
        if prop.get("name") == "TextureId":
            paint_for_texture.setdefault(int(prop.get("value")), int(paint.get("id")))
max_damage = {m.get("id"): int(q.get("value")) for m in ET.parse(f"{GAME}/Data/Config/materials.xml").getroot().iter("material")
              for q in m.findall("property") if q.get("name") == "MaxDamage"}

# ---- what is where ----
kind = {}           # block id -> "masonry" / "metal" for plain cubes of those, "ground", "solid" (other cubes), None
default_paint = {}
for bid, name in e.names.items():
    base, _, shape = name.partition(":")
    if name.startswith("terr"):
        kind[bid] = "ground"
    elif shape == "cube":
        kind[bid] = "masonry" if base in MASONRY_BASES else "metal" if base in METAL_BASES else "solid"
        default_paint[bid] = paint_for_texture.get(int(game.props(name).get("Texture", "0").split(",")[0]), 0)
    elif PIECE.match(shape) and base in MASONRY_BASES + METAL_BASES and game.props(name).get("Texture", "").isdigit():
        kind[bid] = "piece of masonry" if base in MASONRY_BASES else "piece of metal"
        default_paint[bid] = paint_for_texture.get(int(game.props(name)["Texture"]), 0)
    else:
        kind[bid] = None
types = p.types
doors = [(int(x), int(y), int(z)) for bid, name in e.names.items() if "door" in name.lower() and "Trim" not in name
         for z, y, x in np.argwhere(types == bid)]
# Cells a multi-block fills in when the game loads the prefab: empty in the file, taken in the game.
taken = set()
for z, y, x in np.argwhere(p.blocks != 0):
    x, y, z = int(x), int(y), int(z)
    dim = game.multidim(e.names[int(types[z, y, x])])
    if not dim:
        continue
    for cell in e.child_cells(x, y, z):
        if cell is None:            # turned 45 degrees: everything it could reach
            reach = max(dim) - 1
            taken.update((x + i, y + j, z + k) for i in range(-reach, reach + 1) for j in range(0, dim[1]) for k in range(-reach, reach + 1))
        else:
            taken.add(cell)


def inside(x, y, z):
    return 0 <= x < p.sx and 0 <= y < p.sy and 0 <= z < p.sz


def kind_at(x, y, z):
    return kind[int(types[z, y, x])] if inside(x, y, z) else None


def is_open(x, y, z):
    """Nothing there, in the file or in the game. Beyond the prefab's edge counts as open."""
    return not inside(x, y, z) or (types[z, y, x] == 0 and (x, y, z) not in taken)


def is_wall(x, y, z):
    return kind_at(x, y, z) in ("masonry", "metal", "solid", "ground")


def step(cell, d):
    return (cell[0] + d[0], cell[1] + d[1], cell[2] + d[2])


def paint_of(cell, world):
    """The paint id showing on that side of the cube at cell (its own texture counts as a paint)."""
    x, y, z = cell
    face = LOCAL[p.rot(x, y, z)][world]
    return (int(p.textures[z, y, x]) >> 8 * face) & 0xFF or default_paint[int(types[z, y, x])]


def set_paint(cell, world, paint):
    x, y, z = cell
    face = LOCAL[p.rot(x, y, z)][world]
    p.textures[z, y, x] = (int(p.textures[z, y, x]) & ~(0xFF << 8 * face)) | (paint << 8 * face)


# ---- the wall faces that can wear ----
def group_for(k, now):
    if k == "metal":
        return "metal" if now in METAL_OK else None
    return "concrete" if now in GREY else "painted" if now in COLOURED else "adobe" if now in ADOBE else "brick" if now in BRICK else None


class Face:
    __slots__ = ("cell", "side", "group", "outside", "weight", "patch")


faces = {}
skipped = Counter()
for z, y, x in np.argwhere(types != 0):
    x, y, z = int(x), int(y), int(z)
    k = kind_at(x, y, z)
    if k not in ("masonry", "metal") or p.rot(x, y, z) >= 24:
        continue
    for side in SIDES:
        d = FACES[side]
        n = step((x, y, z), d)
        if not is_open(*n):
            continue
        now = paint_of((x, y, z), d)
        group = group_for(k, now)
        if group is None:
            skipped[now] += 1
            continue
        f = Face()
        f.cell, f.side, f.group, f.patch = (x, y, z), side, group, None
        f.outside = e.inside is None or not inside(*n) or not e.inside[n[2], n[1], n[0]]
        # Wear gathers near the ground, along the top of a wall and at its corners.
        low = any(is_wall(n[0], n[1] - j, n[2]) for j in (1, 2))
        crest = not is_wall(x, y + 1, z)
        side_step = (d[2], 0, d[0])
        corner = not is_wall(x + side_step[0], y, z + side_step[2]) or not is_wall(x - side_step[0], y, z - side_step[2])
        f.weight = 1 + 2 * low + 1.5 * crest + corner
        faces[(x, y, z, side)] = f


# Shaped pieces wear whole: one "face" per block, side None.
for z, y, x in np.argwhere(types != 0):
    x, y, z = int(x), int(y), int(z)
    k = kind_at(x, y, z)
    if k not in ("piece of masonry", "piece of metal"):
        continue
    raw = int(p.textures[z, y, x])
    open_sides = [n for n in (step((x, y, z), FACES[side]) for side in SIDES) if is_open(*n)]
    if not open_sides:
        continue
    # Every side of it must wear a wall finish; the commonest decides what shows through.
    groups, odd = Counter(), None
    for i in range(6):
        now = (raw >> 8 * i) & 0xFF or default_paint[int(types[z, y, x])]
        group = group_for(k.rpartition(" ")[2], now)
        groups[group] += 1
        if group is None:
            odd = now
    if odd is not None:
        skipped[odd] += 1
        continue
    group = sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    f = Face()
    f.cell, f.side, f.group, f.patch = (x, y, z), None, group, None
    f.outside = e.inside is None or any(not inside(*n) or not e.inside[n[2], n[1], n[0]] for n in open_sides)
    f.weight = 1 + 2 * any(is_wall(n[0], n[1] - j, n[2]) for n in open_sides[:1] for j in (1, 2)) + 1.5 * is_open(x, y + 1, z)
    faces[(x, y, z, -1)] = f


def around(f):
    """The faces beside this one in the same wall plane: up, down and to either side."""
    x, y, z = f.cell
    if f.side is None:              # a shaped piece: the pieces touching it
        for dx, dy, dz in FACES:
            other = faces.get((x + dx, y + dy, z + dz, -1))
            if other is not None:
                yield (dx, dy, dz), other
        return
    d = FACES[f.side]
    for dx, dy, dz in ((0, 1, 0), (0, -1, 0), (d[2], 0, d[0]), (-d[2], 0, -d[0])):
        other = faces.get((x + dx, y + dy, z + dz, f.side))
        if other is not None:
            yield (dx, dy, dz), other


# ---- patches ----
patches = []        # [paint, [faces]]


def grow(seed, size):
    blob, edge = [seed], {}
    seed.patch = True
    while len(blob) < size:
        for _dir, o in around(blob[-1]):
            if o.patch is None and o.group == seed.group and o.outside == seed.outside:
                edge[o.cell + (-1 if o.side is None else o.side,)] = o
        if not edge:
            break
        # Prefer faces touching more of the blob: a lump, not a string.
        options = sorted(edge.items())
        chosen = weighted([(key, sum(1 for _d, q in around(o) if q.patch is True) ** 2) for key, o in options])
        nxt = edge.pop(chosen)
        nxt.patch = True
        blob.append(nxt)
    return blob


for outside, cover in ((True, COVER_OUT), (False, COVER_IN)):
    pool = sorted((key for key, f in faces.items() if f.outside == outside), key=lambda k: (k[1], k[0], k[2], k[3]))
    want, done = cover * AMOUNT * len(pool), 0
    while done < want and pool:
        seed = faces[weighted([(key, faces[key].weight) for key in pool])] if len(pool) < 4000 else None
        if seed is None:                    # big prefab: rejection sampling instead of a full pass each time
            while True:
                seed = faces[pick(pool)]
                if rnd() * 5.5 < seed.weight:
                    break
        if seed.patch is not None:
            pool = [key for key in pool if faces[key].patch is None]
            continue
        now = None if seed.side is None else paint_of(seed.cell, FACES[seed.side])
        paint, _w, limit = weighted([(option_, option_[1]) for option_ in PALETTE[seed.group] if option_[0] != now])
        if seed.side is None:
            size = weighted([(1 + int(rnd() * 2), 50), (3 + int(rnd() * 3), 40), (6 + int(rnd() * 4), 10)])
        else:
            size = weighted([(1 + int(rnd() * 3), 35), (4 + int(rnd() * 5), 45), (9 + int(rnd() * 8), 20)])
        blob = grow(seed, min(size, limit or size))
        for f in blob:
            f.patch = len(patches)
        patches.append([paint, blob])
        done += len(blob)

# ---- apply: paint, chips on the edges, a brick showing inside broken concrete ----
stats = Counter()
swapped = {}        # cell -> what it became


def base_of(cell):
    return e.names[int(types[cell[2], cell[1], cell[0]])].partition(":")[0]


def world_paints(cell):
    x, y, z = cell
    raw, rot = int(p.textures[z, y, x]), p.rot(x, y, z)
    return {d: (raw >> 8 * LOCAL[rot][d]) & 0xFF for d in FACES}


def swap(cell, name, rot, paints):
    """Replaces the cube at cell, keeping what each side of it showed. paints: world direction -> paint."""
    raw = 0
    for d, paint in paints.items():
        raw |= paint << 8 * LOCAL[rot][d]
    assert kind_at(*cell) in ("masonry", "metal") and cell not in swapped, cell
    e.put(*cell, name, rot, raw)
    swapped[cell] = name


def chip(f, paint, clean_sides, big):
    """Turns the face's cube into a chipped one. clean_sides: in-plane directions where the wall beside
    is unpatched (the chip should not reach those edges). Returns False when no fit exists."""
    if f.cell in swapped or f.cell in taken:
        return False
    out = FACES[f.side]
    best = None
    for down in ((0, -1, 0), (0, 1, 0), (out[2], 0, out[0]), (-out[2], 0, -out[0])):
        # The chip's texture is the block's bottom face: that face must be buried.
        if (out, down) not in TURN or not is_wall(*step(f.cell, down)):
            continue
        rot = TURN[(out, down)]
        west = rotate(FACES[WEST], rot)
        edges = {down: 1, tuple(-c for c in down): 2, west: 3, tuple(-c for c in west): 4}
        for name, shape in sorted(CHIPS.items()):
            touching_clean = sum(shape[edges[d]] for d in clean_sides)
            touching_patch = sum(shape[i] for d, i in edges.items() if d not in clean_sides)
            if big:
                score = touching_patch - 2.5 * touching_clean + shape[0]
            else:
                score = -abs(shape[0] - 0.35) * 2
            # A chip that wraps round the west side reads as a knocked-off corner where that side is open.
            if shape[5] and not is_wall(*step(f.cell, west)):
                score += 0.6
            score += rnd() * 0.8
            if best is None or score > best[0]:
                best = (score, name, rot)
    if best is None:
        return False
    _score, name, rot = best
    paints = world_paints(f.cell)
    paints[rotate(FACES[BOTTOM], rot)] = paint
    swap(f.cell, f"{base_of(f.cell)}:{name}", rot, paints)
    stats["chips"] += 1
    return True


for paint, blob in patches:
    if blob[0].side is None:
        for f in blob:
            x, y, z = f.cell
            p.textures[z, y, x] = sum(paint << 8 * i for i in range(6))
            stats["pieces painted"] += 1
        continue
    whole = []
    for f in blob:
        clean = [d for d, o in around(f) if o.patch is None]
        if clean and rnd() < EDGE_CHIP and chip(f, paint, clean, True):
            continue
        whole.append(f)
    for f in whole:
        if f.cell in swapped:
            continue                # its cube is already a chip showing on another side
        set_paint(f.cell, FACES[f.side], paint)
        stats["faces painted"] += 1
    if paint == BROKEN and len(blob) >= 6 and blob[0].group != "brick" and rnd() < 0.4:
        inner = [f for f in whole if f.cell not in swapped and all(o.patch is not None for _d, o in around(f))] or whole
        if inner:
            first = pick(inner)
            for f in [first] + [o for _d, o in around(first) if o in whole and o.cell not in swapped][:int(rnd() * 2)]:
                set_paint(f.cell, FACES[f.side], OLD_BRICK)
                stats["brick showing"] += 1

# ---- lone chips on clean wall ----
for outside, share in ((True, LONE_CHIPS_OUT), (False, LONE_CHIPS_IN)):
    pool = sorted(key for key, f in faces.items() if f.outside == outside and f.patch is None and f.side is not None)
    for _ in range(int(share * AMOUNT * len(pool))):
        f = faces[pick(pool)]
        if f.patch is None and chip(f, CHIP_PAINT[f.group], [d for d, _o in around(f)], False):
            f.patch = -1
            stats["chips (of them on clean wall)"] += 1


# ---- crumbles: only with a whole cube behind, above and below, and nothing fixed to it ----
def near_door(cell, reach):
    return any(abs(cell[0] - x) <= reach and abs(cell[1] - y) <= 2 and abs(cell[2] - z) <= reach for x, y, z in doors)


def plain(cell):
    """A wall cube or open air: nothing hangs off it."""
    return is_wall(*cell) or is_open(*cell)


crumbled = []
for paint, blob in patches:
    if paint != BROKEN or blob[0].side is None:
        continue
    for f in blob:
        out = FACES[f.side]
        back = step(f.cell, tuple(-c for c in out))
        x, y, z = f.cell
        if (f.group == "metal" or not f.outside or f.cell in swapped or f.cell in taken or kind_at(*back) != "masonry" or back in swapped
                or kind_at(x, y + 1, z) not in ("masonry", "solid") or not is_wall(x, y - 1, z)
                or not all(plain(step(f.cell, d)) for d in FACES) or near_door(f.cell, 1) or rnd() >= CRUMBLE):
            continue
        base = base_of(f.cell)
        swap(f.cell, f"{base}:{pick(CRUMBLES)}", TURN[(out, (0, -1, 0))], {d: BROKEN for d in FACES})
        set_paint(back, out, BROKEN)            # the cube behind now shows
        crumbled.append(f)
        stats["crumbles"] += 1

# ---- rubble at the foot of broken patches ----
piles = []
for paint, blob in patches:
    if paint not in PILES or not blob[0].outside or blob[0].side is None or rnd() >= RUBBLE * AMOUNT:
        continue
    spots = []
    for f in blob:
        out = FACES[f.side]
        spot = step(f.cell, out)
        beyond, left, right = step(spot, out), step(spot, (out[2], 0, out[0])), step(spot, (-out[2], 0, -out[0]))
        if (inside(*spot) and is_open(*spot) and kind_at(spot[0], spot[1] - 1, spot[2]) == "ground"
                and all(is_open(*c) for c in (beyond, left, right)) and not near_door(spot, 3)
                and not any(abs(spot[0] - q[0]) + abs(spot[2] - q[2]) < 4 and spot[1] == q[1] for q in piles)):
            spots.append(spot)
    if spots:
        x, y, z = pick(sorted(spots))
        density = int(p.density[z, y, x])
        e.put(x, y, z, PILES[paint], int(rnd() * 4))
        p.density[z, y, x] = density            # the ground's shape under it stays as the author left it
        piles.append((x, y, z))
        stats["rubble piles"] += 1

# ---- cracks ----
if CRACKS:
    cells = sorted({f.cell for _paint, blob in patches for f in blob} - {f.cell for f in crumbled})
    for x, y, z in cells:
        if rnd() < CRACKED and p.damage[z, y, x] == 0:
            hp = max_damage.get(game.props(e.names[int(types[z, y, x])]).get("Material"))
            if hp:
                low, high = CRACK_RANGE
                p.damage[z, y, x] = min(65535, int(hp * (low + rnd() * (high - low))))
                stats["cracked"] += 1

# ---- report ----
n_out, n_in = sum(f.outside for f in faces.values()), sum(not f.outside for f in faces.values())
print(f"{n_out} outside and {n_in} inside wall faces can wear; {len(patches)} patches cover {sum(len(b) for _p, b in patches)}")
names = {BROKEN: "broken concrete", RAW: "raw concrete", BARE: "bare concrete", OLD_BRICK: "old brick", TAN: "stained tan", RUST: "rust", BARE_METAL: "bare metal", PLATE: "plate"}
by_paint = Counter()
for paint, blob in patches:
    by_paint[names[paint]] += len(blob)
print("  patch faces:", ", ".join(f"{n} {k}" for k, n in by_paint.most_common()))
print("  " + ", ".join(f"{n} {k}" for k, n in sorted(stats.items())))
if skipped:
    print("  left alone (not a wall finish):", ", ".join(f"{n} faces of paint {k}" for k, n in skipped.most_common(6)))

# ---- checks ----
for cell, name in swapped.items():
    old, new = e.changes[cell]
    assert old.endswith(":cube") and new.partition(":")[0] == old.partition(":")[0], (cell, old, new)
    if "cubeTrimDestroyed" in name:
        assert game.props(name).get("Path") == "solid" and "MaterialHitpointMultiplier" not in game._props(game.shapes, name.partition(":")[2])
    else:
        out = rotate(FACES[NORTH], p.rot(*cell))
        assert e.name_at(*step(cell, tuple(-c for c in out))).endswith(":cube"), f"crumble at {cell} has no whole cube behind it"
for x, y, z in piles:
    assert e.changes[(x, y, z)][0] == "air" and e.name_at(x, y - 1, z).startswith("terr")
assert set(e.changes) == set(swapped) | set(piles)
e.drop_overwritten_index_entries()
e.check(hanging_ok=lambda x, y, z, name: (x, y, z) in swapped)
# Swaps stay in the cell of the cube they replace and rubble only goes where no multi-block can reach
# (`taken`), so the check's warning about multi-blocks turned 45 degrees does not apply.
e.problems = [line for line in e.problems if not line.startswith("diagonal multi-block")]
for line in e.problems:
    print("PROBLEM:", line)
if e.problems:
    sys.exit(1)
e.save(OUT)
print("wrote", OUT + ".tts")
