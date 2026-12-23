"""Raises a finished POI's sleepers to what vanilla has for its tier: the loot-room fight first, then the POI's total.

Usage: python3 -I rebalance_sleepers.py <source prefab base path> <output prefab base path>

Needs the kit installed (it finds the loot room the way `poi design` does). Counts only go up. A volume takes no more than its spawn
spots can hold, also on an infested quest, which multiplies the count. A room gets new spots where its floor is free.
From tier 4 a loot room of generic zombies gets vanilla's tough mix (GroupZomBadass); a themed one keeps its own. Boxes, wake
types, quiet rooms and everything else stay.
"""
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run with python3 -I
from poi_edit import Edit
from prefab_builder import ROOM_PEAK, SLEEPER_TARGETS, sleeper_total

SRC, OUT = sys.argv[1], sys.argv[2]
# The most an infested quest multiplies a volume's count by (spawn_multiplier in quests.xml) times the game's own scale
# for the tier (SleeperVolume.difficultyTierScale).
INFESTED = {1: 2, 2: 2, 3: 2 * .9, 4: 1.5 * .9, 5: 1.5 * .9}
SIDES = ((1, 0), (-1, 0), (0, 1), (0, -1))
GENERIC = ("GroupGenericZombie", "S_-Group_Generic_Zombie")
TOUGH = "GroupZomBadass"
POSES = ("Idle", "Sit", "SideLeft", "Back")

from sdtdkit import config as kit_config
from sdtdkit.poi import analyze
from sdtdkit.poi.design import _gates, _Grid, _loot_room, _loot_volume, _rooms_and_dressing, _trigger_records

cfg, base = kit_config.load(), Path(SRC)
props = analyze.xml_props(base)
tier = int(props.get("DifficultyTier", "0") or 0)
if tier not in SLEEPER_TARGETS or not props.get("SleeperVolumeStart"):
    sys.exit(f"{base.name} is tier {tier} with {'some' if props.get('SleeperVolumeStart') else 'no'} sleeper volumes: "
             "this needs a tier 1 to 5 POI that has them.")
g = _Grid(cfg, base)
starts, sizes = ([tuple(int(v) for v in s.split(",")) for s in props[k].split("#")] for k in ("SleeperVolumeStart", "SleeperVolumeSize"))
fields = [x.strip() for x in props["SleeperVolumeGroup"].split(",")]
kinds, lo, hi = fields[0::3], [int(x) for x in fields[1::3]], [int(x) for x in fields[2::3]]
count = min(len(starts), len(sizes), len(hi))
room = _loot_room(g, _gates(g, _trigger_records(g))[2])
stash = (_loot_volume(props, room, g) or {}).get("volume") if room else None
floor = _rooms_and_dressing(g)["floor_cells"]


def inside(i, c):
    return all(starts[i][a] <= c[a] < starts[i][a] + sizes[i][a] for a in range(3))


spots = {}                                          # cell -> whether only an infested quest uses it
for i, name in g.nim.items():
    p = g.gd.props(name)
    if p.get("Class") == "Sleeper":
        spots.update({(int(x), int(y), int(z)): p.get("SpawnMode") == "Infested" for z, y, x in g.np.argwhere(g.type == i)})


def room_for(i):
    """The most volume i's spots hold: a spot each, and on an infested quest too."""
    mine = [infested for c, infested in spots.items() if inside(i, c)]
    return min(mine.count(False), int(len(mine) / INFESTED[tier] + 1e-6))


def free_floor(i):
    """Cells a sleeper can lie in that a player can walk to from volume i's own spots without leaving its box or going
    through a door: air on a floor, with air over it, off the doorways. The ones farthest from other spots first."""
    def clear(c):
        return g.inb(*c) and g.passable(*c, doors=False)

    def lies(c):
        x, y, z = c
        return (y > 0 and g.name(*c) in ("", "air") and clear((x, y + 1, z)) and g.traits(g.name(x, y - 1, z))["kind"] in ("solid", "terrain")
                and not any(g.inb(x + a, y, z + b) and g.traits(g.name(x + a, y, z + b))["door"] for a, b in SIDES))
    seen = {c for c in spots if inside(i, c)}
    todo = list(seen)
    while todo:
        x, y, z = todo.pop()
        for a, b in SIDES:
            c = next((c for c in ((x + a, h, z + b) for h in (y, y + 1, y - 1)) if inside(i, c) and clear(c) and not clear((c[0], c[1] - 1, c[2]))), None)
            if c and c not in seen:
                seen.add(c)
                todo.append(c)
    cells = sorted(c for c in seen if c not in spots and lies(c))
    while cells:
        yield cells.pop(max(range(len(cells)), key=lambda k: min(
            (abs(cells[k][0] - s[0]) + abs(cells[k][2] - s[2]) for s in spots if abs(s[1] - cells[k][1]) < 2), default=99)))


