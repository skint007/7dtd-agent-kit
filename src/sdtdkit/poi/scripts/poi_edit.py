"""Shared pieces for scripted prefab edits: placing blocks, growing the prefab upward, and the
checks that keep an edit from breaking what is already there."""
import math
import re
import struct

import numpy as np

from tts import Prefab, read_nim, write_nim, ROT_SHIFT
from gamedata import GameData

# Rail-only shapes (catwalkV2RailOnly, railing): rotation -> the edge of its own cell the rail stands
# on (x east, z north). Rotation 0 is the SOUTH edge, then clockwise: west, north, east. Measured from
# the game's model (render/build_scene.py) and matched against vanilla POIs, where every corner piece
# on a floor corner covers the two open sides this predicts. An earlier version of this file had it
# half a turn out, which put every railing on the inner edge of its cell.
SOUTH, WEST, NORTH, EAST = 0, 1, 2, 3
EDGE_STEP = {NORTH: (0, 1), EAST: (1, 0), SOUTH: (0, -1), WEST: (-1, 0)}
# Corner rail pieces cover two edges: rotation r has rails on edge r-1 and edge r.
CORNER_FOR = {frozenset((EAST, SOUTH)): 0, frozenset((SOUTH, WEST)): 1, frozenset((WEST, NORTH)): 2, frozenset((NORTH, EAST)): 3}
# Stairs: rotation -> the direction they climb.
STAIR_CLIMBS = {SOUTH: 0, WEST: 1, NORTH: 2, EAST: 3}


def rotate(v, rot):
    """An offset turned by block rotation 0-23, as BlockShapeNew.rotationsToQuats does it."""
    def about_y(v, quarters):
        x, y, z = v
        for _ in range(quarters % 4):
            x, z = z, -x            # AngleAxis(90, up): +z -> +x
        return x, y, z

    def about_x(v, quarters):
        x, y, z = v
        for _ in range(quarters % 4):
            y, z = -z, y            # AngleAxis(90, right): +y -> +z
        return x, y, z

    def about_z(v, quarters):
        x, y, z = v
        for _ in range(quarters % 4):
            x, y = -y, x            # AngleAxis(90, forward): +x -> +y
        return x, y, z

    if rot < 4:
        return about_y(v, rot)
    if rot < 8:
        return about_x(about_y(v, rot - 4 + 2), 2)
    if rot < 12:
        return about_x(about_y(v, rot - 8 + 2), 1)
    if rot < 16:
        return about_z(about_y(v, rot - 12), 1)
    if rot < 20:
        return about_x(about_y(v, rot - 16), 3)
    if rot < 24:
        return about_z(about_y(v, rot - 20), 3)
    return None                     # 45-degree turns: not on the grid


def child_offset(v, rot):
    """A multi-block offset turned by any block rotation 0-27, as MultiBlockArray.Get does it: the rotation
    applied, then rounded. The 45-degree turns (24-27) round a sideways step onto a diagonal cell."""
    if rot < 24:
        return rotate(v, rot)
    a = math.radians(45 + 90 * (rot - 24))                  # clockwise seen from above
    x, y, z = v
    return round(x * math.cos(a) + z * math.sin(a)), y, round(-x * math.sin(a) + z * math.cos(a))


def turn(dx, dz, k):
    """An offset turned k quarter turns clockwise seen from above (north -> east)."""
    for _ in range(k):
        dx, dz = dz, -dx
    return dx, dz


# Thin post in one corner of its cell (steelShapes:pole): rotation by corner, as (east?, north?).
POLE_CORNER = {(0, 0): 0, (0, 1): 1, (1, 1): 2, (1, 0): 3}


def opposite(side):
    return (side + 2) % 4


