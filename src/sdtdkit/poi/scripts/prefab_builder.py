"""Builds a 7 Days to Die prefab from nothing: blocks, paint, multi-block children, sleeper volumes and the
files the game reads (.tts v19, .blocks.nim, .xml, .ins).

Coordinates are prefab-local x (east), y (up), z (north), all inclusive in box helpers. Rotations 0-3 are quarter
turns clockwise seen from above. Props do NOT share a front: most face north at rotation 0 (BACK_TO / FACING below
hold for those: rotation r puts the back on 0 south, 1 west, 2 north, 3 east), but toilets, ATMs, oldChair1, wall
clocks and beds face south, booth benches east, corner couches have two backs. Use fronts.rot_facing /
fronts.rot_back_to (or furnish.face / furnish.back_to), which look up each prop's own front. furnish.py holds the furniture, stair, fire-escape, damage and dressing helpers built on this;
the skill's references/poi-design.md says how to use them.
"""
import struct
from collections import defaultdict

import numpy as np

from tts import Prefab, write_nim, ROT_SHIFT, CHILD_MASK
from gamedata import GameData
from poi_edit import rotate

FACES = ("top", "bottom", "north", "west", "south", "east")   # paint byte order in the texture word
DIRS = {"north": (0, 0, 1), "south": (0, 0, -1), "east": (1, 0, 0), "west": (-1, 0, 0), "top": (0, 1, 0), "bottom": (0, -1, 0)}
# rotation that turns a NORTH-FACING block's back to the given side (sleepers, most shelves); props: see fronts.py
BACK_TO = {"south": 0, "west": 1, "north": 2, "east": 3}
FACING = {"north": 0, "east": 1, "south": 2, "west": 3}         # rotation that makes a block face that way


def paint(all=None, **faces):
    """A texture word: one paint id (painting.xml) per face. paint(64) paints every face; paint(2, top=75)."""
    word = 0
    for i, f in enumerate(FACES):
        v = faces.get(f, all) or 0
        word |= (v & 0xFF) << (8 * i)
    return word


