"""Takes the traps out of a prefab, for POIs used as faction bases.

Usage: python3 -I remove_traps.py <source prefab base path> <output prefab base path>

What counts as a trap is the game's own list: blocks its editor files under "traps" (FilterTags
SC_traps). What happens to each:

  mines, spike traps            removed
  fake doors, loose plates      (a sheet or plate that breaks or gives way) swapped for the ordinary
                                block of the same shape, turned the same way and painted the same
  covers over a pitfall         where the floor around is not built from that same shape, the hole is
                                filled with solid floor copied from the floor beside it instead
  barbed wire                   left in place and reported: it is a base's own defence, on the outside
  motion sensors and the like   left in place and reported: they only switch things, and nothing here
                                is a powered trap for them to switch

Stops without writing anything if the prefab holds a trap this has no rule for.
"""
import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run with python3 -I
from poi_edit import Edit
from gamedata import GAME

SRC, OUT = sys.argv[1], sys.argv[2]
SIDES = ((1, 0), (-1, 0), (0, 1), (0, -1))
SHAPE_SET = {"Mconcrete": "concreteShapes", "Mwood_weak": "woodShapes", "Mwood_regular": "woodShapes", "Mmetal_weak": "corrugatedMetalShapes"}

e = Edit(SRC)
p = e.prefab
paint_for_texture = {}
for paint in ET.parse(f"{GAME}/Data/Config/painting.xml").getroot().iter("paint"):
    for prop in paint.findall("property"):
        if prop.get("name") == "TextureId":
            paint_for_texture.setdefault(int(prop.get("value")), int(paint.get("id")))
shape_for_model = {}
for shape in e.game.shapes:
    model = e.game._props(e.game.shapes, shape).get("Model")
    if model:
        shape_for_model.setdefault(model.lower(), shape)


def cells_of(name):
    bid = e.ids[name]
    return [(int(x), int(y), int(z)) for z, y, x in np.argwhere(p.types == bid)]


def footprint(x, y, z):
    return [(x, y, z)] + e.child_cells(x, y, z)


def solid(x, y, z):
    return e.name_at(x, y, z).endswith(":cube")


def twin(name):
    """The ordinary block with this trap's shape, or None."""
    pr = props[name]
    shape, family = shape_for_model.get(pr.get("Model", "").lower()), SHAPE_SET.get(pr.get("Material"))
    block = f"{family}:{shape}" if shape and family else None
    return block if block and e.game.exists(block) and e.game.multidim(block) == e.game.multidim(name) else None


used = sorted({e.names[int(t)] for t in set(p.types.reshape(-1).tolist())} - {"air"})
props = {n: e.game.props(n) for n in used}
traps = [n for n in used if "SC_traps" in props[n].get("FilterTags", "") or props[n].get("Class") in ("Mine", "TrapDoor")]
wire = [n for n in traps if n.startswith(("barbed", "motionsensor", "pressureplate", "tripwire"))]
explosive = [n for n in traps if props[n].get("Class") == "Mine" or "Spikes" in n]
swaps = {n: twin(n) for n in traps if n not in wire + explosive and twin(n)}
covers = [n for n in traps if n not in wire + explosive and props[n].get("Class") == "TrapDoor"]
unknown = [n for n in traps if n not in wire + explosive + covers and n not in swaps]
if unknown:
    sys.exit(f"traps this script has no rule for: {unknown}")
handled = explosive + sorted(set(swaps) | set(covers))
# Every cell those take up now, hidden halves of multi-blocks included. Nothing else is written.
taken = {c for name in handled for cell in cells_of(name) for c in footprint(*cell)}

for name in wire:
    print(f"left in place: {len(cells_of(name))} x {name}")

# ---- mines and spikes ----
for name in explosive:
    found = cells_of(name)
    for x, y, z in found:
        e.put(x, y, z, "air")
    print(f"removed {len(found)} x {name}")