def lookout(e, x0, z0, walk, rise, arrive, climb, legs=((0, 0), (2, 0), (0, 2), (2, 2)), leg="steelShapes:metalTruss3D",
            deck="steelShapes:cube", stair="steelShapes:stairsRailingMetal", roof_slab="steelShapes:cube0.25m", pole="steelShapes:pole", paint_deck=0, paint_roof=0, paint_post=0, paint_metal=0, light="lightCeiling07"):
    """A 3x3 watch post whose south-west cell is (x0, z0), standing over a floor people walk on.

    walk    the layer feet are in on that floor
    rise    how many steps up: the floor slab goes at walk + rise - 1, leaving rise - 1 clear layers under it
    arrive  the corner cell the stairs reach, as offsets (0 or 2, 0 or 2) in the 3x3
    climb   the side the stairs climb towards (NORTH means they come from the south)
    legs    which corners get a leg down to the walk level

    The stairs are `rise` open treads with a handrail each side, in a line outside the 3x3. The floor has
    a railing all round except where they arrive, thin posts on the other three corners and a quarter slab
    for a roof. Every cell written must be empty. Returns where a sentry stands (x, y, z).
    """
    slab, roof = walk + rise - 1, walk + rise + 3

    def new(x, y, z, name, rot=0, paint=0):
        assert e.name_at(x, y, z) == "air", f"{(x, y, z)} holds {e.name_at(x, y, z)}"
        e.put(x, y, z, name, rot, paint)

    ax, az = x0 + arrive[0], z0 + arrive[1]
    dx, dz = EDGE_STEP[climb]
    for i in range(3):
        for j in range(3):
            for y in range(walk, roof + 1):
                if (i, j) in ((0, 0), (2, 0), (0, 2), (2, 2)) and y < slab and (i, j) not in legs:
                    continue        # a corner without a leg may have something under the floor
                if y >= slab or (i, j) in legs:
                    assert e.name_at(x0 + i, y, z0 + j) == "air", f"{(x0 + i, y, z0 + j)} holds {e.name_at(x0 + i, y, z0 + j)}"
            new(x0 + i, slab, z0 + j, deck, 0, paint_deck)
            new(x0 + i, roof, z0 + j, roof_slab, 0, paint_roof)
    for i, j in legs:
        for y in range(walk, slab):
            new(x0 + i, y, z0 + j, leg, 0, paint_metal)
    for step in range(1, rise + 1):
        new(ax - dx * step, slab - (step - 1), az - dz * step, stair, STAIR_CLIMBS[climb], paint_metal)
    for i in range(3):
        for j in range(3):
            sides = [s for s, on in ((WEST, i == 0), (EAST, i == 2), (SOUTH, j == 0), (NORTH, j == 2)) if on]
            if (i, j) == tuple(arrive):
                assert opposite(climb) in sides, "the stairs must arrive through an outer side of that corner"
                sides.remove(opposite(climb))
            elif len(sides) == 2:
                for y in range(slab + 2, roof):
                    new(x0 + i, y, z0 + j, pole, POLE_CORNER[(i // 2, j // 2)], paint_post)
            if len(sides) == 1:
                new(x0 + i, slab + 1, z0 + j, "steelShapes:catwalkV2RailOnly", sides[0], paint_metal)
            elif len(sides) == 2:
                new(x0 + i, slab + 1, z0 + j, "steelShapes:catwalkV2RailOnlyCorner", CORNER_FOR[frozenset(sides)], paint_metal)
    if light:
        new(x0 + 1, roof - 1, z0 + 1, light)
    return (x0 + 1.5, slab + 1, z0 + 1.5)


def rail_open_edges(e, cells, y, is_open, rail="steelShapes:catwalkV2RailOnly", corner="steelShapes:catwalkV2RailOnlyCorner", paint=0):
    """Puts a railing at layer y in every cell of `cells` that has an open side: is_open(x, z, side) -> bool.
    Returns {cell: sides}. A cell open on two opposite sides or on three gets nothing and is reported."""
    done = {}
    for x, z in sorted(cells):
        sides = [s for s in EDGE_STEP if is_open(x, z, s)]
        if not sides:
            continue
        if len(sides) == 1:
            e.put(x, y, z, rail, sides[0], paint)
        elif frozenset(sides) in CORNER_FOR:
            e.put(x, y, z, corner, CORNER_FOR[frozenset(sides)], paint)
        else:
            e.problems.append(f"cell {(x, z)} is open on sides {sides}; no single rail piece covers that")
            continue
        done[(x, z)] = sides
    return done


class Edit:
    def __init__(self, src):
        self.src = src
        self.prefab = Prefab(src + ".tts")
        self.nim_version, self.names = read_nim(src + ".blocks.nim")
        self.game = GameData()
        self.ids = {name: bid for bid, name in self.names.items()}
        self.changes = {}        # (x, y, z) -> (old name, new name)
        self.problems = []
        self.raw_xml = open(src + ".xml", "rb").read()
        self.xml = self.raw_xml.decode("utf-8-sig")
        self.inside = self._read_inside(src + ".ins")

    # ---- blocks ----
    def name_at(self, x, y, z):
        p = self.prefab
        if not (0 <= x < p.sx and 0 <= y < p.sy and 0 <= z < p.sz):
            return "air"
        return self.names[p.type(x, y, z)]

    def block_id(self, name):
        if name not in self.ids:
            assert self.game.exists(name), name
            self.ids[name] = max(self.names) + 1
            self.names[self.ids[name]] = name
        return self.ids[name]

    def put(self, x, y, z, name, rot=0, paint=0):
        p = self.prefab
        assert 0 <= x < p.sx and 0 <= y < p.sy and 0 <= z < p.sz, (x, y, z)
        old = self.changes.get((x, y, z), (self.name_at(x, y, z),))[0]
        p.blocks[z, y, x] = self.block_id(name) | (rot << ROT_SHIFT)
        p.density[z, y, x] = 127
        p.damage[z, y, x] = 0
        p.textures[z, y, x] = paint
        p.water[z, y, x] = 0
        self.changes[(x, y, z)] = (old, name)

    def grow_height(self, new_sy):
        """Adds empty layers on top. The size, the block arrays and the inside-volume file all move."""
        p = self.prefab
        extra = new_sy - p.sy
        assert extra > 0
        pad = ((0, 0), (0, extra), (0, 0))
        p.blocks = np.pad(p.blocks, pad)
        p.density = np.pad(p.density, pad, constant_values=127)
        p.damage = np.pad(p.damage, pad)
        p.textures = np.pad(p.textures, pad)
        p.water = np.pad(p.water, pad)
        if self.inside is not None:
            self.inside = np.pad(self.inside, pad)
        old = f'<property name="PrefabSize" value="{p.sx}, {p.sy}, {p.sz}" />'
        assert old in self.xml, "PrefabSize not where expected"
        p.sy = new_sy
        p.n = p.sx * p.sy * p.sz
        self.xml = self.xml.replace(old, f'<property name="PrefabSize" value="{p.sx}, {p.sy}, {p.sz}" />')

    # ---- inside-volume file (.ins): one bit per cell, same cell order as the blocks ----
    def _read_inside(self, path):
        p = self.prefab
        try:
            data = open(path, "rb").read()
        except FileNotFoundError:
            return None
        version, length = struct.unpack_from("<Bi", data, 0)
        assert version == 2 and length in (0, (p.n + 7) >> 3), (version, length)
        if length == 0:
            return np.zeros((p.sz, p.sy, p.sx), bool)
        bits = np.unpackbits(np.frombuffer(data, "u1", length, 5), bitorder="little")[:p.n]
        return bits.astype(bool).reshape(p.sz, p.sy, p.sx)

    def _write_inside(self, path):
        raw = np.packbits(self.inside.reshape(-1).astype("u1"), bitorder="little")
        open(path, "wb").write(struct.pack("<Bi", 2, raw.size) + raw.tobytes())

    # ---- checks ----
    def child_cells(self, x, y, z):
        """Cells the game fills in for a multi-block when it loads the prefab (None = turned 45 degrees, unknown)."""
        dim = self.game.multidim(self.name_at(x, y, z))
        if not dim:
            return []
        rot = self.prefab.rot(x, y, z)
        cells = []
        for ox in range(-(dim[0] // 2), round(dim[0] / 2 + 0.1)):
            for oy in range(dim[1]):
                for oz in range(-(dim[2] // 2), round(dim[2] / 2 + 0.1)):
                    if (ox, oy, oz) == (0, 0, 0):
                        continue
                    off = rotate((ox, oy, oz), rot)
                    cells.append(None if off is None else (x + off[0], y + off[1], z + off[2]))
        return cells

    def check(self, hanging_ok=()):
        """Fills self.problems. hanging_ok: (x, y, z, name) -> True for blocks meant to hang (floors, rails, lights)."""
        p, changes = self.prefab, self.changes
        for z, y, x in np.argwhere(p.blocks != 0):
            x, y, z = int(x), int(y), int(z)
            mine = (x, y, z) in changes
            for cell in self.child_cells(x, y, z):
                if cell is None:
                    reach = max(self.game.multidim(self.name_at(x, y, z))) - 1
                    if not mine and any(abs(cx - x) <= reach and abs(cy - y) <= reach and abs(cz - z) <= reach for cx, cy, cz in changes):
                        self.problems.append(f"diagonal multi-block {self.name_at(x, y, z)} at {(x, y, z)} near a change")
                elif not mine and cell in changes:
                    self.problems.append(f"{changes[cell][1]} at {cell} is a child cell of {self.name_at(x, y, z)} at {(x, y, z)}")
                elif mine and self.name_at(*cell) != "air":
                    self.problems.append(f"{self.name_at(x, y, z)} at {(x, y, z)} needs {cell} empty for its other half")

        # Stored tile entities and triggers must keep their blocks.
        tail, pos = p.tail, 0
        for kind, header, skip in (("tile entity", "<hB", 2), ("trigger", "<h", 0)):
            (count,) = struct.unpack_from("<h", tail, pos); pos += 2
            for _ in range(count):
                length = struct.unpack_from(header, tail, pos)[0]; pos += struct.calcsize(header)
                cell = struct.unpack_from("<iii", tail, pos + skip)
                if cell in changes:
                    self.problems.append(f"{kind} at {cell} was overwritten")
                pos += length + (12 if kind == "trigger" else 0)
        assert pos == len(tail)

        for (x, y, z), (old, new) in changes.items():
            if new != "air" and self.name_at(x, y - 1, z) == "air" and not hanging_ok(x, y, z, new):
                self.problems.append(f"{new} at {(x, y, z)} has air under it")
        return self.problems

    def drop_tile_entities(self, wanted):
        """Removes stored tile entities for which wanted(type, block name, (x, y, z)) is true. Returns how many."""
        tail, pos = self.prefab.tail, 0
        (count,) = struct.unpack_from("<h", tail, pos); pos += 2
        kept, dropped = [], 0
        for _ in range(count):
            length, kind = struct.unpack_from("<hB", tail, pos)
            cell = struct.unpack_from("<iii", tail, pos + 5)
            record = tail[pos:pos + 3 + length]
            pos += 3 + length
            if wanted(kind, self.name_at(*cell), cell):
                dropped += 1
            else:
                kept.append(record)
        self.prefab.tail = struct.pack("<h", len(kept)) + b"".join(kept) + tail[pos:]
        return dropped

    def set_property(self, name, value, after):
        """Adds a top-level prefab property on the line after the property called `after`."""
        assert f'<property name="{name}"' not in self.xml, f"{name} is already set"
        m = re.search(rf'^([ \t]*)<property name="{after}" value="[^"]*" />[ \t]*\r?\n', self.xml, flags=re.M)
        assert m, after
        self.xml = self.xml[:m.end()] + f'{m.group(1)}<property name="{name}" value="{value}" />\n' + self.xml[m.end():]

    def drop_overwritten_index_entries(self):
        """The prefab XML lists some blocks by position (lights, quest items); drop entries we replaced."""
        if 'class="IndexedBlockOffsets"' not in self.xml:
            return
        start = self.xml.index('class="IndexedBlockOffsets"')

        def fix(group):
            kept, dropped = [], []
            for entry in re.finditer(r'<property name="\d+" value="(\d+), (\d+), (\d+)" />', group.group(2)):
                cell = tuple(int(v) for v in entry.groups())
                (dropped if cell in self.changes else kept).append(cell)
            if not dropped:
                return group.group(0)
            print(f"  index {group.group(1)}: dropped {dropped}")
            if not kept:
                return "\x00gone\x00"       # the whole group: taken out with its line below
            indent = re.search(r"\n(\s*)<property name=", group.group(2)).group(1)
            body = "".join(f'\n{indent}<property name="{i}" value="{x}, {y}, {z}" />' for i, (x, y, z) in enumerate(kept))
            return f'<property class="{group.group(1)}">{body}{group.group(3)}'

        pattern = r'<property class="(\w+)">((?:\s*<property name="\d+" value="[^"]*" />)+)(\s*</property>)'
        self.xml = self.xml[:start] + re.sub(pattern, fix, self.xml[start:])
        self.xml = re.sub(r"\r?\n[ \t]*\x00gone\x00", "", self.xml)

    def report_replaced(self):
        replaced = {}
        for (x, y, z), (old, new) in sorted(self.changes.items()):
            if old != "air":
                replaced.setdefault((old, new), []).append((x, y, z))
        print(f"{len(self.changes)} cells written")
        for (old, new), cells in sorted(replaced.items(), key=lambda kv: -len(kv[1])):
            shown = " ".join(f"({x},{y},{z})" for x, y, z in cells[:5])
            print(f"  {len(cells):3d} x {old} -> {new}: {shown}{' ...' if len(cells) > 5 else ''}")

    def save(self, out):
        self.prefab.save(out + ".tts")
        write_nim(out + ".blocks.nim", self.nim_version, dict(sorted(self.names.items())))
        bom = self.raw_xml[:3] if self.raw_xml.startswith(b"\xef\xbb\xbf") else b""
        newline = "\r\n" if b"\r\n" in self.raw_xml else "\n"
        open(out + ".xml", "wb").write(bom + self.xml.replace("\r\n", "\n").replace("\n", newline).encode("utf-8"))
        if self.inside is not None:
            self._write_inside(out + ".ins")
