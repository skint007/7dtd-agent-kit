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
INFESTED = {1: 2, 2: 2, 3: 1.5 * .9, 4: 1.5 * .9, 5: 1.5 * .9}
SIDES = ((1, 0), (-1, 0), (0, 1), (0, -1))
GENERIC = ("GroupGenericZombie", "S_-Group_Generic_Zombie")
TOUGH = "GroupZomBadass"
POSES = ("Idle", "Sit", "SideLeft", "Back")

from sdtdkit import config as kit_config
from sdtdkit.poi import analyze
from sdtdkit.poi.design import (_gates, _Grid, _loot_fight, _loot_room, _loot_volume, _rooms_and_dressing, _spawn_maxima, _woken_together,
                                _trigger_records)

cfg, base = kit_config.load(), Path(SRC)
props = analyze.xml_props(base)
tier = int(props.get("DifficultyTier", "0") or 0)
if tier not in SLEEPER_TARGETS or not props.get("SleeperVolumeStart"):
    sys.exit(f"{base.name} is tier {tier} with {'some' if props.get('SleeperVolumeStart') else 'no'} sleeper volumes: "
             "this needs a tier 1 to 5 POI that has them.")
g = _Grid(cfg, base)
starts, sizes = ([tuple(int(v) for v in s.split(",")) for s in props[k].split("#")] for k in ("SleeperVolumeStart", "SleeperVolumeSize"))
fields = [x.strip() for x in props["SleeperVolumeGroup"].split(",")]
if len(fields) != 3 * len(starts) or len(sizes) != len(starts) or not all(x.isdigit() for k in (1, 2) for x in fields[k::3]):
    sys.exit("SleeperVolumeGroup doesn't have a group, minimum and maximum for each volume; nothing was changed.")
kinds, lo, hi = fields[0::3], [int(x) for x in fields[1::3]], [int(x) for x in fields[2::3]]
count = len(starts)
priority = [x.strip().lower() == "true" for x in props.get("SleeperIsLootVolume", "").split(",")] + [False] * count
waves = [n - h for n, h in zip(_spawn_maxima(props), hi)]                        # what each volume's script spawns on top
room = _loot_room(g, _gates(g, _trigger_records(g))[2])
stash = (_loot_volume(props, room, g) or {}).get("volume") if room else None
floor = _rooms_and_dressing(g)["floor_cells"]


def inside(i, c):
    return all(starts[i][a] <= c[a] < starts[i][a] + sizes[i][a] for a in range(3))


def owns(i, c):
    """Whether a spot at c is volume i's: a priority volume keeps the spots in its box from the others
    (Prefab.IsPosInSleeperPriorityVolume)."""
    return inside(i, c) and not any(priority[j] and j != i and inside(j, c) for j in range(count))


together = _woken_together(props, count)            # volume -> those that wake with it, itself too
own_kind = set()                                    # spots that spawn a group of their own, whatever the volume says
spots = {}                                          # cell -> whether only an infested quest uses it
for i, name in g.nim.items():
    p = g.gd.props(name)
    if p.get("Class") == "Sleeper":
        cells = [(int(x), int(y), int(z)) for z, y, x in g.np.argwhere(g.type == i)]
        spots.update(dict.fromkeys(cells, p.get("SpawnMode") == "Infested"))
        own_kind.update(cells if p.get("SpawnGroup") else ())


def room_for(i):
    """The highest count volume i's spots hold on top of its script's waves: a spot each, and on an infested quest too."""
    mine = [infested for c, infested in spots.items() if owns(i, c)]
    return min(mine.count(False), int(len(mine) / INFESTED[tier] + 1e-6)) - waves[i]


# Multi-blocks turned 45 degrees: the cells they take aren't known, so nothing new goes within their reach.
diagonal = [(int(x), int(y), int(z), max(dim)) for z, y, x in g.np.argwhere((g.type != 0) & (g.rot >= 24))
            for dim in [g.gd.multidim(g.name_id(int(g.type[z, y, x])))] if dim]


def free_floor(i):
    """Cells a sleeper can lie in that a player can walk to from volume i's own spots without leaving its box or going
    through a door: air on a floor, with air over it, off the doorways. The ones farthest from other spots first."""
    def clear(*c):
        return g.inb(*c) and g.passable(*c, doors=False) and not g.water[c[2], c[1], c[0]]

    def stands(x, y, z):
        """Where a player can stand: on something, with room for the head."""
        return y > 0 and clear(x, y, z) and clear(x, y + 1, z) and not g.passable(x, y - 1, z, doors=False)

    def step(x, y, z, a, b):
        """The cell one step on, level, a block up or a block down, or None."""
        for h, head in ((y, True), (y + 1, clear(x, y + 2, z)), (y - 1, clear(x + a, y + 1, z + b))):
            if head and inside(i, (x + a, h, z + b)) and stands(x + a, h, z + b):
                return x + a, h, z + b
        return None

    def lies(c):
        x, y, z = c
        return (owns(i, c) and g.name(*c) in ("", "air")
                and not any(max(abs(x - a), abs(y - h), abs(z - b)) <= reach for a, h, b, reach in diagonal) and g.traits(g.name(x, y - 1, z))["kind"] in ("solid", "terrain")
                and not any(g.inb(x + a, y, z + b) and g.traits(g.name(x + a, y, z + b))["door"] for a, b in SIDES))
    seen = {c for c in spots if owns(i, c)}
    todo = list(seen)
    while todo:
        at = todo.pop()
        for a, b in SIDES:
            c = step(*at, a, b)
            if c and c not in seen:
                seen.add(c)
                todo.append(c)
    cells = sorted(c for c in seen if c not in spots and lies(c))
    while cells:
        yield cells.pop(max(range(len(cells)), key=lambda k: min(
            (abs(cells[k][0] - s[0]) + abs(cells[k][2] - s[2]) for s in spots if abs(s[1] - cells[k][1]) < 2), default=99)))