# ---- fake doors and loose plates: the same shape, without the trap ----
pit_covers = {}
for name, block in swaps.items():
    textures = [int(t) for t in props[name]["Texture"].split(",")]
    found = cells_of(name)
    if props[name].get("Class") == "TrapDoor":
        # A cover over a drop is only swapped where the floor beside it is built from that same shape
        # (a floor of plates); anywhere else it hides a hole in a solid floor, which gets filled below.
        shape = block.split(":")[1]
        beside = lambda c: any(e.name_at(c[0] + dx, c[1], c[2] + dz).endswith(":" + shape) for dx, dz in SIDES)
        plate_floor, grew = {c for c in found if e.name_at(c[0], c[1] - 1, c[2]) != "air" or beside(c)}, True
        while grew:
            more = {c for c in found if c not in plate_floor and any((c[0] + dx, c[1], c[2] + dz) in plate_floor for dx, dz in SIDES)}
            plate_floor |= more
            grew = bool(more)
        # What is left hides a hole only if it is set into a solid floor; a loose board hanging somewhere
        # else (across a window, say) is just swapped too.
        rest = [c for c in found if c not in plate_floor]
        in_floor, grew = {c for c in rest if any(solid(c[0] + dx, c[1], c[2] + dz) for dx, dz in SIDES)}, True
        while grew:
            more = {c for c in rest if c not in in_floor and any((c[0] + dx, c[1], c[2] + dz) in in_floor for dx, dz in SIDES)}
            in_floor |= more
            grew = bool(more)
        pit_covers[name] = sorted(in_floor)
        found = sorted(set(found) - in_floor)
    over_a_drop = 0
    for x, y, z in found:
        # Keep the look: its own paint, and the trap's own textures where it had none.
        paint = int(p.textures[z, y, x])
        for face in range(6):
            texture = textures[face] if len(textures) > 1 else textures[0]
            if not (paint >> 8 * face) & 0xFF and texture in paint_for_texture:
                paint |= paint_for_texture[texture] << 8 * face
        over_a_drop += props[name].get("Class") == "TrapDoor" and e.name_at(x, y - 1, z) == "air"
        e.put(x, y, z, block, p.rot(x, y, z), paint)
    note = f" ({over_a_drop} of them with nothing under them)" if over_a_drop else ""
    if found:
        print(f"swapped {len(found)} x {name} for {block}{note}")

# ---- loose covers with no ordinary twin: fill the hole ----
pit_cells = []
for name in covers:
    for x, y, z in pit_covers.get(name, cells_of(name)):
        area = footprint(x, y, z)
        assert all(e.name_at(cx, cy - 1, cz) == "air" for cx, cy, cz in area), f"{name} at {(x, y, z)} is not over a hole"
        pit_cells += area
todo, pits = set(pit_cells), []
while todo:
    group, stack = set(), [todo.pop()]
    while stack:
        c = stack.pop()
        group.add(c)
        for dx, dz in SIDES:
            n = (c[0] + dx, c[1], c[2] + dz)
            if n in todo:
                todo.remove(n)
                stack.append(n)
    pits.append(group)
for group in sorted(pits, key=min):
    around = Counter()
    for x, y, z in group:
        for dx, dz in SIDES:
            n = (x + dx, y, z + dz)
            if n not in group and solid(*n):
                # Top and bottom paint only: the sides end up buried.
                around[(e.name_at(*n), p.rot(*n), int(p.textures[n[2], n[1], n[0]]) & 0xFFFF)] += 1
    assert around, f"the pitfall at {min(group)} has no solid floor beside it to copy"
    (floor, rot, paint), _ = sorted(around.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    for x, y, z in group:
        e.put(x, y, z, floor, rot, paint)
    xs, zs = [c[0] for c in group], [c[2] for c in group]
    drop = next(d for d in range(1, p.sy) if e.name_at(min(group)[0], min(group)[1] - d, min(group)[2]) != "air") - 1
    print(f"filled a pitfall of {len(group)} cells at layer {min(group)[1]} (x {min(xs)}-{max(xs)}, z {min(zs)}-{max(zs)}, a {drop}-block drop) with {floor}")

# ---- checks ----
for name in handled:
    assert not (p.types == e.ids[name]).any(), name
    del e.names[e.ids[name]]
e.drop_overwritten_index_entries()
swapped = {new for _old, new in e.changes.values()}
e.check(hanging_ok=lambda x, y, z, name: name in swapped)
# Every change here is in a cell a trap already took up, so it cannot land on the hidden half of a
# neighbour; the check's warning about multi-blocks turned 45 degrees does not apply.
assert set(e.changes) <= taken
e.problems = [line for line in e.problems if not line.startswith("diagonal multi-block")]
for line in e.problems:
    print("PROBLEM:", line)
if e.problems:
    sys.exit(1)
e.save(OUT)
print("wrote", OUT + ".tts")
