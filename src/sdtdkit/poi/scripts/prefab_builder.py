"""Builds a 7 Days to Die prefab from nothing: blocks, paint, multi-block children, sleeper volumes and the
files the game reads (.tts v19, .blocks.nim, .xml, .ins and _signs.xml for custom canvases).

Coordinates are prefab-local x (east), y (up), z (north), all inclusive in box helpers. Rotations 0-3 are quarter
turns clockwise seen from above. Props do NOT share a front: most face north at rotation 0 (BACK_TO / FACING below
hold for those: rotation r puts the back on 0 south, 1 west, 2 north, 3 east), but toilets, ATMs, oldChair1, wall
clocks and beds face south, booth benches east, corner couches have two backs. Use fronts.rot_facing /
fronts.rot_back_to (or furnish.face / furnish.back_to), which look up each prop's own front. furnish.py holds the furniture, stair, fire-escape, damage and dressing helpers built on this;
details.py the trim, mouldings, parapets and roofs (shape rotations come from shapes.py, never from a table here);
exterior.py builds parking rows, sidewalks and entrances. Builder.stamp copies in one of the game's ready-made parts.
The skill's references/poi-design.md says how to use them.
"""
import copy
import os
import struct
import uuid
import warnings
import xml.etree.ElementTree as ET
from collections import defaultdict

import numpy as np

from tts import CANVAS, encode_string, Prefab, read_nim, write_nim, ROT_SHIFT, CHILD_MASK
from gamedata import GAME, GameData
import terrain
from poi_edit import child_offset

FACES = ("top", "bottom", "north", "west", "south", "east")   # paint byte order in the texture word
DIRS = {"north": (0, 0, 1), "south": (0, 0, -1), "east": (1, 0, 0), "west": (-1, 0, 0), "top": (0, 1, 0), "bottom": (0, -1, 0)}
# rotation that turns a NORTH-FACING block's back to the given side (sleepers, most shelves); props: see fronts.py
BACK_TO = {"south": 0, "west": 1, "north": 2, "east": 3}
FACING = {"north": 0, "east": 1, "south": 2, "west": 3}         # rotation that makes a block face that way
FLOAT_GAP = 0.3       # a block standing on one whose top is this far under its cell's top hovers (poi design floating-on-slab)


SLEEPER_TRIGGER = {"active": 0, "passive": 1, "attack": 2, "trigger": 3, "wander": 4}   # the low bits of a volume's flags


# V3.5 clear POIs by tier, scripted (SVS) spawns counted: the median total, then the loot-room fight to aim for, about
# vanilla's mean. That fight is every volume in the loot room and those that wake with them (SleeperVolume.TouchGroup, which skips
# "trigger" volumes): median 3, 3, 5, 7, 9, mean 2.8, 3.7, 5.5, 8.0, 12.5.
# These are the counts in the .xml: from tier 3 the game spawns nine tenths of them, of vanilla's too (difficultyTierScale).
SLEEPER_TARGETS = {1: (8, 3), 2: (15, 4), 3: (23, 6), 4: (43, 8), 5: (176, 12)}
FEWEST_SLEEPERS = {1: 6, 2: 13, 3: 19, 4: 32, 5: 131}                            # the total nine in ten have at least
LOOT_LEAST = {1: 3, 2: 3, 3: 4, 4: 5, 5: 7}         # a loot room with fewer spots than this is too small for its tier


# The biggest POIs of each tier: the median floor of the largest fifth, and the total of the fullest tenth. Within a tier
# vanilla's total hardly grows with the floor, but its POIs don't get much larger than this either.
SLEEPER_FULL = {1: (427, 10), 2: (797, 18), 3: (1229, 27), 4: (2365, 52), 5: (7385, 226)}
SLEEPER_SMALL = {5: ((1710, 136), 3443)}            # tier 5 alone has fewer in small ones: its smallest fifth, and the median floor


# The most for a fight outside the loot room: about vanilla's second biggest (median 2, 3, 3, 5, 10).
ROOM_PEAK = {1: 2, 2: 3, 3: 4, 4: 6, 5: 11}


# Lower quartile of the number of fights of three or more, with at least the stash itself.
LARGE_GROUPS = {1: 1, 2: 1, 3: 2, 4: 6, 5: 24}


def sleeper_total(tier, floor=None):
    """How many sleepers (volume maxima) a tier's POI has: vanilla's median, and for one with more indoor floor cells than
    vanilla's biggest up to vanilla's fullest, reached at twice that floor. A small tier 5 has fewer."""
    median, (big, full) = SLEEPER_TARGETS[tier][0], SLEEPER_FULL[tier]
    if floor and tier in SLEEPER_SMALL:
        (small, fewest), usual = SLEEPER_SMALL[tier]
        median -= (median - fewest) * min(1, max(0, (usual - floor) / (usual - small)))
    over = min(1, max(0, (floor or 0) / big - 1))
    return round(median + (full - median) * over)