class Builder:
    def __init__(self, sx, sy, sz):
        self.sx, self.sy, self.sz = sx, sy, sz
        shape = (sz, sy, sx)
        self.blocks = np.zeros(shape, "<u4")
        self.density = np.full(shape, 127, "i1")
        self.damage = np.zeros(shape, "<u2")
        self.textures = np.zeros(shape, "<i8")
        self.inside = np.zeros(shape, bool)
        self.game = GameData()
        self.ids = {"air": 0}
        self.names = {0: "air"}
        self.reserved = {}           # child cell -> parent cell
        self.children_of = {}        # parent cell -> [child cells]
        self.volumes = []
        self.triggers = {}           # cell -> (indices it fires, indices that fire it)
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
        assert self.inb(x, y, z), (x, y, z, name)
        cell = (x, y, z)
        if cell in self.reserved:
            raise ValueError(f"{name} at {cell} lands in the other half of {self.name(*self.reserved[cell])} at {self.reserved[cell]}")
        if cell in self.children_of:          # replacing a multi-block parent frees its children
            for c in self.children_of.pop(cell):
                del self.reserved[c]
        if name == "air":
            self.blocks[z, y, x] = 0
            self.density[z, y, x] = 127
            self.textures[z, y, x] = 0
            self.damage[z, y, x] = 0
            return
        bid = self._id(name)
        self.blocks[z, y, x] = bid | (rot << ROT_SHIFT)
        self.density[z, y, x] = -128 if name.startswith("terr") else 127
        self.textures[z, y, x] = tex
        self.damage[z, y, x] = damage
        dim = self.game.multidim(name)
        if dim:
            kids = []
            for ox in range(-(dim[0] // 2), round(dim[0] / 2 + 0.1)):
                for oy in range(dim[1]):
                    for oz in range(-(dim[2] // 2), round(dim[2] / 2 + 0.1)):
                        if (ox, oy, oz) == (0, 0, 0):
                            continue
                        dx, dy, dz = rotate((ox, oy, oz), rot)
                        c = (x + dx, y + dy, z + dz)
                        assert self.inb(*c), f"{name} at {cell} rot {rot} reaches outside the prefab at {c}"
                        if not self.is_air(*c):
                            raise ValueError(f"{name} at {cell} rot {rot} needs {c} empty, holds {self.name(*c)}")
                        kids.append(c)
            for c in kids:
                self.reserved[c] = cell
            self.children_of[cell] = kids

    def fill(self, x0, y0, z0, x1, y1, z1, name, rot=0, tex=0, only_air=False):
        for x in range(min(x0, x1), max(x0, x1) + 1):
            for y in range(min(y0, y1), max(y0, y1) + 1):
                for z in range(min(z0, z1), max(z0, z1) + 1):
                    if only_air and not self.is_air(x, y, z):
                        continue
                    self.put(x, y, z, name, rot, tex)

    def clear(self, x0, y0, z0, x1, y1, z1):
        self.fill(x0, y0, z0, x1, y1, z1, "air")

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
        self.triggers[(x, y, z)] = (tuple(fires), tuple(fired_by), bool(unlock))

    def lock(self, x, y, z, locked=True):
        """Set or clear a door's locked bit (block meta 4) on its parent cell."""
        if locked:
            self.blocks[z, y, x] |= np.uint32(4 << 22)
        else:
            self.blocks[z, y, x] &= np.uint32(~(4 << 22) & 0xFFFFFFFF)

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
    def sleeper_volume(self, x0, y0, z0, x1, y1, z1, group, smin, smax, flags=0, priority=True, boss=False, label=""):
        lo = (min(x0, x1), min(y0, y1), min(z0, z1))
        hi = (max(x0, x1), max(y0, y1), max(z0, z1))
        self.volumes.append(dict(start=lo, size=tuple(h - l + 1 for l, h in zip(lo, hi)), group=group, smin=smin, smax=smax,
                                 flags=flags, priority=priority, boss=boss, label=label))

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
            L.append(f'  <property name="SleeperVolumeGroupId" value="{",".join("0" for _ in vs)}" />')
            L.append(f'  <property name="SleeperVolumeGroup" value="{",".join("%s,%d,%d" % (v["group"], v["smin"], v["smax"]) for v in vs)}" />')
            L.append(f'  <property name="SleeperIsLootVolume" value="{",".join(str(v["priority"]) for v in vs)}" />')
            L.append(f'  <property name="SleeperIsQuestExclude" value="{",".join("False" for _ in vs)}" />')
            L.append(f'  <property name="SleeperIsBossVolume" value="{",".join(str(v["boss"]) for v in vs)}" />')
            L.append(f'  <property name="SleeperVolumeFlags" value="{",".join("%x" % v["flags"] for v in vs)}" />')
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

    def save(self, base):
        p = Prefab.__new__(Prefab)
        p.version = 19
        p.sx, p.sy, p.sz = self.sx, self.sy, self.sz
        p.n = self.sx * self.sy * self.sz
        blocks = self.blocks.copy()
        for c in self.reserved:              # children are re-added by the game on load
            x, y, z = c
            blocks[z, y, x] = 0
        p.blocks, p.density, p.damage, p.textures = blocks, self.density, self.damage, self.textures
        p.water = np.zeros_like(self.damage)
        p.tail = struct.pack("<h", 0) + self._trigger_tail()    # no stored tile entities; trigger records
        p.save(base + ".tts")
        used = sorted({int(b) & 0xFFFF for b in np.unique(blocks)} | {0})
        write_nim(base + ".blocks.nim", 1, {i: self.names[i] for i in used})
        open(base + ".xml", "w", encoding="utf-8").write(self.xml())
        raw = np.packbits(self.inside.reshape(-1).astype("u1"), bitorder="little")
        open(base + ".ins", "wb").write(struct.pack("<Bi", 2, raw.size) + raw.tobytes())