def raise_to(i, want, free):
    """Volume i's maximum to `want`, with the spots that takes. False, and nothing changed, when its floor is full."""
    have = [infested for c, infested in spots.items() if inside(i, c)]
    need = [False] * max(0, want - have.count(False))
    need += [True] * max(0, math.ceil(want * INFESTED[tier] - 1e-6) - len(have) - len(need))
    new = [c for _, c in zip(need, free)]
    if len(new) < len(need):
        return False
    for infested, c in zip(need, new):
        e.put(*c, ("infestedSleeper" if infested else "sleeper") + POSES[(c[0] + c[2]) % len(POSES)], (c[0] + 2 * c[2]) % 4)
        spots[c] = infested
        added[infested] += 1
    hi[i] = want
    return True


total, peak = sleeper_total(tier, floor), SLEEPER_TARGETS[tier][1]
before = list(hi)
e = Edit(SRC)
added = {False: 0, True: 0}
if stash is not None and hi[stash] > 0:
    free = free_floor(stash)
    while hi[stash] < peak and raise_to(stash, hi[stash] + 1, free):
        pass
loot_added, added = added, {False: 0, True: 0}
# The rest of the POI: first within the spots there are, the rooms with the most to spare first, so its bigger fights grow
# and its single sleepers stay. Then with new spots, the biggest fights first.
total = max(total, sum(before) + (hi[stash] - before[stash] if stash is not None else 0))
others = [i for i in range(count) if hi[i] > 0 and i != stash]
while sum(hi) < total:
    i = max(others, key=lambda i: (min(ROOM_PEAK[tier], room_for(i)) - hi[i], hi[i], -i), default=None)
    if i is None or hi[i] >= min(ROOM_PEAK[tier], room_for(i)):
        break
    hi[i] += 1
floors = {i: free_floor(i) for i in others}
while sum(hi) < total and floors:
    i = max(floors, key=lambda i: (hi[i], -i))
    if hi[i] >= ROOM_PEAK[tier] or not raise_to(i, hi[i] + 1, floors[i]):
        del floors[i]
for i in range(len(hi)):
    lo[i] += hi[i] - before[i]
if stash is not None and tier >= 4 and kinds[stash] in GENERIC:
    kinds[stash] = TOUGH

old, new = props["SleeperVolumeGroup"], ",".join(f"{k},{a},{b}" for k, a, b in zip(kinds, lo, hi))
if e.xml.count(f'"{old}"') != 1:
    sys.exit("SleeperVolumeGroup isn't in the .xml as one plain value; nothing was changed.")
e.xml = e.xml.replace(f'"{old}"', f'"{new}"')
for line in e.check():
    print("PROBLEM:", line)
if e.problems:
    sys.exit(1)
e.save(OUT)
print(f"tier {tier}, {floor} floor cells: {sum(before)} -> {sum(hi)} sleepers (vanilla for this size {sleeper_total(tier, floor)})")
if stash is None:
    print("loot room: none found with a sleeper volume, left as it is")
else:
    print(f"loot room (volume {stash}): {before[stash]} -> {hi[stash]} of {kinds[stash]} (aim {peak})"
          + (f", {loot_added[False]} spots and {loot_added[True]} infested ones added" if any(loot_added.values()) else ""))
    if hi[stash] < peak:
        print("  its floor has no space for more: give the fight a second room (Builder.sleeper_volume link=)")
grew = sum(a != b for i, (a, b) in enumerate(zip(before, hi)) if i != stash)
print(f"other rooms: {grew} of {len(others)} raised; biggest {max((hi[i] for i in others), default=0)}"
      + (f"; {added[False]} spots and {added[True]} infested ones added" if any(added.values()) else ""))
if sum(hi) < sleeper_total(tier, floor):
    print("  short of the total: the rooms' floors are full")
print("wrote", OUT + ".tts")