# V3.5 clear POIs by tier: percent of sleeper volumes by how they wake, passive ones left out. "active" rooms
# only wake on noise or being seen, so a player can sneak up on them; vanilla leans on them less as the tier rises.
SLEEPER_WAKE_MIX = {1: dict(active=71, attack=21, trigger=6, wander=2), 2: dict(active=57, attack=35, trigger=5, wander=3),
                    3: dict(active=49, attack=39, trigger=10, wander=2), 4: dict(active=43, attack=38, trigger=16, wander=3),
                    5: dict(active=36, attack=18, trigger=36, wander=10)}


def sleeper_wakes(tier, counts, rng, *, loot_room=-1, triggerable=None):
    """How each planned room wakes, dealt out to match vanilla's mix for the tier (SLEEPER_WAKE_MIX). counts is
    sleeper_plan's result. Returns one entry per room: None for a quiet room, "attack" for the loot room, and
    "active", "attack", "trigger" or "wander" for the rest. "trigger" goes only to rooms in triggerable (indices
    where the script builds the room with Builder.ambush); with triggerable=None every room may take it. A room
    that would be "trigger" but isn't triggerable takes "attack". Pass a seeded random.Random."""
    if tier not in SLEEPER_WAKE_MIX or not counts or not -len(counts) <= loot_room < len(counts):
        raise ValueError("Use tier 1-5 and choose a loot room in the route")
    loot_room %= len(counts)
    if triggerable is not None:
        triggerable = set(triggerable)
    rooms = [i for i, n in enumerate(counts) if n and i != loot_room]
    mix = SLEEPER_WAKE_MIX[tier]
    # Largest remainder, so a POI lands on the tier's mix instead of drifting with the dice.
    exact = {k: len(rooms) * v / 100 for k, v in mix.items()}
    quota = {k: int(v) for k, v in exact.items()}
    for k in sorted(exact, key=lambda k: (quota[k] - exact[k], k))[:len(rooms) - sum(quota.values())]:
        quota[k] += 1
    rng.shuffle(rooms)
    can = [i for i in rooms if triggerable is None or i in triggerable]
    out = [None] * len(counts)
    for i in can[:quota.pop("trigger")]:
        out[i] = "trigger"
    rest = [i for i in rooms if out[i] is None]
    kinds = [k for k in ("attack", "wander") for _ in range(quota[k])]
    kinds += ["attack"] * (len(rest) - quota["active"] - len(kinds))    # trigger quota the script can't take
    kinds += ["active"] * (len(rest) - len(kinds))
    for i, kind in zip(rest, kinds):
        out[i] = kind
    if counts[loot_room]:
        out[loot_room] = "attack"
    return out


