"""Takes the valuable loot out of a prefab, for POIs used as faction bases rather than raided.

Usage: python3 -I remove_loot.py <source prefab base path> <output prefab base path>

Removed: everything the game's editor files under "treasure room" (FilterTags SC_treasureRoom: hardened
chests, sealed shipping crates, weapon bags, munitions boxes, ammo, food and medical piles), and every
container whose loot table is one of VALUABLE below (safes, gun and armour racks, footlockers and
military chests, quest reward caches, and so on). Where the game has a trader's display version of
the same model, which cannot be looted, the block is swapped for that instead of removed.

Left alone: everyday furniture and fittings that happen to hold loot (cupboards, desks, lockers,
fridges, bookshelves, bins, rubbish, vehicles, vending machines), and containers placed for players.

Loose decoration that stood on something removed (a lantern on a crate) is removed with it. Anything
else left with nothing under, beside or above it stops the script.
"""
import os
import struct
import sys
from collections import Counter

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run with python3 -I
from poi_edit import Edit

SRC, OUT = sys.argv[1], sys.argv[2]
VALUABLE = ("hardenedChest", "infested", "weaponsBag", "gunSafe", "smallSafes", "munitions", "militaryFootlocker", "footlocker",
            "militaryGoods", "militaryShelves", "gunRack", "armorRack", "ammoDisplay", "ammoPile", "medicalPile", "foodPile",
            "oldWestChest", "woodenChest", "constructionCrate", "liquorPile")

e = Edit(SRC)
p = e.prefab
game = e.game


def loot_list(name):
    """A block's loot table, its own or inherited, from the property or its storage feature."""
    seen = set()
    while name and name not in seen and name in game.blocks:
        seen.add(name)
        node = game.blocks[name]
        for prop in node.findall("property"):
            if prop.get("name") == "LootList":
                return prop.get("value")
            if prop.get("class") == "CompositeFeatures":
                for feature in prop.findall("property"):
                    for q in feature.findall("property"):
                        if q.get("name") == "LootList":
                            return q.get("value")
        parent = [q.get("value") for q in node.findall("property") if q.get("name") == "Extends"]
        name = parent[0] if parent else None
    return None


def cells_of(name):
    bid = e.ids[name]
    return [(int(x), int(y), int(z)) for z, y, x in np.argwhere(p.types == bid)]


def footprint(x, y, z):
    return [(x, y, z)] + e.child_cells(x, y, z)


used = sorted({e.names[int(t)] for t in set(p.types.reshape(-1).tolist())} - {"air"})
props = {n: game.props(n) for n in used}
targets = [n for n in used if "SC_treasureRoom" in props[n].get("FilterTags", "") or (loot_list(n) or "").startswith(VALUABLE)]

# Trader display versions: same model, same footprint, nothing to loot.
display = {}
for name in targets:
    pr = props[name]
    same = sorted(t for t in game.blocks if t.startswith("trader") and "Helper" not in t and not loot_list(t)
                  and game.props(t).get("Model") == pr.get("Model") and game.props(t).get("MultiBlockDim") == pr.get("MultiBlockDim")
                  and game.props(t).get("ModelOffset") == pr.get("ModelOffset"))
    if pr.get("Model") and same:
        display[name] = same[0]

gone, total = set(), Counter()
for name in targets:
    found = cells_of(name)
    for x, y, z in found:
        if None in footprint(x, y, z):
            sys.exit(f"{name} at {(x, y, z)} is turned 45 degrees; its footprint is unknown")
        if name in display:
            e.put(x, y, z, display[name], p.rot(x, y, z), int(p.textures[z, y, x]))
        else:
            for cell in footprint(x, y, z):
                gone.add(cell)
            e.put(x, y, z, "air")
    total[name] = len(found)
    print(f"  {len(found):3d} x {name}" + (f" -> {display[name]} (display only)" if name in display else f" removed (loot: {loot_list(name) or 'sealed crate'})"))

# What stood on the removed blocks. Loose decoration goes too; anything else is a problem.
LOOSE = ("candle", "lantern", "flashlight", "garbage_decor", "paper", "decoBeer", "decoCan", "bottle", "cupDecor", "plateDecor", "book", "clipboard",
         "palletTarp", "tarp", "decoClassic", "skull", "laptop", "decoComputer", "tvExtraSmall", "radio", "mug", "pizza", "glass", "medicineDecor", "towel", "cardboard")
todo, lifted = sorted(gone), Counter()
while todo:
    x, y, z = todo.pop()
    above = (x, y + 1, z)
    name = e.name_at(*above)
    if name == "air" or above in gone:
        continue
    hung = e.name_at(above[0], above[1] + 1, above[2]) != "air"          # fixed to what is over it: a ceiling light
    # A display version that stood on a removed crate goes too: it was loot stacked on loot.
    if (any(w.lower() in name.lower() for w in LOOSE) or name in display.values()) and not hung:
        for cell in footprint(*above):
            gone.add(cell)
            todo.append(cell)
        e.put(*above, "air")
        lifted[name] += 1
    elif not hung and not any(e.name_at(above[0] + dx, above[1], above[2] + dz) != "air" for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1))):
        e.problems.append(f"{name} at {above} stood on something removed and now has nothing under, beside or above it")
for name, n in sorted(lifted.items()):
    print(f"  {n:3d} x {name} removed with what it stood on")

# Saved records of the removed containers.
dropped = e.drop_tile_entities(lambda kind, name, cell: cell in e.changes)
print(f"{sum(total.values())} loot blocks dealt with ({sum(v for n, v in total.items() if n in display)} swapped for display versions), {dropped} saved container records dropped")

# ---- checks ----
for name in set(targets) | set(lifted):
    if name in e.ids and not (p.types == e.ids[name]).any():
        del e.names[e.ids[name]]
e.drop_overwritten_index_entries()
e.check(hanging_ok=lambda x, y, z, name: True)
e.problems = [line for line in e.problems if not line.startswith("diagonal multi-block")]      # nothing new is placed in an empty cell
assert all(old != "air" for old, _new in e.changes.values())
for line in e.problems:
    print("PROBLEM:", line)
if e.problems:
    sys.exit(1)
e.save(OUT)
print("wrote", OUT + ".tts")