def raise_to(i, want, free):
    """Volume i's maximum to `want`, with the spots that takes. False, and nothing changed, when its floor is full or its
    spots spawn a group of their own, such as vultures, which a new one wouldn't."""
    have = [infested for c, infested in spots.items() if owns(i, c)]
    most = want + waves[i]
    need = [False] * max(0, most - have.count(False))
    need += [True] * max(0, math.ceil(most * INFESTED[tier] - 1e-6) - len(have) - len(need))
    if need and any(owns(i, c) for c in own_kind):
        return False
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
fight = _loot_fight(props, room, stash, [h + w for h, w in zip(hi, waves)]) if stash is not None else set()


def fighting():
    """Everything that wakes with the loot room, waves too."""
    return sum(hi[i] + waves[i] for i in fight)


was, had = fighting(), sum(hi) + sum(waves)
e = Edit(SRC)
added = {False: 0, True: 0}
if stash is not None and hi[stash] > 0:
    free = free_floor(stash)
    while fighting() < peak and raise_to(stash, hi[stash] + 1, free):
        pass
loot_added, added = added, {False: 0, True: 0}
# The rest of the POI: first within the spots there are, the rooms with the most to spare first, so its bigger fights grow
# and its single sleepers stay. Then with new spots, the biggest fights first.
total = max(total, had + fighting() - was)
others = [i for i in range(count) if hi[i] > 0 and i not in fight]


def space(i):
    """How many more volume i can take before its fight, linked volumes and waves too, is as big as one outside the loot
    room gets."""
    return ROOM_PEAK[tier] - sum(hi[j] + waves[j] for j in together[i])


def more(i):
    return min(space(i), room_for(i) - hi[i])


while sum(hi) + sum(waves) < total:
    i = max(others, key=lambda i: (more(i), hi[i], -i), default=None)
    if i is None or more(i) <= 0:
        break
    hi[i] += 1
floors = {i: free_floor(i) for i in others}
while sum(hi) + sum(waves) < total and floors:
    i = max(floors, key=lambda i: (hi[i], -i))
    if space(i) <= 0 or not raise_to(i, hi[i] + 1, floors[i]):
        del floors[i]
for i in range(len(hi)):
    lo[i] += hi[i] - before[i]
if stash is not None and tier >= 4 and kinds[stash] in GENERIC:
    kinds[stash] = TOUGH

old, new = props["SleeperVolumeGroup"], ",".join(f"{k},{a},{b}" for k, a, b in zip(kinds, lo, hi))
if e.xml.count(f'"{old}"') != 1:
    sys.exit("SleeperVolumeGroup isn't in the .xml as one plain value; nothing was changed.")
e.xml = e.xml.replace(f'"{old}"', f'"{new}"')
for line in e.check(hanging_ok=lambda *_: True):    # free_floor looked at the floor, other blocks' halves too
    print("PROBLEM:", line)
if e.problems:
    sys.exit(1)
e.save(OUT)
print(f"tier {tier}, {floor} floor cells: {had} -> {sum(hi) + sum(waves)} sleepers (vanilla for this size {sleeper_total(tier, floor)})")
if stash is None:
    print("loot room: none found with a sleeper volume, left as it is")
else:
    print(f"loot room (volume {stash}{' and what wakes with it' if len(fight) > 1 else ''}): {was} -> {fighting()} of {kinds[stash]} (aim {peak})"
          + (f", {loot_added[False]} spots and {loot_added[True]} infested ones added" if any(loot_added.values()) else ""))
    if fighting() < peak:
        print("  its floor has no space for more: give the fight a second room (Builder.sleeper_volume link=)")
grew = sum(a != b for i, (a, b) in enumerate(zip(before, hi)) if i != stash)
print(f"other rooms: {grew} of {len(others)} raised; biggest {max((hi[i] for i in others), default=0)}"
      + (f"; {added[False]} spots and {added[True]} infested ones added" if any(added.values()) else ""))
if sum(hi) + sum(waves) < sleeper_total(tier, floor):
    print("  short of the total: the rooms' floors are full")
print("wrote", OUT + ".tts")