def sleeper_plan(tier, capacities, rng, *, loot_room=-1, total=None):
    """Plan maximum spawns for rooms in route order. Capacities are usable normal spawn sites,
    excluding infested extras. Zero means quiet: omit that volume and its markers. Pass a seeded
    random.Random. The loot room defaults to the last room and takes what it has spots for, up to the
    tier's target (link a second volume to it for the rest: Builder.sleeper_volume link=). Rooms that
    can't hold the tier's usual total get what they can, if nine in ten vanilla POIs have no more; total
    (see sleeper_total) is met exactly, with a loot room to match. No blocks or volumes are changed."""
    if tier not in SLEEPER_TARGETS or not capacities or not -len(capacities) <= loot_room < len(capacities):
        raise ValueError("Use tier 1-5 and choose a loot room in the route")
    usual, peak = SLEEPER_TARGETS[tier]
    budget, least = usual if total is None else total, LOOT_LEAST[tier]
    if any(not isinstance(c, int) or c < 0 for c in capacities) or not isinstance(budget, int) or budget < least:
        raise ValueError(f"Use nonnegative integer capacities and a total of at least {least}")
    loot_room %= len(capacities)
    peak = max(least, min(peak, capacities[loot_room], round(peak * budget / usual)))
    if capacities[loot_room] < peak:
        raise ValueError(f"Leave at least {peak} normal spawn sites in the tier {tier} loot room")
    counts = [0] * len(capacities)
    counts[loot_room] = peak
    left = budget - peak
    # Reserve roughly a quarter of the route for quiet rooms, preferring small spaces.
    order = [i for i, c in enumerate(capacities) if c and i != loot_room]
    rng.shuffle(order)
    most = min(peak - 1, ROOM_PEAK[tier])
    order.sort(key=lambda i: min(capacities[i], most), reverse=True)
    if total is None:
        fits = sum(min(capacities[i], most) for i in order[:len(capacities) - 1 - len(capacities) // 4])
        if peak + fits >= FEWEST_SLEEPERS[tier]:
            left = min(left, fits)
    # With a long route, don't spend the entire budget on one sleeper per room.
    bursts = min(LARGE_GROUPS[tier] - 1, sum(capacities[i] >= 3 for i in order), left // 3)
    active = order[:min(left - 2 * bursts, len(capacities) - 1 - len(capacities) // 4)]
    if sum(min(capacities[i], most) for i in active) < left:
        raise ValueError("Add more spawn sites or reduce total to keep quiet rooms and a stronger loot room")
    for j, i in enumerate(active):
        counts[i] = 3 if j < bursts else 1
        left -= counts[i]
    # Mix singles, pairs and bursts. Backfill only when the first pass undershoots the budget.
    rng.shuffle(active)
    for i in active:
        limit = min(capacities[i], most)
        extra = min(left, rng.randrange(limit - counts[i] + 1))
        counts[i] += extra
        left -= extra
    for i in active:
        extra = min(left, min(capacities[i], most) - counts[i])
        counts[i] += extra
        left -= extra
    return counts


def paint(all=None, **faces):
    """A texture word: one paint id (painting.xml) per face. paint(64) paints every face; paint(2, top=75)."""
    word = 0
    for i, f in enumerate(FACES):
        v = faces.get(f, all) or 0
        word |= (v & 0xFF) << (8 * i)
    return word


def _canvases(src, base):
    ref = encode_string(os.path.basename(base))
    signs = {}
    if os.path.isfile(base + "_signs.xml"):
        signs = {uuid.UUID(s.attrib["guid"]).bytes_le: s for s in ET.parse(base + "_signs.xml").findall("sign")}
    canvases = {}
    for cell, _, _, payload in src.canvas_records():
        sign = None
        if payload[2:].startswith(ref):
            guid = payload[2 + len(ref):2 + len(ref) + 16]
            if guid in signs:
                sign = signs[guid]
                payload = payload[:2] + payload[2 + len(ref):]
        canvases[cell] = (payload, sign)
    return canvases


class Builder:
    def __init__(self, sx, sy, sz):
        self.sx, self.sy, self.sz = sx, sy, sz
        shape = (sz, sy, sx)
        self.blocks = np.zeros(shape, "<u4")
        self.density = np.full(shape, 127, "i1")
        self.damage = np.zeros(shape, "<u2")
        self.textures = np.zeros(shape, "<i8")
        self.water = np.zeros(shape, "<u2")
        self.canvases = {}
        self.inside = np.zeros(shape, bool)
        self.game = GameData()
        self.ids = {"air": 0}
        self.names = {0: "air"}
        self.reserved = {}           # child cell -> parent cell
        self._shared = {}            # child cells shared by several parents in one vanilla part
        self.children_of = {}        # parent cell -> [child cells]
        self.volumes = []
        self.trigger_volumes = []    # (start, size, channels): a box that fires its channels when a player walks in
        self.triggers = {}           # cell -> (indices it fires, indices that fire it)
        self.ambush_channels = set() # channels Builder.ambush took; Builder.trigger refuses them
        self.props = []              # (name, value) top-level XML properties, in order

    # ---- blocks ----
    def _id(self, name):
        if name not in self.ids:
            assert self.game.exists(name), f"unknown block {name}"
            bid = len(self.ids)
            self.ids[name] = bid
            self.names[bid] = name
        return self.ids[name]

    def inb(self, x, y, z):
        return 0 <= x < self.sx and 0 <= y < self.sy and 0 <= z < self.sz

    def name(self, x, y, z):
        if not self.inb(x, y, z):
            return "air"
        if (x, y, z) in self.reserved:
            return "child"
        return self.names[int(self.blocks[z, y, x]) & 0xFFFF]

    def rot(self, x, y, z):
        return (int(self.blocks[z, y, x]) >> ROT_SHIFT) & 0x1F

    def is_air(self, x, y, z):
        return self.name(x, y, z) == "air"

    def put(self, x, y, z, name, rot=0, tex=0, damage=0):
        """Put a block. A multi-block (a two-wide board, a door, a desk) also takes the cells of its other halves;
        when one of those is taken or outside the prefab this raises ValueError and changes nothing. (It used to
        write the parent first: a script that caught the error kept half a block, and in game the missing half
        replaced whatever stood in its cell - a picture hung beside a corner knocked a hole in the wall.)"""
        assert self.inb(x, y, z), (x, y, z, name)
        cell = (x, y, z)
        if cell in self.reserved:
            raise ValueError(f"{name} at {cell} lands in the other half of {self.name(*self.reserved[cell])} at {self.reserved[cell]}")
        kids = []
        if name != "air":
            freed = set(self.children_of.get(cell, ()))        # cells the block being replaced gives back
            for c in self.other_cells(x, y, z, name, rot):
                if not self.inb(*c):
                    raise ValueError(f"{name} at {cell} rot {rot} reaches outside the prefab at {c}")
                if not self.is_air(*c) and (c not in freed or c in self._shared):
                    raise ValueError(f"{name} at {cell} rot {rot} needs {c} empty, holds {self.name(*c)}")
                kids.append(c)
        self._place(cell, name, rot, tex, damage, kids)

    def _place(self, cell, name, rot, tex, damage, kids):
        """Commit a placement after put or stamp has checked the whole footprint."""
        x, y, z = cell
        bid = self._id(name)
        if cell in self.children_of:          # replacing a multi-block parent frees its children
            for c in self.children_of.pop(cell):
                if c in self._shared:
                    owners = self._shared[c]
                    owners.remove(cell)
                    self.reserved[c] = next(iter(owners))
                    if len(owners) == 1:
                        del self._shared[c]
                else:
                    del self.reserved[c]
        self.canvases.pop(cell, None)
        self.water[z, y, x] = 0
        if name == "air":
            self.blocks[z, y, x] = 0
            self.density[z, y, x] = 127
            self.textures[z, y, x] = 0
            self.damage[z, y, x] = 0
            return
        self.blocks[z, y, x] = bid | (rot << ROT_SHIFT)
        self.density[z, y, x] = -128 if name.startswith("terr") else 127
        self.textures[z, y, x] = tex
        self.damage[z, y, x] = damage
        if self.game.multidim(name):
            for c in kids:
                if c in self.reserved:
                    self._shared.setdefault(c, {self.reserved[c]}).add(cell)
                else:
                    self.reserved[c] = cell
            self.children_of[cell] = kids

    def other_cells(self, x, y, z, name, rot):
        """The cells a multi-block's other halves take when its parent is at (x, y, z): MultiBlockArray.Get, the
        block's rotation applied to each offset and rounded (poi_edit.child_offset)."""
        dim = self.game.multidim(name)
        out = []
        for ox in range(-(dim[0] // 2), round(dim[0] / 2 + 0.1)) if dim else ():
            for oy in range(dim[1]):
                for oz in range(-(dim[2] // 2), round(dim[2] / 2 + 0.1)):
                    if (ox, oy, oz) == (0, 0, 0):
                        continue
                    dx, dy, dz = child_offset((ox, oy, oz), rot)
                    c = (x + dx, y + dy, z + dz)
                    if (dx, dy, dz) != (0, 0, 0) and c not in out:      # two offsets can round onto one diagonal cell
                        out.append(c)
        return out

    def fill(self, x0, y0, z0, x1, y1, z1, name, rot=0, tex=0, only_air=False):
        for x in range(min(x0, x1), max(x0, x1) + 1):
            for y in range(min(y0, y1), max(y0, y1) + 1):
                for z in range(min(z0, z1), max(z0, z1) + 1):
                    if only_air and not self.is_air(x, y, z):
                        continue
                    self.put(x, y, z, name, rot, tex)

    def clear(self, x0, y0, z0, x1, y1, z1):
        self.fill(x0, y0, z0, x1, y1, z1, "air")

    def stamp(self, part, x, y, z, turns=0, replace=False):
        """Copy a ready-made prefab into this one: a vanilla part ("part_porch_01", "part_greeble_rooftop_03";
        list them with `7dtd-kit poi parts`) or any prefab base path. Its low corner lands on (x, y, z) after it
        is turned clockwise (seen from above) by `turns` quarter turns; block rotations, paint, damage and
        multi-block pieces turn with it. Cells that are already taken are kept unless replace=True.

        Copies water and sign canvases too. Sleeper volumes and trigger wiring stay behind. Returns the size it took up
        and what was placed and skipped, so the caller can check it fitted. When a kept cell held up one of the part's
        blocks and what is kept there doesn't reach the top of its cell (a roof's plates, a bottom half block, a prop,
        water), the block above it is left hovering: "floating" lists those blocks and "warning" says what to do, and
        a UserWarning is raised for scripts that don't read the result."""
        import shapes
        base = part
        if not os.path.isfile(base + ".tts"):
            for folder in ("Parts", "POIs"):
                if os.path.isfile(f"{GAME}/Data/Prefabs/{folder}/{part}.tts"):
                    base = f"{GAME}/Data/Prefabs/{folder}/{part}"
        assert os.path.isfile(base + ".tts"), f"no prefab {part} (looked in the game's Parts and POIs folders)"
        _, nim = read_nim(base + ".blocks.nim")
        src = Prefab(base + ".tts")
        k = turns % 4
        corners = [shapes.turn_offset((cx, 0, cz), k) for cx in (0, src.sx - 1) for cz in (0, src.sz - 1)]
        shift = (-min(c[0] for c in corners), -min(c[2] for c in corners))
        size = (src.sz if k % 2 else src.sx, src.sy, src.sx if k % 2 else src.sz)
        meta = np.uint32(0xBFE00000)                        # meta bits (locked, open, variants) and the decal flag ride along
        placed, skipped, unknown = 0, [], set()
        mine = set()  # parents already placed by this stamp
        kept = set()  # cells the part has a block in that keep what was there
        canvases = _canvases(src, base)

        def destination(sx, sy, sz):
            dx, _, dz = shapes.turn_offset((int(sx), 0, int(sz)), k)
            return x + dx + shift[0], y + int(sy), z + dz + shift[1]

        def clear_existing(cell):
            parents = self._shared.get(cell) or {self.reserved.get(cell, cell)}
            for parent in tuple(parents):
                self.put(*parent, "air")
                self.triggers.pop(parent, None)

        cells = np.argwhere(((src.blocks & 0xFFFF) != 0) & ((src.blocks & CHILD_MASK) == 0))
        for sz_, sy_, sx_ in cells:
            raw = int(src.blocks[sz_, sy_, sx_])
            name = nim.get(raw & 0xFFFF, "")
            if not name or name == "air":
                continue
            if not self.game.exists(name):
                unknown.add(name)
                continue
            c = destination(sx_, sy_, sz_)
            original = (raw >> ROT_SHIFT) & 0x1F
            # Grass billboards inherit BlockShape.RotateY, not the cube orientation table.
            if k and self.game.props(name).get("Shape") in ("Grass", "GrassShort"):
                rot = (original + k) & 0xF
            else:
                rot = shapes.turn(original, k)
            need = [c] + self.other_cells(*c, name, rot)
            # Vanilla trailers share child cells. Keep both parents, but never overwrite a parent
            # or a previous stamp's children without permission.
            if not all(self.inb(*o) for o in need) or self.reserved.get(c) in mine or mine.intersection(need):
                skipped.append(c)
                continue
            taken = [o for o in need if self.reserved.get(o) not in mine
                     and (not self.is_air(*o) or self.water[o[2], o[1], o[0]])]
            if taken and not replace:
                skipped.append(c)
                kept.add(c)
                continue
            for o in taken:
                clear_existing(o)
            self._place(c, name, rot, int(src.textures[sz_, sy_, sx_]), int(src.damage[sz_, sy_, sx_]), need[1:])
            self.blocks[c[2], c[1], c[0]] |= np.uint32(raw) & meta
            self.density[c[2], c[1], c[0]] = src.density[sz_, sy_, sx_]
            canvas = canvases.get((sx_, sy_, sz_))
            if canvas:
                self.canvases[c] = canvas
            mine.add(c)
            placed += 1
        for sz_, sy_, sx_ in np.argwhere(src.water):
            c = destination(sx_, sy_, sz_)
            if not self.inb(*c):
                skipped.append(c)
                continue
            if self.reserved.get(c, c) not in mine:
                if src.type(sx_, sy_, sz_):  # the block carrying this water did not fit
                    continue
                if not self.is_air(*c) or self.water[c[2], c[1], c[0]]:
                    if not replace:
                        skipped.append(c)
                        continue
                    clear_existing(c)
            self.water[c[2], c[1], c[0]] = src.water[sz_, sy_, sx_]
        floating = sorted(c for c in ((a, b_ + 1, c_) for a, b_, c_ in kept)
                          if c in mine and self._stands(c) and not self._carries(c[0], c[1] - 1, c[2]))
        out = {"size": size, "placed": placed, "skipped": len(skipped), "skipped_cells": skipped[:12],
               "unknown_blocks": sorted(unknown), "floating": floating}
        if floating:
            under = sorted({self.name(a, b_ - 1, c_) for a, b_, c_ in floating})
            out["warning"] = (f"{part}: {len(floating)} of its blocks stand over cells it kept ({', '.join(under[:4])}), "
                              "which don't reach the top of their cells, so they hover. Stamp with replace=True, or "
                              "clear those cells first.")
            warnings.warn(out["warning"], stacklevel=2)
        return out

    def _stands(self, cell):
        """A block that rests on the floor of its cell: a prop, or a shape whose bottom is there."""
        import shapes
        n = self.name(*cell)
        if n in ("air", "child"):
            return False
        if ":" in n and shapes.known(n) and self.rot(*cell) < 24:
            return shapes.box(n, self.rot(*cell))[0][1] < 0.05
        return True

    def _carries(self, x, y, z):
        """Something in (x, y, z) a block in the cell above can stand on: a block that reaches to within FLOAT_GAP of
        its cell's top. Not air, water, a prop, a plate laid flat or a bottom half block."""
        import shapes
        n = self.name(x, y, z)
        if n in ("air", "child") or self.game.props(n).get("Shape") == "ModelEntity":
            return False
        if ":" in n and shapes.known(n) and self.rot(x, y, z) < 24:
            return shapes.box(n, self.rot(x, y, z))[1][1] > 1 - FLOAT_GAP
        return True

    def set_paint(self, x, y, z, **faces):
        """Repaint some faces (world directions; blocks here are only painted at rotation 0)."""
        w = int(self.textures[z, y, x])
        for i, f in enumerate(FACES):
            if f in faces:
                w = (w & ~(0xFF << 8 * i)) | ((faces[f] & 0xFF) << 8 * i)
        self.textures[z, y, x] = w

    def mark_inside(self, x0, y0, z0, x1, y1, z1):
        self.inside[min(z0, z1):max(z0, z1) + 1, min(y0, y1):max(y0, y1) + 1, min(x0, x1):max(x0, x1) + 1] = True

    def trigger(self, x, y, z, fires=(), fired_by=(), unlock=False):
        """Block trigger record (BlockTrigger v5), e.g. a false floor where any block giving way drops them all.
        unlock: set on the SOURCE (key rack, power switch, button). A door it fires is unlocked, then toggled open
        (TEFeatureDoor.OnBlockTriggered checks the firing record's Unlock flag)."""
        fires, fired_by = tuple(fires), tuple(fired_by)
        clash = (set(fires) | set(fired_by)) & self.ambush_channels
        if clash:
            raise ValueError(f"trigger channel {sorted(clash)} belongs to an ambush room: wire blocks before calling "
                             "ambush, or pick another channel")
        self.triggers[(x, y, z)] = (tuple(fires), tuple(fired_by), bool(unlock))

    def lock(self, x, y, z, locked=True):
        """Set or clear a door's locked bit (block meta 4) on its parent cell."""
        if locked:
            self.blocks[z, y, x] |= np.uint32(4 << 22)
        else:
            self.blocks[z, y, x] &= np.uint32(~(4 << 22) & 0xFFFFFFFF)

    def light_on(self, x, y, z, on=True):
        """Switch a Class=Light fixture on or off (BlockLight cMetaOriginalState=1 | cMetaOn=2, meta 3).
        Builder.put leaves meta 0 (switched off); vanilla lights ~36% of a POI's lamps and never leaves all off.
        Accepts any cell of a multi-block light and applies the state to its parent cell."""
        assert self.inb(x, y, z), (x, y, z)
        x, y, z = self.reserved.get((x, y, z), (x, y, z))
        name = self.name(x, y, z)
        if self.game.props(name).get("Class") != "Light":
            raise ValueError(f"{name} at {(x, y, z)} is not a Class=Light block")
        if on:
            self.blocks[z, y, x] |= np.uint32(3 << 22)
        else:
            self.blocks[z, y, x] &= np.uint32(~(3 << 22) & 0xFFFFFFFF)

    def _canvas_tail(self, base):
        out = bytearray(struct.pack("<h", len(self.canvases)))
        signs = {}
        for cell, (payload, sign) in sorted(self.canvases.items()):
            if sign is not None:
                # Edited variants can reuse a GUID for different art in separate libraries.
                guid = sign.attrib["guid"]
                if guid in signs and ET.tostring(signs[guid]) != ET.tostring(sign):
                    new_id = uuid.uuid5(uuid.UUID(guid), ET.tostring(sign, encoding="unicode"))
                    sign = copy.deepcopy(sign)
                    sign.set("guid", str(new_id))
                    payload = payload[:2] + new_id.bytes_le + payload[18:]
                signs[sign.attrib["guid"]] = sign
                payload = payload[:2] + encode_string(os.path.basename(base)) + payload[2:]
            feature = struct.pack("<II", CANVAS, 4 + len(payload)) + payload
            # Composite v18, no owner, one feature. Size markers include their own four bytes.
            block = self.ids[self.name(*cell)]
            record = struct.pack("<HiiiQHIiBB", 19, *cell, 0, 18, 10 + len(feature), block, 0, 1) + feature
            out += struct.pack("<hB", len(record), 25) + record
        if signs:
            root = ET.Element("signs", version="2")
            root.extend(signs.values())
            ET.ElementTree(root).write(base + "_signs.xml", encoding="utf-8", xml_declaration=True)
        return bytes(out)

    def _trigger_tail(self):
        out = bytearray(struct.pack("<h", len(self.triggers)))
        for (x, y, z), (fires, by, unlock) in sorted(self.triggers.items()):
            assert self.name(x, y, z) not in ("air", "child"), (x, y, z)
            # version, NeedsTriggered, TriggersIndices, TriggeredByIndices, TriggeredValues, ExcludeIcon, UseOr, Unlock
            data = (struct.pack("<HB", 5, 0) + bytes([len(fires), *fires]) + bytes([len(by), *by]) + bytes([0])
                    + bytes([0, 0, int(unlock)]))
            out += struct.pack("<hiii", len(data), x, y, z) + data
        return bytes(out)

    # ---- volumes ----
    def sleeper_volume(self, x0, y0, z0, x1, y1, z1, group, smin, smax, flags=0, priority=True, boss=False, label="",
                       trigger=None, triggered_by=(), link=0):
        """A box of sleepers. The box is also what wakes them, so fit it to the room: a player stepping into it,
        or a noise made inside it (a gunshot, a broken block), wakes the volume, wherever its sleepers lie. A box
        that takes in the corridor outside a loot room wakes the loot room from the corridor.

        trigger (SleeperVolume.ETriggerType): "active" they wake as players come close or make noise (the
        default); "attack" they wake and go for the player the moment one steps into the box (vanilla's usual
        loot room: 45% of them, 37% active); "passive" noise never wakes them; "wander" they wake and roam;
        "trigger" with triggered_by=(channel,): they only appear when that channel fires - a trigger_volume the
        player walks into, or a key rack / switch (13% of vanilla loot rooms).

        link: volumes with the same number (1 and up) wake together, whichever of them the player steps into. Vanilla
        makes its big fights this way, a room and the closet or balcony off it. Link a loot room to a space reached
        from it, not to the room before it, or it wakes before the player gets there. "trigger" volumes don't link."""
        lo = (min(x0, x1), min(y0, y1), min(z0, z1))
        hi = (max(x0, x1), max(y0, y1), max(z0, z1))
        if trigger is not None:
            flags = (flags & ~7) | SLEEPER_TRIGGER[trigger]
        self.volumes.append(dict(start=lo, size=tuple(h - l + 1 for l, h in zip(lo, hi)), group=group, smin=smin, smax=smax,
                                 flags=flags, priority=priority, boss=boss, label=label, triggered_by=tuple(triggered_by), link=link))

    def trigger_volume(self, x0, y0, z0, x1, y1, z1, fires):
        """A box that fires trigger channels (1-255) when a player walks into it: wakes sleeper volumes made with
        triggered_by=(channel,), and anything else wired to the channel with Builder.trigger."""
        lo = (min(x0, x1), min(y0, y1), min(z0, z1))
        hi = (max(x0, x1), max(y0, y1), max(z0, z1))
        self.trigger_volumes.append((lo, tuple(h - l + 1 for l, h in zip(lo, hi)), tuple(fires)))

    def free_channel(self):
        """The lowest trigger channel (1-255) nothing in the prefab fires or listens on yet."""
        used = {c for fires, by, _ in self.triggers.values() for c in (*fires, *by)}
        used |= {c for _, _, fires in self.trigger_volumes for c in fires}
        used |= {c for v in self.volumes for c in v.get("triggered_by", ())}
        channel = next((c for c in range(1, 256) if c not in used), None)
        assert channel is not None, "all 255 trigger channels are in use"
        return channel

    def ambush(self, x0, y0, z0, x1, y1, z1, group, smin, smax, entry=None, **kw):
        """A room whose sleepers don't exist until a player walks in, then spawn out of sight and go for them:
        a "trigger" sleeper volume fired by a trigger_volume on its own channel (vanilla's usual tier 4-5 room).
        entry is the trigger box (x0, y0, z0, x1, y1, z1); it defaults to the room's own box. Keep it inside the
        room, past the door, so the player commits before the room spawns. Returns the channel. Wire block triggers
        (gated doors, false floors) first: Builder.trigger refuses a channel an ambush already took."""
        channel = self.free_channel()
        self.ambush_channels.add(channel)
        self.trigger_volume(*(entry or (x0, y0, z0, x1, y1, z1)), fires=(channel,))
        self.sleeper_volume(x0, y0, z0, x1, y1, z1, group, smin, smax, trigger="trigger", triggered_by=(channel,), **kw)
        return channel

    def sleepers_in(self, v):
        (x0, y0, z0), (sx, sy, sz) = v["start"], v["size"]
        out = []
        for x in range(x0, x0 + sx):
            for y in range(y0, y0 + sy):
                for z in range(z0, z0 + sz):
                    n = self.name(x, y, z)
                    if self.game.props(n).get("Class") == "Sleeper":
                        out.append((x, y, z, n))
        return out

    # ---- output ----
    def indexed_blocks(self):
        idx = defaultdict(list)
        for z, y, x in np.argwhere(self.blocks != 0):
            n = self.names[int(self.blocks[z, y, x]) & 0xFFFF]
            i = self.game.props(n).get("IndexName")
            if i:
                idx[i].append((int(x), int(y), int(z)))
        return {k: sorted(v, key=lambda c: (c[2], c[1], c[0])) for k, v in sorted(idx.items())}

    def xml(self):
        L = ['<?xml version="1.0" encoding="UTF-8"?>', "<prefab>"]
        for k, v in self.props:
            L.append(f'  <property name="{k}" value="{v}" />')
        vs = self.volumes
        if vs:
            L.append(f'  <property name="SleeperVolumeSize" value="{"#".join("%d, %d, %d" % v["size"] for v in vs)}" />')
            L.append(f'  <property name="SleeperVolumeStart" value="{"#".join("%d, %d, %d" % v["start"] for v in vs)}" />')
            L.append(f'  <property name="SleeperVolumeGroupId" value="{",".join(str(v.get("link", 0)) for v in vs)}" />')
            L.append(f'  <property name="SleeperVolumeGroup" value="{",".join("%s,%d,%d" % (v["group"], v["smin"], v["smax"]) for v in vs)}" />')
            L.append(f'  <property name="SleeperIsLootVolume" value="{",".join(str(v["priority"]) for v in vs)}" />')
            L.append(f'  <property name="SleeperIsQuestExclude" value="{",".join("False" for _ in vs)}" />')
            L.append(f'  <property name="SleeperIsBossVolume" value="{",".join(str(v["boss"]) for v in vs)}" />')
            L.append(f'  <property name="SleeperVolumeFlags" value="{",".join("%x" % v["flags"] for v in vs)}" />')
            fired = "#".join(",".join(str(c) for c in v.get("triggered_by", ())) or " " for v in vs)
            L.append(f'  <property name="SleeperVolumeTriggeredBy" value="{fired}" />')
        if self.trigger_volumes:
            tv = self.trigger_volumes
            L.append(f'  <property name="TriggerVolumeSize" value="{"#".join("%d, %d, %d" % size for _, size, _ in tv)}" />')
            L.append(f'  <property name="TriggerVolumeStart" value="{"#".join("%d, %d, %d" % start for start, _, _ in tv)}" />')
            L.append(f'  <property name="TriggerVolumeTriggers" value="{"#".join(",".join(str(c) for c in ch) for _, _, ch in tv)}" />')
        idx = self.indexed_blocks()
        if idx:
            L.append('  <property class="IndexedBlockOffsets">')
            for k, cells in idx.items():
                L.append(f'    <property class="{k}">')
                for i, (x, y, z) in enumerate(cells):
                    L.append(f'      <property name="{i}" value="{x}, {y}, {z}" />')
                L.append("    </property>")
            L.append("  </property>")
        L.append("</prefab>")
        return "\n".join(L) + "\n"

    def save(self, base, *, blend_terrain=True):
        """Blend exposed paving at YOffset on the output copy. Pass blend_terrain=False for hand-shaped edges."""
        p = Prefab.__new__(Prefab)
        p.version = 19
        p.sx, p.sy, p.sz = self.sx, self.sy, self.sz
        p.n = self.sx * self.sy * self.sz
        blocks = self.blocks.copy()
        for c in self.reserved:              # children are re-added by the game on load
            x, y, z = c
            blocks[z, y, x] = 0
        p.blocks, p.density, p.damage, p.textures = blocks, self.density, self.damage, self.textures
        y = terrain.ground_layer(dict(self.props).get("YOffset"), self.sy)
        if blend_terrain and y is not None:
            p.density = self.density.copy()
            terrain.blend(blocks, p.density, self.names, self.inside, self.game, y, self.water)
        p.water = self.water
        p.tail = self._canvas_tail(base) + self._trigger_tail()
        p.save(base + ".tts")
        used = sorted({int(b) & 0xFFFF for b in np.unique(blocks)} | {0})
        write_nim(base + ".blocks.nim", 1, {i: self.names[i] for i in used})
        open(base + ".xml", "w", encoding="utf-8").write(self.xml())
        raw = np.packbits(self.inside.reshape(-1).astype("u1"), bitorder="little")
        open(base + ".ins", "wb").write(struct.pack("<Bi", 2, raw.size) + raw.tobytes())
