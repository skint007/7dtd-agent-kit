"""Design checks for a POI: the things a player notices that a load check never will.

The checks combine measurements of vanilla POIs with problems players spotted during walkthroughs.
  - furniture: chairs beside desks instead of at them, desks with their open side into a wall, wall furniture (file
    cabinets, single shelves, fridges, cupboards) standing in the open with nothing behind it, countertop/desk
    devices facing away from their desk or chair, resting props floating over empty air
  - lighting & stations: lamps left switched off (meta 0), live heat-generating player workstations/collectors
  - pacing: quiet rooms, encounter sizes and stash guards by tier
  - stairs: blocked approaches, missing landings, flights whose top step runs into a block face, flights whose bottom step
    hangs in the air, hollow stair shapes sitting on full cubes (a triangular notch shows on the side)
  - false floors (trap doors): a trap group that splits a floor with no way round it, so a careful player can't
    avoid it
  - dressing: matching appliances, picture density, floor debris and wall decor per room and overall
  - layout: rooms all cut to one size (a plan stamped from a grid of identical cells)
  - fences: visible gaps between a straight panel and a post
  - ground: unblended paving edges and raised parking stripes on asphalt
  - exterior wear: share of the outside surface made of destroyed/broken shapes, broken windows, lot debris
  - paint direction: banded paints (trim, baseboard, wainscot, garage door) run up a 1-wide column, where vanilla
    only ever runs them sideways; log and barricade-board paints up a free-standing post; banded paints on stair steps
  - posts and slabs: a narrow piece off the centre of a post's top, sticking up; blocks and props standing on a plate
    laid flat or a bottom half block, hovering over it
  - loot room: what closes it off (door kind, lock, key rack / switch) and how much of its wall is steel; a vault door
    or steel box in a POI whose theme isn't military, a bunker or a bank reads as out of place
  - gated doors: trigger channels fired by nothing or firing nothing, and key racks / switches that can only be
    reached through the door they open
  - built wrong (each found by a player walking a scripted POI): a rail between two cells of a catwalk, wreckage
    with its bulk toward open air, floor junk on stair steps, a hanging across a door, over shelves or off the
    hollow side of a half wall, on stair supports or under a cupboard, a blocked fridge, exposed toilets,
    stall gaps or cube dividers, indoor groups of park benches, a prop vanilla hangs standing on the floor, a modular closet
    piece out in a room, a window's side strip cut short by the crown moulding, a window hard against a door or
    a corner, a loot room whose sleeper volume
    reaches out into the corridor
  - loot spread: things to search lying about the rooms (trash piles, bags, clothes) against the vanilla band, the
    quest containers all set down beside the loot room's chest, more to search in the loot room than the tier
    has, and an infested quest with no cache
  - walked in game (layout.py): props in front of windows, hangings over doors, low clocks, stray exit signs,
    chain-link fences doubled or not joining at corners or gapped, doors with no wall or a way round, rooms
    filled wall to wall (solid shelving counted as furniture), a loot room reached from outside without going
    through the building; single doors set side by side, props in front of or hung on a door, blocks floating
    over a mat laid as a flat plate, bathrooms with no floor left, window openings mixing glass cubes and panes
  - detail: how much of the structure is plain cubes, overall and per part of the building (outside walls and
    their top and bottom courses, inside walls where they meet floor and ceiling, ceilings, roofs), how many
    shapes are in use, and whether windows are framed; each finding names what vanilla puts in that part

`design(cfg, prefab, tier)` returns the figures, the vanilla band and a list of findings with cells to look at.
"""

from __future__ import annotations

import json
import math
import re
import struct
from collections import Counter, deque
from pathlib import Path

from ..assemblies import game_class
from ..config import Config
from .analyze import PrefabError, _code_key, _game, _gamedata, _vanilla_stamp, find, vanilla_only, xml_props

# Block families, by name. Measured on v3.4 vanilla POIs (see references/poi-design.md).
DEBRIS = re.compile(r"^(garbage_decor|bloodDecor|glassBroken|rubble|cntTrashPile|rubbishDecor|newspaperDecor|glassDebris|gore|"
                    r"cntBookPile0|paperDecor|.*:woodDebris|.*Destroyed|terrDestroyed|cntCardboard)", re.I)
WALL_DECOR = re.compile(r"^(conduit|pipe|sign(?!Letter)|wallClock|wallMirror|picture|painting|poster|lightSconce|vent|cobweb|"
                        r"spiderWeb|fireExtinguisher|bulletin)", re.I)
AGAINST_WALL = re.compile(r"^(cntFileCabinet|cntBookShelfSingle|cntBookShelf(?!Double)|cntFridge|cntCupboard|cntLocker|"
                          r"cntGunSafe|cntDresser|cntWardrobe|cntMedicineCabinet)", re.I)
DESK = re.compile(r"^(cntDesk(?!Safe)|officeDesk|deskOffice|cntDeskWood)", re.I)
CHAIR = re.compile(r"^(officeChair|oldChair|chairWood|woodChair|chair\d|diningChair|metalChair)", re.I)
# Paints with a horizontal pattern (bands, boards, panels). Measured on all v3.4 vanilla prefabs: each runs as a
# 1-tall band along a wall hundreds of times and as a 1-wide vertical strip 0-6% of the time, so on a pillar or
# pilaster its bands stack up the column like a stack of plates.
HORIZONTAL_PAINTS = {39: "Cabinet_old_counter", 49: "Adobe_trim_white", 51: "Drywall_creme_baseboard", 57: "Corrugated_metal",
                     87: "Metal_plate_wall", 88: "Smokestack_red", 94: "Concrete_trim", 141: "Garage_door2",
                     177: "wainscotting_Red", 178: "wainscotting_Oak"}
# Banded paints vanilla runs up wall corners and door jambs (log ends, board ends) but never up a free-standing post:
# in v3.5, 16 is on 67 such strips in 19 POIs and 125 on 35 in 13, so as HORIZONTAL_PAINTS they would trip 22 of the
# 387 tier 1-3 quest POIs instead of 1. On a post with nothing full-width beside it they show flat logs or boards on
# a cube, and vanilla has none.
POST_PAINTS = {16: "Log_cabin", 125: "Wood_barricade"}
POST_PAINTS_VANILLA = "0 of 1,105 vanilla POIs"
# what vanilla paints on columns instead (pillar shapes and 1-wide strips): the default texture (paint 0), or
COLUMN_PAINTS = "76 concrete_wall, 161 Concrete_grey, 151 Concrete_white, 156 Concrete_red, 169 GraniteBlack, 118 oak"
# Loot containers that make a loot room: the editor's treasure-room set plus the classic stash pieces.
LOOT_ROOM = re.compile(r"(Safe|hardenedChest|cntLootChest|WeaponsBag|[Mm]unitions|ootlocker|AmmoPile|ammoPile|gunRack|armorRack|"
                       r"ammoDisplay|cntChest|cntWoodenChest|MedicLootPile|MedicalPile|FoodPile|cntQuestInfested)")
# Things to search that lie about a room instead of being furniture or part of the stash.
LOOSE_LOOT = re.compile(r"^cnt(Bags|TrashPile|ClothesPile|Cooler|BookPile|SportsBag|basketLaundry|Luggage|ShoesPile|Duffle|"
                        r"Backpack|Purse|Birdnest|TrashBox|CardboardBox)")
QUEST_LOOT = "cntQuestRandomLootHelper"    # the fetch satchel's spot when a quest picks it, a purse, pack or pile otherwise
BY_STASH = 6                               # cells from a stash container, a storey counting as four
STEEL_THEMES = re.compile(r"military|army|bunker|bombshelter|bank|prison|industrial|factory|police|lab", re.I)
GATE_SOURCES = re.compile(r"^(keyRack|powerSwitch|pushButtonSwitch)")
# Climbing direction of a stair shape per rotation 0-3 (0 climbs south / -z, then clockwise).
CLIMB = {0: (0, -1), 1: (-1, 0), 2: (0, 1), 3: (1, 0)}
# Rotation r of most furniture turns its back to this side (0 south, then clockwise).
BACK = {0: (0, -1), 1: (-1, 0), 2: (0, 1), 3: (1, 0)}


class _Grid:
    """The prefab with multi-block children expanded, plus per-name traits."""

    def __init__(self, cfg: Config, base: Path):
        import sys
        import numpy as np
        self.gd = _gamedata(cfg)        # sets SEVEN_DAYS_TO_DIE, which the scripts read on import
        from . import scripts
        if str(Path(scripts.__file__).parent) not in sys.path:     # the scripts import each other as top-level modules
            sys.path.insert(0, str(Path(scripts.__file__).parent))
        from .scripts.poi_edit import child_offset
        from .scripts.tts import Prefab, read_nim
        self.np = np
        self.base = base
        self.gd = _gamedata(cfg)
        _, self.nim = read_nim(str(base.with_name(base.name + ".blocks.nim")))
        p = Prefab(str(base.with_name(base.name + ".tts")))
        self.sx, self.sy, self.sz = p.sx, p.sy, p.sz
        self.raw = p.blocks
        self.density = p.density
        self.water = p.water
        self.damage = p.damage
        self.textures = p.textures
        self.tail = p.tail
        self.type = (p.blocks & 0xFFFF).astype(np.int64)
        self.rot = ((p.blocks >> 16) & 0x1F).astype(np.int64)
        child = (p.blocks & (1 << 30)) != 0
        self.type[child] = 0            # children are re-added from their parent below
        self.parent = {}                # child cell (x, y, z) -> parent cell
        self.shared = []                # cells two multi-blocks both take
        for z, y, x in np.argwhere(self.type != 0):
            n = self.name_id(int(self.type[z, y, x]))
            dim = self.gd.multidim(n) if n else None
            if not dim:
                continue
            r = int(self.rot[z, y, x])
            for ox in range(-(dim[0] // 2), round(dim[0] / 2 + 0.1)):
                for oy in range(dim[1]):
                    for oz in range(-(dim[2] // 2), round(dim[2] / 2 + 0.1)):
                        if (ox, oy, oz) == (0, 0, 0):
                            continue
                        d = child_offset((ox, oy, oz), r)
                        c = (int(x) + d[0], int(y) + d[1], int(z) + d[2])
                        if self.inb(*c):
                            parent = (int(x), int(y), int(z))
                            other = self.parent.setdefault(c, parent)
                            if other != parent:
                                # Vanilla trailer sections share the last row of child cells.
                                ox_, oy_, oz_ = other
                                if (n == self.name_id(int(self.type[oz_, oy_, ox_])) == "semiFlatbedFront"
                                        and r == self.rot[oz_, oy_, ox_] and abs(x - ox_) + abs(z - oz_) == 3):
                                    continue
                                self.shared.append(c)
        ins = base.with_name(base.name + ".ins")
        self.inside = np.zeros((self.sz, self.sy, self.sx), bool)
        if ins.is_file():
            d = ins.read_bytes()
            _, size = struct.unpack_from("<Bi", d, 0)
            bits = np.unpackbits(np.frombuffer(d[5:5 + size], "u1"), bitorder="little")[: self.sx * self.sy * self.sz]
            if bits.size == self.sx * self.sy * self.sz:
                self.inside = bits.astype(bool).reshape(self.sz, self.sy, self.sx)
        self._traits = {}
        self.yoffset = 0
        try:
            self.yoffset = int(float(xml_props(base).get("YOffset", "0")))
        except ValueError:
            pass

    def outside(self):
        """Cells of open air connected to the prefab's sides or top (closed doors and windows block it)."""
        if getattr(self, "_out", None) is not None:
            return self._out
        np = self.np
        open_ = np.zeros((self.sz, self.sy, self.sx), bool)
        for z in range(self.sz):
            for y in range(self.sy):
                for x in range(self.sx):
                    t = self.traits(self.name(x, y, z))
                    open_[z, y, x] = not self.inside[z, y, x] and not t["door"] and (t["kind"] == "air" or t["walk"])
        out = np.zeros_like(open_)
        q = deque()
        for z in range(self.sz):
            for y in range(self.sy):
                for x in range(self.sx):
                    if (x in (0, self.sx - 1) or z in (0, self.sz - 1) or y == self.sy - 1) and open_[z, y, x]:
                        out[z, y, x] = True
                        q.append((z, y, x))
        while q:
            z, y, x = q.popleft()
            for dz, dy, dx in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                a, b, c = z + dz, y + dy, x + dx
                if 0 <= a < self.sz and 0 <= b < self.sy and 0 <= c < self.sx and open_[a, b, c] and not out[a, b, c]:
                    out[a, b, c] = True
                    q.append((a, b, c))
        self._out = out
        return out

    def name_id(self, i):
        return self.nim.get(i, "")

    def inb(self, x, y, z):
        return 0 <= x < self.sx and 0 <= y < self.sy and 0 <= z < self.sz

    def name(self, x, y, z):
        if not self.inb(x, y, z):
            return ""
        c = self.parent.get((x, y, z))
        if c:
            x, y, z = c
        return self.name_id(int(self.type[z, y, x]))

    def traits(self, n):
        """kind: air, solid, model, terrain; plus flags."""
        if n not in self._traits:
            if not n or n == "air":
                t = dict(kind="air", walk=True, door=False, trap=False, ladder=False, stair=False, hollow=False, filler=False)
            else:
                p = self.gd.props(n)
                cls = p.get("Class", "") or ""
                shape = p.get("Shape", "")
                collide = p.get("Collide")
                if n.startswith("terr"):
                    kind = "terrain"
                elif shape == "ModelEntity":
                    kind = "model"
                else:
                    kind = "solid"
                walk = (cls == "Sleeper" or bool(DEBRIS.match(n)) and kind == "model" or p.get("IsTerrainDecoration") == "true"
                        or (collide is not None and "movement" not in collide) or WALL_DECOR.match(n) is not None
                        or cls == "Light" or "RailOnly" in n or n.endswith(":roadPaintDashCNTR"))   # edge rails: the cell itself can be stood in
                t = dict(kind=kind, walk=walk, door=p.get("BlockTag") == "Door" or "door" in n.lower() and cls != "TrapDoor",
                         trap=cls == "TrapDoor", ladder=cls == "Ladder", stair="stairs" in n.lower() and "Spiral" not in n,
                         hollow="stairsHollow" in n and "Filler" not in n,
                         filler="Filler" in n or "rampInclineFiller" in n)
            self._traits[n] = t
        return self._traits[n]

    def solid(self, x, y, z):
        """Something you can stand on (structural block, terrain, or a stair)."""
        t = self.traits(self.name(x, y, z))
        return t["kind"] in ("solid", "terrain") and not t.get("walk")

    def passable(self, x, y, z, doors=True):
        if not self.inb(x, y, z):
            return True
        t = self.traits(self.name(x, y, z))
        return t["walk"] or (doors and t.get("door")) or t.get("ladder", False)

    def shape_box(self, x, y, z):
        """(lo, hi, vol) of the shape block in a cell at its rotation, from the game's meshes (shapes.box), or None
        for air, props, terrain, a multi-block's other cells, a 45-degree turn or a shape the table lacks."""
        if not self.inb(x, y, z) or (x, y, z) in self.parent:
            return None
        n = self.name_id(int(self.type[z, y, x]))
        r = int(self.rot[z, y, x])
        if not n or n == "air" or r >= 24 or ":" not in n:
            return None
        cache = self.__dict__.setdefault("_boxes", {})
        if (n, r) not in cache:
            import shapes
            if not shapes.known(n):
                cache[n, r] = None
            else:
                lo, hi = shapes.box(n, r)
                cache[n, r] = (tuple(float(a) for a in lo), tuple(float(a) for a in hi), shapes.info(n).get("vol"))
        return cache[n, r]

    def full_width(self, x, y, z):
        """A shape that fills its cell's footprint and height with most of its volume: a cube, pillar100, cornerRound."""
        b = self.shape_box(x, y, z)
        return b is not None and all(b[0][i] <= 0.02 and b[1][i] >= 0.98 for i in range(3)) and (b[2] or 0) >= 0.6

    def surface_faults(self):
        """surfaces.faults of the prefab, worked out once."""
        if getattr(self, "_faults", None) is None:
            import surfaces
            self._faults = surfaces.faults(_WalkView(self))
        return self._faults

    def slab_gap(self, x, y, z):
        """How far below the cell's top a slab laid flat in it stops (a plate on the floor of its cell, a bottom half
        block: a filled shape over the whole footprint, from the floor up to 0.7 at most), or None for anything else."""
        b = self.shape_box(x, y, z)
        if b is None:
            return None
        lo, hi, vol = b
        size = [hi[i] - lo[i] for i in range(3)]
        if lo[1] < 0.05 and hi[1] <= 0.7 and size[0] >= 0.9 and size[2] >= 0.9 and vol and vol >= 0.8 * size[0] * size[1] * size[2]:
            return round(1 - hi[1], 2)
        return None


# --- checks ---------------------------------------------------------------------------------------

def _furniture(g: _Grid) -> tuple[dict, list]:
    np = g.np
    findings, stats = [], {}
    # desks: the cells each desk covers, and its user side (+z of the desk at rotation 0, turned)
    desks, desk_wall = {}, []
    for z, y, x in np.argwhere(g.type != 0):
        n = g.name_id(int(g.type[z, y, x]))
        if DESK.match(n) and (int(x), int(y), int(z)) not in g.parent:
            r = int(g.rot[z, y, x]) % 4
            cells = [(int(x), int(y), int(z))] + [c for c, par in g.parent.items() if par == (int(x), int(y), int(z))]
            user = {0: (0, 1), 1: (1, 0), 2: (0, -1), 3: (-1, 0)}[r]
            desks[(int(x), int(y), int(z))] = (cells, user)
            if (int(g.rot[z, y, x]) < 4
                    and all(g.solid(cx + user[0], cy, cz + user[1]) for cx, cy, cz in cells)
                    and not all(g.solid(cx - user[0], cy, cz - user[1]) for cx, cy, cz in cells)):
                desk_wall.append((int(x), int(y), int(z)))
    stats["desks_facing_wall"] = len(desk_wall)
    if desk_wall:
        findings.append(dict(check="desk-facing-wall", severity="warn", cells=desk_wall[:20],
                             message=f"{len(desk_wall)} desks have their open (sitting) side jammed against a solid wall "
                                     "(vanilla: 0.4%). Turn the desk so its open side faces the room and chair "
                                     "(furnish.desk or fronts.rot_facing)."))
    at, beside = 0, []
    for z, y, x in np.argwhere(g.type != 0):
        n = g.name_id(int(g.type[z, y, x]))
        if not CHAIR.match(n) or "Rail" in n:
            continue
        c = (int(x), int(y), int(z))
        near = None
        for dc, (cells, user) in desks.items():
            if any(abs(cx - c[0]) <= 1 and abs(cz - c[2]) <= 1 and cy == c[1] for cx, cy, cz in cells):
                near = (dc, cells, user)
                break
        if not near:
            continue
        _, cells, user = near
        long_side = any((cx + user[0], cz + user[1]) == (c[0], c[2]) or (cx - user[0], cz - user[1]) == (c[0], c[2])
                        for cx, _, cz in cells)
        if long_side:
            at += 1
        else:
            beside.append(c)
    stats["chairs_at_desks"] = at
    stats["chairs_beside_desks"] = len(beside)
    if beside and len(beside) > 0.15 * (at + len(beside)):
        findings.append(dict(check="chair-beside-desk", severity="warn",
                             message=f"{len(beside)} of {at + len(beside)} chairs next to a desk stand at its end or corner, not at "
                                     "its long side. Vanilla seats ~97% on a long side (mostly the open side, facing it); a desk "
                                     "at rotation r has its open side at +z turned by r.",
                             cells=beside[:20]))
    # wall furniture with nothing behind it
    free, total, pianos = [], 0, []
    for z, y, x in np.argwhere(g.type != 0):
        n = g.name_id(int(g.type[z, y, x]))
        if n == "piano" and (r := int(g.rot[z, y, x])) < 4 and (int(x), int(y), int(z)) not in g.parent:
            dx, dz = BACK[r]
            cells = [(int(x), int(y), int(z))] + [c for c, par in g.parent.items() if par == (int(x), int(y), int(z))]
            if any(c[1] == y and (c[0] + dx, c[1], c[2] + dz) not in cells
                   and (g.traits(m := g.name(c[0] + dx, c[1], c[2] + dz))["kind"] not in ("solid", "terrain")
                        or m.startswith("cnt")) for c in cells):
                pianos.append((int(x), int(y), int(z)))
        if not AGAINST_WALL.match(n):
            continue
        r = int(g.rot[z, y, x])
        if r > 3:
            continue
        total += 1
        dx, dz = BACK[r]
        behind = g.name(int(x) + dx, int(y), int(z) + dz)
        if g.traits(behind)["kind"] == "air":
            free.append((int(x), int(y), int(z), n))
    if pianos:
        findings.append(dict(check="piano-off-wall", severity="info", cells=pianos[:20],
                             message="Check the gap behind each upright piano. Place its back against the wall "
                                     "and leave space for a seat in front. A stage can be an exception."))
    stats["wall_furniture"] = total
    stats["wall_furniture_against_something_pct"] = round(100 * (total - len(free)) / max(1, total), 1)
    if total and len(free) > 0.15 * total:
        findings.append(dict(check="freestanding-wall-furniture", severity="warn",
                             message=f"{len(free)} of {total} file cabinets / single shelves / fridges / cupboards have open air "
                                     "behind them. Vanilla puts ~93% of them with their back to a wall or another piece "
                                     "(rotation r turns the back to south, west, north, east for r = 0..3).",
                             cells=[c[:3] for c in free[:20]]))
    return stats, findings


KNOCKED = re.compile(r"(?i)fallen|leaning|(?<!un)folded|broken")


def _bathrooms(g: _Grid, toilets, doors) -> tuple[dict, list]:
    """Look along a row of toilets for privacy and across each stall door for missing or bulky partitions."""
    import shapes
    from .facing import STEP
    exposed, gaps, cubes = set(), set(), set()

    def partition(a, y, c, along_x, jamb=None):
        # A post, or a panel turned across the stall, leaves the side open.
        for h in (y, y + 1):
            n = g.name(a, h, c)
            if not g.inb(a, h, c):
                return False
            px, py, pz = g.parent.get((a, h, c), (a, h, c))
            r = int(g.rot[pz, py, px])
            if n.startswith(("bathroomStallSupport", "bathroomStallWall")):
                runs_x = r % 2 == (1 if n == "bathroomStallWall" else 0)
                if runs_x != along_x:
                    return False
            elif not g.solid(a, h, c):
                return False
            elif shapes.known(n) and r < 24:
                lo, hi = shapes.box(n, r)
                axis = 0 if along_x else 2
                if hi[1] - lo[1] < 0.8:
                    return False
                if jamb:
                    # A continuous side wall can meet the door directly or via a narrow corner trim piece.
                    if hi[2 - axis] - lo[2 - axis] >= 0.8:
                        continue
                    if all(hi[i] >= 0.95 if sign > 0 else lo[i] <= 0.05 for i, sign in zip((0, 2), jamb)):
                        continue
                if hi[axis] - lo[axis] < 0.8:
                    return False
        return True

    def cube_divider(a, y, c, sx, sz):
        if not all(g.name(a, h, c).endswith(":cube") for h in (y, y + 1)):
            return False
        # A room wall meets a ceiling that continues over both stalls. A free-standing divider stops short.
        for h in range(y + 2, g.sy):
            if not g.solid(a, h, c):
                return True
            if g.solid(a + sx, h, c + sz) and g.solid(a - sx, h, c - sz):
                break
        return False

    for (x, y, z), front in toilets.items():
        dx, dz = STEP[front]
        between = []
        for distance in range(1, 4):
            other = (x + distance * dz, y, z - distance * dx)
            if other in toilets:
                if toilets[other] == front:
                    if not any(partition(*cell, along_x=bool(dx)) for cell in between):
                        exposed.update(((x, y, z), other))
                    cubes.update(cell for cell in between if cube_divider(*cell, dz, -dx))
                    # A missing door can leave a hole between a shared panel and its front post.
                    for a, _, c in between:
                        if (g.name(a, y, c) == "bathroomStallWall"
                                and not g.name(a + dx, y, c + dz).startswith("bathroomStallSupport")
                                and g.name(a + 2 * dx, y, c + 2 * dz).startswith("bathroomStallSupport")
                                and not partition(a + dx, y, c + dz, along_x=bool(dx))):
                            gaps.add((a + dx, y, c + dz))
                break
            between.append(other)

    for (x, y, z), r in doors.items():
        dx, dz = BACK[r]                                  # from the door towards the tank
        depth = next((d for d in (2, 1, 3) if (x + d * dx, y, z + d * dz) in toilets), 0)
        if depth:
            rear = (x + (depth + 1) * dx, y, z + (depth + 1) * dz)
            if not partition(*rear, along_x=bool(dz)):
                gaps.add(rear)
        for side in (-1, 1):
            sx, sz = side * dz, -side * dx
            neighbour = any(doors.get((x + k * sx, y, z + k * sz)) == r for k in (2, 3))
            for d in range(depth + 1):
                a, c = x + sx + d * dx, z + sz + d * dz
                # A room wall can close an end. Between stalls, a two-high stack of cubes is a bulky divider.
                along_x = bool(sx) if d == 0 else bool(dx)
                jamb = None
                if d == 0 and (not neighbour or g.solid(a, y + 2, c)) and partition(a + dx, y, c + dz, bool(dx)):
                    jamb = (dx - sx, dz - sz)
                if not partition(a, y, c, along_x, jamb):
                    # Vanilla pairs doors and sometimes leaves extra elbow room between the post and a side wall.
                    if d == 0 and doors.get((a, y, c)) == r:
                        break
                    if d == 0 or not partition(a + sx, y, c + sz, along_x):
                        gaps.add((a, y, c))
                elif neighbour and cube_divider(a, y, c, sx, sz):
                    cubes.add((a, y, c))
    findings = []
    if exposed:
        findings.append(dict(check="exposed-toilets", severity="warn", cells=sorted(exposed)[:20],
                             message=f"{len(exposed)} toilets sit side by side without a partition. Give each a private "
                                     "room or use furnish.stall_row against a solid wall."))
    if gaps:
        findings.append(dict(check="stall-gap", severity="warn", cells=sorted(gaps)[:20],
                             message=f"Gaps in bathroom stalls ({len(gaps)} cells). Fit bathroomStallSupport beside each "
                                     "door and run bathroomStallWall panels back to a solid wall behind the toilet."))
    if cubes:
        findings.append(dict(check="stall-cube-divider", severity="warn", cells=sorted(cubes)[:20],
                             message=f"Found {len(cubes)} full-block divider positions between stalls. Use bathroomStallWall "
                                     "and shared bathroomStallSupport pieces in furnish.stall_row."))
    return dict(exposed_toilets=len(exposed), stall_gaps=len(gaps), stall_cube_dividers=len(cubes)), findings


USER_DEVICES = re.compile(r"^(decoComputerMonitor|decoLaptop|radioHam|cntCashRegister|cntMicrowave|controlPanel)")
DESK_OPEN = {0: "north", 1: "east", 2: "south", 3: "west"}


def _facing(g: _Grid, view: _WalkView) -> tuple[dict, list]:
    """Props turned the wrong way, judged by each prop's own front (fronts.json): wall props (toilets, sinks, TVs,
    cabinets, hangings) with their front against a wall and their back to the room, countertop/desk devices facing
    away from their desk or chair, resting props floating over air, and seats beside a table that face another way."""
    import fronts
    import furnish
    from .facing import NOT_SEAT, SEAT, SIDES, STEP, TABLE
    toilets, stall_doors, low_medicine, blocked_fridges = {}, {}, [], []
    soil, beds, chairs, seat_cells, theater = [], [], {}, set(), {}
    devices, floating = [], []
    np = g.np
    backwards, away, wall_props, seats, on_floor, closets, in_open = [], [], 0, 0, [], 0, []

    def stand(x, y, z):                                    # a cell someone can stand in
        return g.inb(x, y, z) and g.passable(x, y, z) and g.passable(x, y + 1, z) and g.solid(x, y - 1, z)
    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        n = g.name_id(int(g.type[z, y, x]))
        r = int(g.rot[z, y, x])
        upright = r < 4 or 24 <= r <= 27                   # cardinal (0-3) and upright 45-degree diagonal (24-27)
        if (n == "terrDirt" and g.inside[z, y, x] and g.traits(g.name(x, y - 1, z))["kind"] == "solid"
                and g.name(x, y + 1, z).startswith(("planted", "tree", "grass"))
                and any(stand(x + dx, y, z + dz) for dx, dz in STEP.values())):
            soil.append((x, y, z))
        if g.traits(n)["kind"] != "model" and not CHAIR.match(n):     # woodChair1 and co. are block shapes
            continue
        if (x, y, z) not in g.parent and y > 0 and upright:
            if n.startswith("controlPanelTop"):
                # controlPanelTop01..07 sit on a base/counter or mount against a wall, never floating in mid-air
                if (g.traits(g.name(x, y - 1, z))["kind"] == "air"
                        and not any(g.solid(x + dx, y, z + dz) for dx, dz in STEP.values())):
                    floating.append((x, y, z, n))
            elif fronts.needs_support(n):
                tr = g.traits(n)
                if not (tr["door"] or tr["stair"] or tr["ladder"]
                        or (WALL_DECOR.match(n) and not n.startswith("pictureDesk"))):
                    bottom = [c for c in [(x, y, z), *view.children_of.get((x, y, z), ())] if c[1] == y]
                    if all(g.traits(g.name(cx, y - 1, cz))["kind"] == "air" for cx, _, cz in bottom):
                        floating.append((x, y, z, n))
        if n.startswith("cntModularCloset"):               # the inside of a reach-in closet: walls or more of it round it
            closets += 1
            if sum(1 for dx, dz in STEP.values() if g.solid(x + dx, y, z + dz)
                   or g.name(x + dx, y, z + dz).startswith("cntModularCloset")) < 3:
                in_open.append((x, y, z))
        # the floor, not a counter top or a ledge along a wall: someone could stand beside its footprint, level with
        # it, and nowhere beside it is the floor a step lower (and nothing underneath is a counter/cabinet/table)
        if (upright and (x, y, z) not in g.parent
                and (n.startswith(furnish.MEDICINE) or fronts.off_floor(n) and not fronts.FLOOR_EXEMPT.match(n))
                and g.solid(x, y - 1, z)):
            foot = [(x, y, z)] + [c for c in view.children_of.get((x, y, z), ()) if c[1] == y]
            foot_set = set(foot)
            perim = {(cx + dx, y, cz + dz) for cx, _, cz in foot for dx, dz in STEP.values()} - foot_set
            if (all(not fronts.is_not_floor(g.name(cx, y - 1, cz)) for cx, _, cz in foot)
                    and any(stand(px, y, pz) for px, _, pz in perim)
                    and not any(stand(px, y - 1, pz) for px, _, pz in perim)):
                if n.startswith(furnish.MEDICINE):
                    low_medicine.append((x, y, z))
                else:
                    on_floor.append((x, y, z, n))
        if r > 3:
            continue
        if n == "bathroomStallDoor":
            stall_doors[x, y, z] = r
        if SEAT.search(n) and not NOT_SEAT.search(n) and not KNOCKED.search(n):
            seat_cells.add((x, y, z))
        v = fronts.info(n)
        f = fronts.facing_at(n, r) if v else None
        if not f:
            continue
        if n.startswith(furnish.BEDS):
            cells = [(x, y, z), *view.children_of.get((x, y, z), ())]
            if not furnish.bed_backed(view, cells, f):
                beds.append((x, y, z))
        if n.startswith("theaterSeat"):
            theater[x, y, z] = f
        if n.startswith("cntToilet"):
            toilets[x, y, z] = f
        if n.startswith(furnish.FRIDGES) and furnish.fridge_blocked(view, x, y, z, f):
            blocked_fridges.append((x, y, z))
        if SEAT.search(n) and not NOT_SEAT.search(n):
            if KNOCKED.search(n):
                continue              # fallen / folded chairs lie any way
            if CHAIR.match(n) or n.startswith(("chairFolding", "chairCamping")):
                chairs[x, y, z] = f
            tables = [s for s in SIDES if TABLE.search(g.name(x + STEP[s][0], y, z + STEP[s][1]) or "")]
            if len(tables) == 1:
                seats += 1
                if tables[0] != f:
                    away.append((x, y, z, n))
            continue
        if USER_DEVICES.match(n):
            devices.append((x, y, z, n, f))
        fx, fz = STEP[f]
        front_wall, back_wall = g.solid(x + fx, y, z + fz), g.solid(x - fx, y, z - fz)
        if USER_DEVICES.match(n) and front_wall and not back_wall:
            wall_props += 1
            backwards.append((x, y, z, n))
            continue
        if (n.startswith("cntMicrowave") and not back_wall and not front_wall
                and (g.solid(x + fz, y, z - fx) or g.solid(x - fz, y, z + fx))):
            # microwaves face east at rotation 0, so a north-assuming table turns any variant 90 deg sideways into a wall
            wall_props += 1
            backwards.append((x, y, z, n))
            continue
        if v["basis"] != "wall" or (v.get("hug") or 0) < 0.9 or v.get("share", 0) < 0.9 or v.get("n", 0) < 20:
            continue                  # vanilla doesn't set it one way against a wall: nothing to judge by
        if front_wall or back_wall:
            wall_props += 1
            if front_wall and not back_wall:
                backwards.append((x, y, z, n))
    dev_away = []
    for x, y, z, n, f in devices:
        uc = g.parent.get((x, y - 1, z), (x, y - 1, z))
        un = g.name(*uc)
        if DESK.match(un):
            dr = int(g.rot[uc[2], uc[1], uc[0]])
            if dr < 4 and f != DESK_OPEN[dr]:
                dev_away.append((x, y, z, n))
        else:
            near_seats = [s for s, (dx, dz) in STEP.items() if (x + dx, y - 1, z + dz) in seat_cells]
            if len(near_seats) == 1 and f != near_seats[0]:
                dev_away.append((x, y, z, n))
    stats = {"wall_props": wall_props, "wall_props_backwards": len(backwards), "seats_at_tables": seats,
             "seats_facing_away": len(away), "hung_props_on_floor": len(on_floor), "floating_props": len(floating),
             "devices_facing_away": len(dev_away), "modular_closets": closets,
             "modular_closets_in_the_open": len(in_open)}
    bathroom_stats, findings = _bathrooms(g, toilets, stall_doors)
    stats.update(bathroom_stats, medicine_on_floor=len(low_medicine), blocked_fridges=len(blocked_fridges))
    tandem = []
    for (x, y, z), front in chairs.items():
        dx, dz = STEP[front]
        if chairs.get((x + dx, y, z + dz)) == front:
            tandem.append((x, y, z))
    # Fixed audience seating stands in rows: a run of four or more across, or a shorter run with another row a
    # few cells ahead or behind (raked and balcony rows sit a step or two higher, wider spaced).
    stray = []
    for (x, y, z), front in theater.items():
        dx, dz = STEP[front]
        run = 1
        for k in (-1, 1):
            i = 1
            while theater.get((x + k * i * dz, y, z - k * i * dx)) == front:
                run, i = run + 1, i + 1
        rows = any(theater.get((x + i * dx, y + k, z + i * dz)) == front for i in (-5, -4, -3, -2, 2, 3, 4, 5)
                   for k in (-2, -1, 0, 1, 2))
        if not (run >= 4 or run >= 2 and rows):
            stray.append((x, y, z))
    stats.update(beds_off_wall=len(beds), chairs_in_tandem=len(tandem), theater_seats=len(theater),
                 theater_seats_outside_rows=len(stray), indoor_dirt_piles=len(soil))
    if soil:
        findings.append(dict(check="indoor-crop-on-dirt", severity="warn", cells=soil[:20],
                             message=f"Exposed dirt under plants on an indoor floor ({len(soil)}). "
                                     "Use farmPlotBlockRaised for crops or a potted plant for decoration."))
    if beds:
        findings.append(dict(check="bed-off-wall", severity="warn", cells=beds[:20],
                             message=f"Beds with a gap behind the headboard ({len(beds)}). "
                                     "Use furnish.back_to and check both halves against the wall."))
    if tandem:
        findings.append(dict(check="chair-behind-chair", severity="warn", cells=tandem[:20],
                             message=f"Chairs facing straight into the next chair ({len(tandem)}). "
                                     "Leave legroom, face a table or remove an extra seat."))
    if stray:
        findings.append(dict(check="theater-seat-outside-rows", severity="info", cells=stray[:20],
                             message=f"Fixed seats outside closely spaced audience rows ({len(stray)}). "
                                     "Check for a stage or screen. Use movable seating elsewhere."))
    if blocked_fridges:
        findings.append(dict(check="fridge-blocked", severity="warn", cells=blocked_fridges[:20],
                             message=f"Blocked fridge fronts ({len(blocked_fridges)}). Leave a clear aisle "
                                     "one cell wide and two high between the fridge doors and the bar or counter."))
    if low_medicine:
        findings.append(dict(check="medicine-on-floor", severity="warn", cells=low_medicine[:20],
                             message=f"Medicine cabinets or pill cases at floor level ({len(low_medicine)}). Use "
                                     "furnish.back_to one cell higher, over a sink, counter or clear floor."))
    if in_open:
        findings.append(dict(check="closet-in-the-open", severity="warn",
                             message=f"{len(in_open)} of {closets} modular closet pieces stand out in a room. The block is "
                                     "the inside of a reach-in closet (a rail, a shelf, a hanger or a garment bag), and "
                                     "against an open wall it is a hanger floating in the bedroom. Vanilla has wall or "
                                     "another closet piece on three of its four sides in 395 of 409 placements. Build "
                                     "a recess for it (wing walls, a door or an open front), or use an armoire or a "
                                     "dresser; furnish.back_to refuses one with less than two.", cells=in_open[:20]))
    if on_floor:
        usual = {n: fronts.off_floor(n) for n in sorted({c[3] for c in on_floor})}
        findings.append(dict(check="prop-on-floor", severity="warn",
                             message=f"{len(on_floor)} props stand on the floor that vanilla keeps off it: " +
                                     "; ".join(f"{n} (on the floor in {v['floor']} of {v['n']} vanilla placements"
                                               f"{' of its model' if v.get('pooled') else ''}, usually "
                                               f"{v['usual']})" for n, v in list(usual.items())[:6]) +
                                     ". Countertop appliances (sinks, gas hobs, soda fountains, coffee makers, "
                                     "microwaves, cash registers, chem piles) belong on counters, horn speakers on walls "
                                     "and modular closets one cell up. Put each one where vanilla does; furnish.face and "
                                     "furnish.back_to refuse the floor for these (fronts.off_floor).",
                             cells=[c[:3] for c in on_floor[:20]], blocks=sorted(usual)))
    if floating:
        names = sorted({c[3] for c in floating})
        findings.append(dict(check="prop-floating", severity="warn",
                             message=f"{len(floating)} resting props float over empty air ({', '.join(names[:8])}"
                                     f"{', ...' if len(names) > 8 else ''}): vanilla rests these on a floor, counter, "
                                     "table, base or shelf in 99%+ of placements. Set them on a surface, or swap "
                                     "standing lanterns (lanternDecorLight*, lanternOld_01) for hanging (lanternOld_04) "
                                     "or wall-mounted (lanternOld_02/03) fixtures.",
                             cells=[c[:3] for c in floating[:20]], blocks=names))
    if dev_away:
        names = sorted({c[3] for c in dev_away})
        findings.append(dict(check="device-facing-away", severity="warn",
                             message=f"{len(dev_away)} monitors, laptops, radios, cash registers, microwaves or control "
                                     f"panels face away from the desk's open side or the chair beside them ({', '.join(names[:8])}): "
                                     "vanilla faces 99.7% of desk-top devices toward the desk's open side. Microwaves "
                                     "face east at rotation 0: place with furnish.face.",
                             cells=[c[:3] for c in dev_away[:20]], blocks=names))
    if backwards:
        findings.append(dict(check="prop-facing-wall", severity="warn",
                             message=f"{len(backwards)} of {wall_props} wall props face into or sideways against the wall. "
                                     "Props don't share a front (toilets, ATMs, wall clocks face south at "
                                     "rotation 0, microwaves face east, most others north): place them with "
                                     "furnish.back_to / fronts.rot_back_to, and check one with "
                                     "`7dtd-kit poi facing <block> --render x.png`.",
                             cells=[c[:3] for c in backwards[:20]], blocks=sorted({c[3] for c in backwards})))
    if away and len(away) > max(2, 0.2 * seats):
        findings.append(dict(check="seat-facing-away", severity="warn",
                             message=f"{len(away)} of {seats} seats next to a table face away from it (vanilla: ~6%). "
                                     "oldChair1 and bar stools face south at rotation 0, chairWood01 and office chairs "
                                     "north: use furnish.face / fronts.rot_facing.",
                             cells=[c[:3] for c in away[:20]], blocks=sorted({c[3] for c in away})))
    return stats, findings


FULL_BLOCKISH = re.compile(r"(Half|Quarter|Trim|Plate|Edge|pillar|pole|Pole|atwalk|Rail|plate|Bars|bars|Sign|sign|Frame)")


def _full_block(g: _Grid, x, y, z) -> bool:
    """A block a player can't walk through and can't step onto from a stair without jumping."""
    n = g.name(x, y, z)
    return g.solid(x, y, z) and not FULL_BLOCKISH.search(n.split(":")[-1])


def _stairs(g: _Grid, view: _WalkView) -> tuple[dict, list]:
    import furnish
    np = g.np
    blocked, gaps, walls = [], [], []
    out = g.outside()
    jump, hanging, notch = [], [], []
    flights = 0
    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        n = g.name_id(int(g.type[z, y, x]))
        t = g.traits(n)
        short = n.split(":")[-1]
        # block stairs only: wedges, ramps and spirals climb differently; thin metal stairs (1x2 models) land on a
        # catwalk in the cell above their top step
        if not t["stair"] or short.startswith(("wedge", "halfRamp")) or "Spiral" in short:
            continue
        thin = "RailingMetal" in short and "Hollow" not in short and "Filled" not in short or short.startswith("metalStairs")
        r = int(g.rot[z, y, x])
        if r > 3:
            continue
        dx, dz = CLIMB[r]
        ahead, ahead_up = g.name(x + dx, y, z + dz), g.name(x + dx, y + 1, z + dz)
        if thin and not g.traits(ahead)["stair"] and not g.traits(ahead_up)["stair"]:
            # top of a fire-escape flight: the catwalk cell ahead and one up is where the player steps off
            up = g.name(x + dx, y + 1, z + dz).split(":")[-1]
            if "atwalk" not in up and not furnish.standable(view, x + dx, y + 1, z + dz):
                walls.append((x, y, z))
        if not thin and not g.traits(ahead)["stair"] and not g.traits(ahead_up)["stair"]:
            # top step: the cell ahead at the same height should be the landing
            up = g.name(x + dx, y + 1, z + dz).split(":")[-1]
            if (g.solid(x + dx, y, z + dz) and not furnish.standable(view, x + dx, y + 1, z + dz)
                    and not up.startswith(("wedge", "ramp", "halfRamp")) and "atwalk" not in up):
                # A wall ahead is fine if a player can turn onto a landing or another flight.
                def side_exit(a, c):
                    if g.traits(g.name(a, y + 1, c))["stair"]:
                        return g.passable(a, y + 2, c) and g.passable(a, y + 3, c)
                    return (g.solid(a, y, c) and not g.traits(g.name(a, y, c))["stair"]
                            and furnish.standable(view, a, y + 1, c))
                if not any(side_exit(x + k * dz, z - k * dx) for k in (-1, 1)):
                    walls.append((x, y, z))
            elif g.passable(x + dx, y, z + dz) and _full_block(g, x + dx, y + 1, z + dz):
                jump.append((x, y, z))
            elif (g.passable(x + dx, y, z + dz) and g.passable(x + dx, y - 1, z + dz)
                  and _full_block(g, x + 2 * dx, y, z + 2 * dz)
                  and g.passable(x + 2 * dx, y + 1, z + 2 * dz)):
                gaps.append((x + dx, y, z + dz))
        bx, bz = x - dx, z - dz
        if not g.traits(g.name(bx, y - 1, bz))["stair"] and not g.traits(g.name(bx, y, bz))["stair"]:
            flights += 1
            if g.inb(bx, y, bz) and furnish.blocked_approach(view, bx, y, bz, furnish.fronts.SIDES[r]):
                blocked.append((bx, y, bz))
            # bottom step: is there anything to step up from? Only judged out of doors, where a hanging flight shows.
            if y > 1 and g.inb(bx, y, bz) and out[bz, y, bx] and g.passable(bx, y, bz):
                gap, yy = 0, y - 1
                if not g.solid(bx, y - 1, bz):
                    gap, yy = 1, y - 2            # no landing at all
                else:
                    yy = y - 2                    # a landing: how far above what's under it?
                while yy >= 0 and out[bz, yy, bx] and g.passable(bx, yy, bz) and not g.traits(g.name(bx, yy, bz))["ladder"]:
                    gap, yy = gap + 1, yy - 1
                if gap >= 2:                      # two or more empty cells under it: too high to climb onto
                    hanging.append((x, y, z))
        if t["hollow"] and y > 0 and g.traits(g.name(bx, y - 1, bz))["stair"]:
            below = g.name(x, y - 1, z)
            if below.endswith(":cube"):
                notch.append((x, y, z))
    findings = []
    if blocked:
        findings.append(dict(check="stair-bottom-blocked", severity="error", cells=blocked[:20],
                             message="Leave one clear cell with headroom before the first step across the full width of the stairs."))
    tops = set(walls)
    walls = [(x, y, z) for x, y, z in walls
             if not any(g.traits(g.name(x + a, y, z + c))["stair"] and int(g.rot[z + c, y, x + a]) == int(g.rot[z, y, x])
                        and (x + a, y, z + c) not in tops for a, c in ((1, 0), (-1, 0), (0, 1), (0, -1))
                        if g.inb(x + a, y, z + c) and CLIMB.get(int(g.rot[z, y, x])) not in ((a, c), (-a, -c)))]
    if walls:
        findings.append(dict(check="stair-top-blocked", severity="warn", cells=walls[:20],
                             message="The stairs end at a wall. Leave a landing ahead or to the side with two cells of headroom."))
    if gaps:
        findings.append(dict(check="stair-landing-gap", severity="warn", cells=gaps[:20],
                             message="A one-cell gap separates the top step from the deck. Extend the landing at the step's height."))
    if jump:
        findings.append(dict(check="stair-top-needs-jump", severity="error",
                             message=f"{len(jump)} flights end with the top step facing a block one higher: the player has to "
                                     "jump off the stair. The cell ahead of a stair's top step, at the same height, should be "
                                     "the landing block (a stair at y climbing onto a floor block at y).",
                             cells=jump[:20]))
    if hanging:
        findings.append(dict(check="stair-bottom-hangs", severity="warn",
                             message=f"{len(hanging)} flights start over thin air, or from an outdoor landing too high to climb onto. Fine if it reads "
                                     "as broken (collapsed lower flight, rubble below); otherwise bring the flight to a floor.",
                             cells=hanging[:20]))
    if len(notch) >= 4:
        findings.append(dict(check="hollow-stair-on-cube", severity="warn",
                             message=f"{len(notch)} hollow stairs sit on full cubes, which leaves a triangular notch on each "
                                     "step's side. Vanilla puts stairsFilledVerticalUV on cubes, or stairsHollow on "
                                     "rampInclineFiller.",
                             cells=notch[:20]))
    return dict(stair_flights=flights, blocked_stair_approaches=len(blocked), stair_landing_gaps=len(gaps)), findings


def _walk_level(g: _Grid, y: int, use_traps: bool):
    """Cells (x, z) you can stand in at height y (feet in y, floor at y-1)."""
    np = g.np
    ok = np.zeros((g.sz, g.sx), bool)
    for z in range(g.sz):
        for x in range(g.sx):
            if not (g.passable(x, y, z) and g.passable(x, y + 1, z)):
                continue
            under = g.name(x, y - 1, z)
            tr = g.traits(under)
            if tr["trap"]:
                ok[z, x] = use_traps
            elif g.solid(x, y - 1, z) or tr.get("ladder"):
                ok[z, x] = True
    return ok


def _components(ok):
    lab = {}
    k = 0
    for z0 in range(ok.shape[0]):
        for x0 in range(ok.shape[1]):
            if ok[z0, x0] and (x0, z0) not in lab:
                k += 1
                lab[(x0, z0)] = k
                q = deque([(x0, z0)])
                while q:
                    x, z = q.popleft()
                    for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        c = (x + dx, z + dz)
                        if 0 <= c[1] < ok.shape[0] and 0 <= c[0] < ok.shape[1] and ok[c[1], c[0]] and c not in lab:
                            lab[c] = k
                            q.append(c)
    return lab


def _traps(g: _Grid) -> tuple[dict, list]:
    np = g.np
    traps = [(int(x), int(y), int(z)) for z, y, x in np.argwhere(g.type != 0) if g.traits(g.name(int(x), int(y), int(z)))["trap"]]
    findings = []
    by_level = {}
    for c in traps:
        by_level.setdefault(c[1], []).append(c)
    for y, cells in by_level.items():
        walk_y = y + 1
        without = _components(_walk_level(g, walk_y, use_traps=False))
        with_ = _components(_walk_level(g, walk_y, use_traps=True))
        # group trap cells that touch each other
        groups, seen = [], set()
        tops = {(x, z) for x, _, z in cells}
        for t in tops:
            if t in seen:
                continue
            grp, q = [], deque([t])
            seen.add(t)
            while q:
                c = q.popleft()
                grp.append(c)
                for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nb = (c[0] + dx, c[1] + dz)
                    if nb in tops and nb not in seen:
                        seen.add(nb)
                        q.append(nb)
            groups.append(grp)
        for grp in groups:
            edge = {without[(x + dx, z + dz)] for x, z in grp for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1))
                    if (x + dx, z + dz) in without}
            xs_, zs_ = [x for x, _ in grp], [z for _, z in grp]
            span = min(max(xs_) - min(xs_), max(zs_) - min(zs_)) + 1
            if len(edge) >= 2 and span >= 3:            # one or two blocks across can be jumped
                joined = {with_.get(next(c for c, v in without.items() if v == e)) for e in edge}
                if len(joined) == 1:
                    xs = [x for x, _ in grp]
                    zs = [z for _, z in grp]
                    findings.append(dict(check="false-floor-unavoidable", severity="warn",
                                         message=f"The false floor at y {y} (x {min(xs)}..{max(xs)}, z {min(zs)}..{max(zs)}, "
                                                 f"{len(grp)} blocks) is the only way across that floor: a careful player who "
                                                 "spots it still has to step on it. Leave a ledge, a furniture edge or a "
                                                 "beam along one side so avoiding it is a choice.",
                                         cells=[(x, y, z) for x, z in grp[:12]]))
    return {"trap_floor_blocks": len(traps)}, findings


def _rooms_and_dressing(g: _Grid) -> dict:
    """Floor cells inside the building, debris on them, wall decor, and per-room counts (rooms = floor areas split by
    walls and doors at one height)."""
    np = g.np
    names = np.array([g.name_id(i) for i in range(min(max(g.nim), 0xFFFF) + 1)] if g.nim else [""], dtype=object)
    n_arr = names[g.type]
    for c, par in g.parent.items():
        x, y, z = c
        n_arr[z, y, x] = g.name(*par)
    is_debris = np.vectorize(lambda n: bool(n) and bool(DEBRIS.match(n)))(n_arr)
    is_wall = np.vectorize(lambda n: bool(n) and bool(WALL_DECOR.match(n)))(n_arr)
    is_loose = np.vectorize(lambda n: bool(n) and bool(LOOSE_LOOT.match(n))                  # the open and empty ones
                            and ("Helper" in n or bool(g.gd.props(n).get("Class"))))(n_arr)   # hold nothing
    solid = np.vectorize(lambda n: g.traits(n)["kind"] in ("solid", "terrain") and not g.traits(n)["walk"])(n_arr)
    below = np.zeros_like(solid)
    below[:, 1:, :] = solid[:, :-1, :]
    # inside: marked, or (in a prefab that marks only its floors, most marked cells solid) on a floor block marked
    # with nothing marked under it
    on_marked = np.zeros_like(solid)
    if g.inside.sum() and (g.inside & solid).sum() > 0.8 * g.inside.sum():
        air_marked = g.inside & ~solid             # under a roof slab, a room's marked air; under a floor, nothing
        on_marked[:, 1:, :] = g.inside[:, :-1, :] & solid[:, :-1, :]
        on_marked[:, 2:, :] &= ~air_marked[:, :-2, :]
        plate = np.zeros_like(solid)               # or a floor laid flat over the marked slab (not cladding a wall)
        for z, y, x in np.argwhere(solid):
            plate[z, y, x] = _lies_flat(n_arr[z, y, x], int(g.rot[z, y, x]))
        plated = np.zeros_like(solid)
        plated[:, 2:, :] = plate[:, 1:-1, :] & g.inside[:, :-2, :] & solid[:, :-2, :]
        plated[:, 3:, :] &= ~air_marked[:, :-3, :]
        on_marked |= plated
    floor = (g.inside | on_marked) & ~solid & below
    rooms, bench_groups = [], []
    has_benches = any(n.startswith("parkBench") for n in g.nim.values())
    for y in range(1, g.sy - 1):
        lvl = floor[:, y, :] & ~np.vectorize(lambda n: g.traits(n).get("door", False))(n_arr[:, y, :])
        if lvl.sum() < (3 if has_benches else 12):
            continue
        lab = _components(lvl)
        groups = {}
        for (x, z), k in lab.items():
            groups.setdefault(k, []).append((x, z))
        for cells in groups.values():
            if has_benches:
                benches = [(x, y, z) for x, z in cells if n_arr[z, y, x].startswith("parkBench")
                           and (x, y, z) not in g.parent]
                if len(benches) >= 3:
                    bench_groups.append(benches)
            if len(cells) < 16:
                continue
            deb = sum(1 for x, z in cells if is_debris[z, y, x])
            wd = sum(1 for x, z in cells for dy in (0, 1, 2) if y + dy < g.sy and is_wall[z, y + dy, x])
            pictures = [(x, h, z) for x, z in cells for h in range(y, min(y + 3, g.sy))
                        if (x, h, z) not in g.parent and n_arr[z, h, x].startswith(("picture", "painting"))
                        and not n_arr[z, h, x].startswith("pictureDesk")]
            xs = [c[0] for c in cells]
            zs = [c[1] for c in cells]
            sleepers = sum(n_arr[z, y, x].startswith("sleeper") for x, z in cells)
            rooms.append(dict(pictures=pictures, sleeper_sites=sleepers, y=y, x=(min(xs), max(xs)), z=(min(zs), max(zs)),
                              floor=len(cells), debris=deb, wall_decor=wd, _cells=cells))
    total_floor = int(floor.sum())
    return dict(floor_cells=total_floor, debris=int((floor & is_debris).sum()),
                wall_decor=int((g.inside & is_wall).sum()), loose_loot=int(is_loose.sum()),
                loose_loot_inside=int(((g.inside | on_marked) & is_loose).sum()),         # on a marked floor too
                quest_containers_inside=int(((g.inside | on_marked) & (n_arr == QUEST_LOOT)).sum()), rooms=rooms,
                bench_groups=bench_groups, _n=n_arr, _solid=solid,
                _levels=[y for y in range(1, g.sy - 1) if floor[:, y, :].sum() >= 12])   # floors cramped_rooms scans


def _lies_flat(n: str, r: int) -> bool:
    """A shape lying flat in its cell, a floor laid over a slab: any shape a quarter-block tall or less at its
    rotation (a plate, a quarter block), or a catwalk floor turned flat, railing or not (as the walker sees it)."""
    import shapes
    if re.match(r"(corrugatedMetal|steel)Shapes:catwalkV2|metalCatwalk", n) and "RailOnly" not in n:
        return r < 4
    if not n or not shapes.known(n) or r >= 24:     # a shape, or a block with its own (a metal catwalk deck)
        return False
    lo, hi = shapes.box(n, r)
    return hi[1] - lo[1] <= 0.25


def _raised_stripes(g: _Grid, y: int):
    """Repeated narrow runs on asphalt. A single plate or a continuous platform isn't a parking row."""
    from .scripts import shapes

    plates = set()
    for i, name in g.nim.items():
        if name.split(":")[-1] not in ("plate", "plateHalf", "plateQuarter"):
            continue
        for z, x in g.np.argwhere(g.type[:, y + 1, :] == i):
            x, z = int(x), int(z)
            if g.name(x, y, z) != "terrAsphalt":
                continue
            rot = int(g.rot[z, y + 1, x])
            if rot < 24 and shapes.box(name, rot)[1][1] < 0.2:
                plates.add((x, z))

    stripes = set()
    for dx, dz in ((1, 0), (0, 1)):
        # A crossbar can join the ends of the stripes. Start each run after it.
        narrow = {(x, z) for x, z in plates
                  if (x + dz, z + dx) not in plates and (x - dz, z - dx) not in plates}
        for x, z in narrow:
            if (x - dx, z - dz) in narrow:
                continue
            run = []
            while (x, z) in narrow:
                run.append((x, z))
                x, z = x + dx, z + dz
            if len(run) >= 3 and any(sum((a + gap * dz, b + gap * dx) in narrow for a, b in run) >= 3
                                     for gap in (-5, -4, -3, -2, 2, 3, 4, 5)):
                stripes.update(run)
    return [(x, y + 1, z) for x, z in sorted(stripes)]


def _ground_findings(g: _Grid) -> list:
    from .scripts import terrain

    y = terrain.ground_layer(g.yoffset, g.sy)
    findings = []
    edges = terrain.unblended(g.raw, g.density, g.nim, g.inside, g.gd, y, g.water)
    if edges:
        findings.append(dict(check="terrain-gap", severity="warn", cells=edges[:20],
                             message=f"{len(edges)} paving cells meet flat terrain at air density. The terrain "
                                     "can dip away from the edge. Run `poi edit blend-terrain <src> <out>`."))
    # Asphalt parking can be on a deck or in a part without a ground offset.
    asphalt = [i for i, name in g.nim.items() if name == "terrAsphalt"]
    levels = g.np.flatnonzero(g.np.isin(g.type[:, :-1, :], asphalt).any(axis=(0, 2)))
    stripes = [cell for level in levels for cell in _raised_stripes(g, int(level))]
    if stripes:
        findings.append(dict(check="raised-parking-stripes", severity="warn", cells=stripes[:20],
                             message=f"{len(stripes)} raised plates form parallel lines on asphalt. For parking "
                                     "use exterior.parking_row or concreteShapes:roadPaintDashCNTR with white paint."))
    return findings


def _exterior(g: _Grid, n_arr, solid) -> dict:
    np = g.np
    out = g.outside()
    adj = np.zeros_like(out)
    for ax in range(3):
        for s in (1, -1):
            adj |= np.roll(out, s, axis=ax)
    terr = np.vectorize(lambda n: bool(n) and n.startswith("terr"))(n_arr)
    ground = max(0, -g.yoffset)
    surf = solid & adj & ~terr
    surf[:, : ground + 1, :] = False
    worn = np.vectorize(lambda n: bool(n) and ("estroyed" in n or "Broken" in n))(n_arr)
    from .catalog import NOT_WINDOW                     # windowTrim, sills, blinds and curtains are not windows
    windows = np.vectorize(lambda n: bool(n) and "window" in n.lower() and not NOT_WINDOW.search(n))(n_arr) & adj
    broken_w = windows & np.vectorize(lambda n: bool(n) and ("Broken" in n or "Boarded" in n or "Empty" in n))(n_arr)
    is_debris = np.vectorize(lambda n: bool(n) and bool(DEBRIS.match(n)))(n_arr)
    return dict(surface=int(surf.sum()), surface_worn_pct=round(100 * float((surf & worn).sum()) / max(1, int(surf.sum())), 1),
                surface_damaged_pct=round(100 * float((surf & (g.damage > 0)).sum()) / max(1, int(surf.sum())), 1),
                windows=int(windows.sum()), windows_broken_or_boarded_pct=round(100 * float(broken_w.sum()) / max(1, int(windows.sum())), 1),
                lot_debris=int((out & is_debris).sum()))


FACE_DIR = {2: (0, 1), 3: (-1, 0), 4: (0, -1), 5: (1, 0)}      # paint byte -> outward direction (north, west, south, east)


def _letters_off_board(g: _Grid) -> tuple[dict, list]:
    """Sign letters with nothing at their back face. A `signLetter_*` shape is a thin cut-out against one face of its
    cell; the board behind it must reach that face. Vanilla mounts them on cubes, plates on the near side, bars,
    rails, trim and security grilles, all of which touch the shared face. A sheet standing at the far side of the
    next cell leaves the letters floating nearly a block off it (seen in game on a pole sign)."""
    from .scripts import shapes
    np = g.np
    ids = [i for i, n in g.nim.items() if ":signLetter" in n]
    if not ids:
        return {"sign_letters": 0, "sign_letters_off_board": 0}, []
    total, off = 0, []
    for z, y, x in np.argwhere(np.isin(g.type, ids)):
        x, y, z = int(x), int(y), int(z)
        n, r = g.name(x, y, z), int(g.rot[z, y, x])
        if r >= 24 or not shapes.known(n):
            continue
        lo, hi = shapes.box(n, r)
        if hi[2] - lo[2] < 0.15:
            back = "south" if lo[2] < 0.5 else "north"
        elif hi[0] - lo[0] < 0.15:
            back = "west" if lo[0] < 0.5 else "east"
        else:
            continue                                            # lying flat on a roof or a floor
        total += 1
        dx, dz = {"north": (0, 1), "south": (0, -1), "east": (1, 0), "west": (-1, 0)}[back]
        nx, nz = x + dx, z + dz
        if not (0 <= nx < g.sx and 0 <= nz < g.sz):
            off.append((x, y, z))
            continue
        nn = g.name(nx, y, nz)
        if nn == "air" or not nn:
            off.append((x, y, z))
            continue
        nr = int(g.rot[nz, y, nx])
        if not shapes.known(nn) or nr >= 24:
            continue                                            # a model or a full block: assume it reaches
        nlo, nhi = shapes.box(nn, nr)
        reaches = {"north": nlo[2] <= 0.05, "south": nhi[2] >= 0.95, "east": nlo[0] <= 0.05, "west": nhi[0] >= 0.95}[back]
        if not reaches:
            off.append((x, y, z))
    findings = []
    # vanilla: 2 of 679 letters in 97 POIs, both in one ruined skyscraper (remnant_skyscraper_04)
    if len(off) >= 3:
        findings.append(dict(check="sign-letters-off-board", severity="warn", cells=off[:20],
                             message=f"{len(off)} of {total} sign letters have nothing at their back: the board behind "
                                     "doesn't reach the face they sit on (a sheet or plate on the far side of the next "
                                     "cell, or air), so in game they float off it. Put the board's plate on the letters' "
                                     "side of its cell (details.put_toward(..., <letters' side>)) or use a full cube; "
                                     "vanilla mounts all but 2 of its 679 letters on something that touches them."))
    return {"sign_letters": total, "sign_letters_off_board": len(off)}, findings


def _paint_columns(g: _Grid) -> tuple[dict, list]:
    """Banded paints on 1-wide vertical strips (pilasters, pillars, door jambs 3+ tall)."""
    np = g.np
    faces = {}                                                  # (x, z, face) -> {y: paint}
    for z, y, x in np.argwhere(g.textures != 0):
        x, y, z = int(x), int(y), int(z)
        n = g.name(x, y, z)
        short = n.split(":")[-1]
        pillar = short in ("pillar100", "pillar50", "pillar100Centered", "pillar50Centered")
        # full cubes and thick pillars only: thin poles, ladders, bars and plates carry their own small-scale UVs,
        # and vanilla paints those with banded paints freely
        if not (short == "cube" or pillar) or (int(g.rot[z, y, x]) != 0 and not pillar):
            continue                                            # paint bytes are face-local; builders paint at rotation 0
        w = int(g.textures[z, y, x])
        for f, (dx, dz) in FACE_DIR.items():
            pnt = (w >> (8 * f)) & 0xFF
            if (pnt in HORIZONTAL_PAINTS or pnt in POST_PAINTS) and not g.solid(x + dx, y, z + dz):
                faces.setdefault((x, z, f), {})[y] = (pnt, pillar)

    def post(x, z, ys):                                         # nothing full-width beside it, all the way up
        return not any(g.full_width(x + dx, y, z + dz) for y in ys for dx, dz in FACE_DIR.values())
    strips = []
    for (x, z, f), ys in faces.items():
        lat = (1, 0) if f in (2, 4) else (0, 1)

        def banded_beside(y, pnt):
            for sgn in (1, -1):
                c = (x + sgn * lat[0], z + sgn * lat[1])
                if faces.get((c[0], c[1], f), {}).get(y, (None,))[0] == pnt:
                    return True
            return False
        run = []
        for y in sorted(ys) + [None]:
            if run and (y is None or y != run[-1] + 1 or ys[y][0] != ys[run[-1]][0]):
                pnt, pillar = ys[run[0]]
                column = sum(1 for yy in run if pillar or not banded_beside(yy, pnt))
                if len(run) >= 3 and column >= 2 * len(run) / 3 and (pnt in HORIZONTAL_PAINTS or post(x, z, run)):
                    strips.append((x, run[0], z, len(run), pnt))
                run = []
            if y is not None:
                run.append(y)
    columns = {}                                                # one entry per column, not per face
    for x, y, z, h, pnt in strips:
        columns.setdefault((x, z), (x, y, z, h, pnt))
    strips = list(columns.values())
    findings = []
    if len(strips) >= 2:                                        # a single one shows up in 2 of 106 vanilla tier 3 POIs
        used = sorted({p for *_, p in strips})
        names = {**HORIZONTAL_PAINTS, **POST_PAINTS}
        posts = [p for p in used if p in POST_PAINTS]
        findings.append(dict(check="banded-paint-on-column", severity="warn",
                             message=f"{len(strips)} pillars / pilasters / narrow strips 3+ tall are painted with a banded paint "
                                     f"({', '.join(f'{p} {names[p]}' for p in used)}). Its stripes run sideways, so up a "
                                     "column they stack like plates; vanilla never runs these paints vertically. Keep them for "
                                     f"horizontal bands (sills, slab edges, parapet caps) and paint columns with {COLUMN_PAINTS}, "
                                     "or the shape's own texture." +
                                     (f" {' and '.join(str(p) for p in posts)} only count{'s' if len(posts) == 1 else ''} on a "
                                      "free-standing post: vanilla runs "
                                      "them up wall corners and door jambs, where log and board ends belong, but never up a "
                                      f"post with no wall beside it ({POST_PAINTS_VANILLA}); for a timber post use 12 "
                                      "Wood_black or 11 Rough_cut_wood." if posts else ""),
                             cells=[(x, y, z) for x, y, z, *_ in strips[:20]]))
    return {"banded_columns": len(strips)}, findings


# Banded paints vanilla (almost) never puts on a stair's steps: of the paints in HORIZONTAL_PAINTS and POST_PAINTS,
# the ones on 4 or fewer stair cells' treads in all 1,105 v3.5 POIs. The rest of them (94 Concrete_trim,
# 49 Adobe_trim_white, 87 Metal_plate_wall, 51, 178, 39) are on dozens to hundreds of stair cells.
STAIR_BANDED = {16: "Log_cabin", 125: "Wood_barricade", 57: "Corrugated_metal", 88: "Smokestack_red",
                141: "Garage_door2", 177: "wainscotting_Red"}
STAIR_PAINTS = "11 Rough_cut_wood or 12 Wood_black on wood, 118 oak, 161 Concrete_grey, or the shape's own texture"
STAIR_BANDED_VANILLA = "12 stair blocks in all 1,105 POIs (this check trips 3 of them, 1 of the 387 tier 1-3 quest POIs)"


def _hung_off_ceiling(g: _Grid) -> tuple[dict, list]:
    """Ceiling fixtures with nothing to hang from. Vanilla hangs ceiling lights, pendant and industrial lamps, lantern
    4 and hanging ferns from something meeting the top of their cell in 97% or more of its placements (fronts.hangs).
    One with air over it, or a plate at the top of the cell above, hangs from nothing: a lantern put a cell below a
    lookout's ceiling showed its hook ending in mid-air in game."""
    from .scripts import fronts
    from .facing import _over
    np = g.np
    ids = [i for i, n in g.nim.items() if fronts.hangs(n)]
    if not ids:
        return {"hung_fixtures": 0, "hung_fixtures_off_ceiling": 0}, []
    total, off = 0, []
    for z, y, x in np.argwhere(np.isin(g.type, ids)):
        x, y, z = int(x), int(y), int(z)
        r = int(g.rot[z, y, x])
        if (x, y, z) in g.parent or not (r < 4 or 24 <= r <= 27):
            continue
        total += 1
        if _over(g, x, y, z) in ("air", "gap"):
            off.append((x, y, z))
    findings = []
    # vanilla: 4 of its 5,443 hung fixtures, in 2 of 1,105 POIs
    if off:
        findings.append(dict(check="hung-off-ceiling", severity="warn", cells=off[:20],
                             message=f"{len(off)} of {total} ceiling fixtures (ceiling lights, pendant lamps, lantern 4, "
                                     "hanging ferns) have nothing meeting the top of their cell: their hook or rod ends in "
                                     "the air. Put them in the cell right under the ceiling, or lay the plate above at the "
                                     "bottom of its cell."))
    return {"hung_fixtures": total, "hung_fixtures_off_ceiling": len(off)}, findings


def _ladder_over_stairs(g: _Grid) -> tuple[dict, list]:
    """A ladder or a rail of rungs in the cells someone walking up a flight passes through (the two cells over each
    step that aren't the stair's own). `ladderRails` doesn't stop movement, so the walk checks pass, but in game it
    stands across the stairway. Vanilla: 4 cells in 3 of 1,105 POIs."""
    np = g.np
    ids = [i for i, n in g.nim.items() if g.traits(n)["stair"]]
    if not ids:
        return {"ladders_over_stairs": 0}, []
    hits = []
    for z, y, x in np.argwhere(np.isin(g.type, ids)):
        x, y, z = int(x), int(y), int(z)
        n = g.name(x, y, z)
        short = n.split(":")[-1]
        if (x, y, z) in g.parent or short.startswith(("wedge", "halfRamp")) or "Spiral" in short:
            continue
        own = lambda c: g.parent.get(c) == (x, y, z)        # noqa: E731
        if g.traits(g.name(x, y + 1, z))["stair"] and not own((x, y + 1, z)):
            continue                                        # a block under the flight, not a step
        if not any(g.traits(g.name(x + a, y + b, z + c))["stair"] and g.parent.get(q, q) != (x, y, z)
                   for a, c in ((1, 0), (-1, 0), (0, 1), (0, -1)) for b in (1, -1)
                   for q in [(x + a, y + b, z + c)] if g.inb(*q)):
            continue                                        # a lone stair block used as a shape
        for k in (1, 2):
            c = (x, y + k, z)
            if not g.inb(*c) or own(c):
                continue
            an = g.name(*c)
            if g.traits(an)["ladder"] or "ladder" in an.split(":")[-1].lower():
                hits.append(c)
    findings = []
    if hits:
        findings.append(dict(check="ladder-over-stairs", severity="warn", cells=sorted(set(hits))[:20],
                             message=f"{len(set(hits))} ladders or rung rails stand in the space over a flight's steps, "
                                     "across the way up. Keep the two cells over every step clear of them."))
    return {"ladders_over_stairs": len(set(hits))}, findings


def _stair_paint(g: _Grid) -> tuple[dict, list]:
    """Stair shapes whose steps carry a banded paint: its planks or stripes don't follow the steps and stack up
    the flight instead. The steps are the shape's top and front faces (paint slots are the block's own faces)."""
    import shapes
    np = g.np
    cells = []
    for i, n in g.nim.items():
        short = n.split(":")[-1]
        if not short.startswith("stairs") or "Spiral" in short or not shapes.known(n):
            continue
        front = shapes.info(n).get("front")
        if front not in shapes.SIDES:
            continue
        slots = (0, shapes.COVER.index(front))                 # paint slots run in COVER order: top first
        for z, y, x in np.argwhere((g.type == i) & (g.textures != 0)):
            w = int(g.textures[z, y, x])
            used = {(w >> (8 * s)) & 0xFF for s in slots} & set(STAIR_BANDED)
            if used:
                cells.append((int(x), int(y), int(z), min(used)))
    findings = []
    if len(cells) >= 2:
        used = sorted({p for *_, p in cells})
        findings.append(dict(check="banded-paint-on-stairs", severity="warn", cells=[c[:3] for c in sorted(cells)[:20]],
                             message=f"{len(cells)} stair blocks carry a banded paint on their steps "
                                     f"({', '.join(f'{p} {STAIR_BANDED[p]}' for p in used)}). Its planks or stripes don't "
                                     f"follow the steps; they stack up the flight. Vanilla puts these paints on the steps of {STAIR_BANDED_VANILLA}. "
                                     f"Paint stairs with {STAIR_PAINTS}."))
    return {"banded_stair_cells": len(cells)}, findings


CAP_OFF = 0.15                  # a piece whose footprint's centre is this far from its cell's centre is off-centre
# Caps are building pieces (the shape menu's Basic, Square, Round and Poles), not windows, trim, rails, ladders or wreckage.
CAP_CATS, NOT_CAP_CATS = {"Basic", "Square", "Round", "Poles"}, {"Windows", "Trim", "Catwalks", "Destruction", "Deco",
                                                                 "Letters", "Stairs", "Construction"}
STEP4 = ((1, 0, "east", "west"), (-1, 0, "west", "east"), (0, 1, "north", "south"), (0, -1, "south", "north"))
POST_CAP_VANILLA = ("11 of 1,105 POIs have one (1 of the 387 tier 1-3 quest POIs). Masts, antennas and railings don't "
                    "count: they stand more than two pieces tall, or join the pieces beside them")


def _post_caps(g: _Grid) -> tuple[dict, list]:
    """A narrow, off-centre piece (or a short stack of pieces with one) standing on top of a post: a column two or
    more cells tall of full-width blocks, on its own or in a pier of up to four, with nothing over the piece and
    nothing beside it that it joins. A pole in a corner of a post's top reads as a stray piece left behind."""
    import shapes
    np = g.np

    def piece(c):
        cats = set((shapes.info(g.name(*c)).get("cat") or "").split(","))
        return bool(cats & CAP_CATS) and not cats & NOT_CAP_CATS

    def wide(b):
        return b[1][0] - b[0][0] >= 0.9 and b[1][2] - b[0][2] >= 0.9

    def loose(b):                                          # neither covers the post nor shares its centre
        lo, hi, _ = b
        return not wide(b) and max(abs((lo[0] + hi[0]) / 2 - 0.5), abs((lo[2] + hi[2]) / 2 - 0.5)) >= CAP_OFF

    def joined(c):                                         # touches a neighbour's face with its own, or a full block
        n, r = g.name(*c), int(g.rot[c[2], c[1], c[0]])
        for dx, dz, side, back in STEP4:
            o = (c[0] + dx, c[1], c[2] + dz)
            if g.full_width(*o):
                return True
            if g.shape_box(*o) and shapes.covers(n, r, side) > 0.02 and \
                    shapes.covers(g.name(*o), int(g.rot[o[2], o[1], o[0]]), back) > 0.02:
                return True
        return False

    def pier(x, y, z):                                     # the full-width cells round the post's top, up to five
        seen, todo = {(x, z)}, [(x, z)]
        while todo and len(seen) <= 4:
            a, c = todo.pop()
            for dx, dz, *_ in STEP4:
                o = (a + dx, c + dz)
                if o not in seen and g.full_width(o[0], y, o[1]):
                    seen.add(o)
                    todo.append(o)
        return len(seen)
    caps = []
    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        if y < 2:
            continue
        b = g.shape_box(x, y, z)
        if b is None or b[0][1] >= 0.05 or g.full_width(x, y, z) or not (g.full_width(x, y - 1, z)
                                                                          and g.full_width(x, y - 2, z)):
            continue
        stack, top = [(x, y, z)], y + 1
        while len(stack) < 3 and g.shape_box(x, top, z) and not g.full_width(x, top, z):
            stack.append((x, top, z))
            top += 1
        above = g.name(x, top, z)
        if len(stack) > 2 or above and above != "air":
            continue                                       # a mast, or a post head under a roof or a beam
        boxes = [g.shape_box(*c) for c in stack]
        stray = [i for i, bx in enumerate(boxes) if loose(bx)]
        if not stray or any(wide(bx) for bx in boxes[stray[0] + 1:]):
            continue                                       # nothing loose, or a plate laid over it: a roof's support
        if not all(piece(c) for c in stack) or any(joined(c) for c in stack):
            continue
        if pier(x, y - 1, z) > 4:
            continue                                       # the top of a wall, not a post
        caps.append((x, y, z, "+".join(g.name(*c).split(":")[-1] for c in stack)))
    findings = []
    if caps:
        names = sorted({c[3] for c in caps})
        findings.append(dict(check="post-cap-off-centre", severity="warn", cells=[c[:3] for c in caps[:20]],
                             message=f"{len(caps)} posts have a narrow piece off the centre of their top, standing in the "
                                     f"open ({', '.join(names[:6])}{', ...' if len(names) > 6 else ''}). Seen from the "
                                     "ground it is a stray piece sticking up, off the post under it. Finish a post flush "
                                     "with a full-width piece (pillar100, a cube) or a centred one, or leave the cap off. "
                                     f"Vanilla: {POST_CAP_VANILLA}.", blocks=names))
    return {"off_centre_post_caps": len(caps)}, findings




FLOAT_GAP = 0.3                 # a slab whose top is this far under its cell's top leaves a gap you see
OFF_WALL_VANILLA = "64 of 1,105 POIs have any (30 of the 387 tier 1-3 quest POIs)"
FLOAT_VANILLA = ("98 of 1,105 POIs have a block, three props on a slab or one hovering prop like this (39 of the 387 "
                 "tier 1-3 quest POIs), most of them bird nests, loot piles, mattresses, cans and potted plants")


def _on_slabs(g: _Grid, view: _WalkView) -> tuple[dict, list]:
    """Blocks standing on a slab laid flat (a plate on the floor of its cell, a bottom half block) that rests on
    something, with the gap between them open to one side: the block stands on its cell's floor, the slab's top is
    FLOAT_GAP or more lower, so it hovers. Shape blocks count when neither they nor anything solid they touch at
    their level stands on a full block (a stamped part's pieces left over a roof's plates, not a wall built over a
    sill); props when vanilla always rests them on something."""
    import fronts
    np = g.np

    def carried(x, y, z):                                  # something solid under it that isn't a low slab
        return g.solid(x, y - 1, z) and g.slab_gap(x, y - 1, z) is None

    def free(x, y, z):                                     # the piece and the solid blocks it touches at its level
        seen, todo = {(x, z)}, [(x, z)]
        while todo:
            a, c = todo.pop()
            if carried(a, y, c):
                return False
            for dx, dz, *_ in STEP4:
                o = (a + dx, c + dz)
                if o not in seen and g.solid(o[0], y, o[1]):
                    seen.add(o)
                    if len(seen) > 16:
                        return False
                    todo.append(o)
        return True

    def over_gap(x, y, z):
        gap = g.slab_gap(x, y - 1, z)
        if gap is None or gap < FLOAT_GAP or not g.solid(x, y - 2, z):
            return None                                    # a slab over nothing is a ceiling's finish
        if all(carried(x + dx, y, z + dz) for dx, dz, *_ in STEP4 if g.inb(x + dx, y - 1, z + dz)):
            return None                                    # the gap is closed in on every side (slabs beside it don't)
        return gap
    blocks, props = [], []
    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        if y < 2 or (x, y, z) in g.parent or over_gap(x, y, z) is None:
            continue
        n = g.name_id(int(g.type[z, y, x]))
        b = g.shape_box(x, y, z)
        key = n.split(":")[-1].lower()
        if b is not None:
            if b[0][1] < 0.05 and "rail" not in key and "baluster" not in key and free(x, y, z):   # rails: on-flat-plate
                blocks.append((x, y, z, n))
        elif (g.traits(n)["kind"] == "model" and fronts.needs_support(n) and not g.traits(n)["door"]
              and not WALL_DECOR.match(n)):
            bottom = [c for c in [(x, y, z), *view.children_of.get((x, y, z), ())] if c[1] == y]
            if all(over_gap(*c) is not None for c in bottom):
                props.append((x, y, z, n))
    # props against the measured surface, whatever its shape: a lantern over a roof's slope, a till on a half block
    low = [(*c, n) for c, n, _under, _gap in g.surface_faults()["hovering"]]
    props = props if len(props) >= 3 else []            # vanilla leaves the odd bag or nest on a plate floor or a half block
    sure = bool(blocks or props or any(fronts.rests(c[3]) for c in low))
    props += [c for c in low if c not in props]
    found = blocks + props
    findings = []
    if found:
        names = sorted({c[3].split(":")[-1] for c in found})
        what = " and ".join(f"{k} {w}" for k, w in ((len(blocks), "blocks"), (len(props), "props")) if k)
        findings.append(dict(check="floating-on-slab", severity="warn" if sure else "info", cells=[c[:3] for c in found[:20]],
                             message=f"{what} stand on something that doesn't reach the top of its cell: a "
                                     "plate laid flat, a bottom half block, a roof's slope "
                                     f"({', '.join(names[:6])}{', ...' if len(names) > 6 else ''}). Each stands "
                                     "on the floor of its own cell, and the slab under it stops short of that, so it "
                                     "hovers over the slab with a gap you can see from the side. Take the slab out under "
                                     "it, swap it for a full block or a half block turned to the top of its cell, or "
                                     "set the piece in the slab's cell (Builder.stamp with replace=True puts a part's "
                                     "base there). furnish.face and back_to refuse a prop there; surfaces.under_gap "
                                     f"measures one. Vanilla: {FLOAT_VANILLA}.",
                             blocks=names))
        if not sure:
            findings[-1]["message"] += (" These are only bags, piles and small things, which vanilla leaves hovering in one "
                                        "POI in six.")
    return {"blocks_on_slabs": len(blocks), "props_on_slabs": len(props), "props_hovering": len(low)}, findings


def _trigger_records(g: _Grid) -> dict:
    """{cell: {fires, by, unlock}} from the .tts tail (tile entities first, then BlockTrigger records)."""
    d, out = g.tail, {}
    try:
        n, = struct.unpack_from("<h", d, 0)
        pos = 2
        for _ in range(n):
            ln, = struct.unpack_from("<h", d, pos)
            pos += 3 + ln
        if pos + 2 > len(d):
            return out
        n, = struct.unpack_from("<h", d, pos)
        pos += 2
        for _ in range(n):
            ln, = struct.unpack_from("<h", d, pos)
            x, y, z = struct.unpack_from("<iii", d, pos + 2)
            rec = d[pos + 14:pos + 14 + ln]
            pos += 14 + ln
            ver, = struct.unpack_from("<H", rec, 0)
            q, lists = (3 if ver >= 2 else 2), []
            for _ in range(3):
                c = rec[q]
                lists.append(list(rec[q + 1:q + 1 + c]))
                q += 1 + c
            unlock = ver >= 5 and bool(rec[q + (ver >= 3) + (ver >= 4)])
            out[(x, y, z)] = dict(fires=lists[0], by=lists[1], unlock=unlock)
    except (struct.error, IndexError):
        pass
    return out


class _WalkView:
    """The grid as furnish.walk sees a Builder."""

    def __init__(self, g: _Grid):
        self.g, self.game = g, g.gd
        self.sx, self.sy, self.sz = g.sx, g.sy, g.sz
        self.reserved = g.parent
        self.children_of = {}
        for c, par in g.parent.items():
            self.children_of.setdefault(par, []).append(c)

    def inb(self, x, y, z):
        return self.g.inb(x, y, z)

    def name(self, x, y, z):
        # furnish.kind treats the upper half of a stair railing as headroom.
        if (x, y, z) in self.reserved:
            return "child"
        return self.g.name(x, y, z) or "air"

    def rot(self, x, y, z):
        return int(self.g.rot[z, y, x])


def _xml_channels(g: _Grid) -> tuple[set, set]:
    """Channels fired by trigger volumes and listened on by sleeper volumes (prefab XML)."""
    props = xml_props(g.base)
    nums = lambda v: {int(t) for t in re.findall(r"\d+", v or "")}
    return nums(props.get("TriggerVolumeTriggers")), nums(props.get("SleeperVolumeTriggeredBy"))


def _gates(g: _Grid, recs: dict) -> tuple[dict, list, dict]:
    xml_fires, xml_heard = _xml_channels(g)
    fired = {i for r in recs.values() for i in r["fires"]} | xml_fires
    heard = {i for r in recs.values() for i in r["by"]} | xml_heard
    findings = []
    loose = [c for c, r in recs.items() if set(r["fires"]) - heard or set(r["by"]) - fired]
    if loose:
        findings.append(dict(check="trigger-unwired", severity="warn",
                             message=f"{len(loose)} trigger records fire a channel nothing listens on, or listen on one nothing "
                                     "fires (blocks, trigger volumes and sleeper volumes counted). A key rack or switch then "
                                     "does nothing, or its door can never open. (Some vanilla POIs carry such leftovers.)",
                             cells=loose[:20]))
    gates, by_source = {}, {}
    for c, r in recs.items():
        if r["unlock"] and r["fires"] and GATE_SOURCES.match(g.name(*c)):
            for c2, r2 in recs.items():
                if c2 != c and set(r["fires"]) & set(r2["by"]) and g.traits(g.name(*c2))["door"]:
                    gates[c2] = c
                    by_source.setdefault(c, []).append(c2)
    rally = next(((int(x), int(y), int(z)) for z, y, x in g.np.argwhere(g.type != 0)
                  if g.name_id(int(g.type[z, y, x])) == "questRallyMarker"), None)
    if by_source and rally:
        import sys
        from . import scripts
        if str(Path(scripts.__file__).parent) not in sys.path:
            sys.path.insert(0, str(Path(scripts.__file__).parent))
        import furnish
        view = _WalkView(g)
        # A key locked in behind its own door: with the doors this source opens shut (every other door open, as a
        # player can break those), the source is out of reach. Exit shortcuts (key at the end, door by the entrance)
        # pass, since the rest of the route still gets there.
        stuck = [src for src, doors in by_source.items()
                 if not furnish._reaches(view, furnish.walk(view, rally, closed=doors), src)]
        if stuck:
            findings.append(dict(check="gate-key-behind-its-door", severity="info",
                                 message=f"The walker cannot reach {len(stuck)} door controls with their doors closed. "
                                         "Check that the player can reach the control by another route before opening "
                                         "the shortcut. Try furnish.walk(gates=...) in the build.",
                                 cells=stuck[:20]))
    return {"gated_doors": len(gates), "door_controls": len(by_source)}, findings, gates


def _loot_room(g: _Grid, gates: dict) -> dict | None:
    """The biggest cluster of stash containers and what closes off the room it stands in."""
    cells = []
    for z, y, x in g.np.argwhere(g.type != 0):
        n = g.name_id(int(g.type[z, y, x]))
        if LOOT_ROOM.search(n) or "SC_treasureRoom" in g.gd.props(n).get("FilterTags", ""):
            cells.append((int(x), int(y), int(z)))
    if not cells:
        return None
    left, best = set(cells), []
    while left:
        grp = [left.pop()]
        q = list(grp)
        while q:
            c = q.pop()
            near = [o for o in left if max(abs(o[0] - c[0]), abs(o[1] - c[1]), abs(o[2] - c[2])) <= 3]
            for o in near:
                left.discard(o)
                grp.append(o)
                q.append(o)
        if len(grp) > len(best):
            best = grp
    y0 = min(c[1] for c in best)
    seen, q = set(), deque()
    for x, y, z in best:
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            c = (x + dx, y, z + dz)
            if g.inb(*c) and g.passable(*c, doors=False) and c not in seen:
                seen.add(c)
                q.append(c)
    doors, walls = {}, Counter()
    escaped = False
    while q:
        c = q.popleft()
        # A large warehouse can still be enclosed. Stop only when the flood reaches open space at the edge.
        if c[0] in (0, g.sx - 1) or c[2] in (0, g.sz - 1) or c[1] == g.sy - 1:
            escaped = True
            break
        for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            nb = (c[0] + d[0], c[1] + d[1], c[2] + d[2])
            if not g.inb(*nb) or nb in seen or not y0 <= nb[1] <= y0 + 3:
                continue
            nm = g.name(*nb)
            t = g.traits(nm)
            real_door = t["door"] and not re.search(r"[dD]oorTrim|^cnt|^fake|^shutters|Cabinet", nm.split(":")[-1])
            if real_door:
                par = g.parent.get(nb, nb)
                v = int(g.raw[par[2], par[1], par[0]])
                doors[par] = dict(name=nm, locked=bool((v >> 22) & 4), gated=par in gates)
            elif g.passable(*nb, doors=False) or re.search(r"[dD]oorTrim", nm):     # door frames are walked through
                seen.add(nb)
                q.append(nb)
            elif d[1] == 0 and nm:
                walls[g.gd.props(nm).get("Material", "?")] += 1
    steel = sum(v for k, v in walls.items() if re.search(r"steel|metal", k, re.I))
    xs, zs = [c[0] for c in seen] or [best[0][0]], [c[2] for c in seen] or [best[0][2]]
    tops = []                                              # the flood stops four cells up; a tall room goes on to its ceiling
    for x, y, z in (c for c in seen if c[1] == y0):
        while y + 1 < g.sy and g.passable(x, y + 1, z, doors=False):
            y += 1
        tops.append(y)
    ceiling = sorted(tops)[len(tops) // 2] if tops else y0
    # Tall courtyard walls can contain the four-layer flood even when most columns reach the sky.
    escaped = escaped or ceiling == g.sy - 1
    ys = [c[1] for c in seen] + [ceiling]
    hero = [c for c in cells if "LootChestHero" in g.name(*c)]      # the stash, wherever the biggest cluster is
    return dict(containers=len(best), at=best[0], stash=sorted(set(best) | set(hero)), _cells=seen, room_cells=len(seen), open=escaped, doors=list(doors.values()),
                steel_wall_pct=round(100 * steel / max(1, sum(walls.values()))),
                extent=dict(x=(min(xs), max(xs)), z=(min(zs), max(zs)), y=(min(ys), max(ys))))


SLEEPER_TRIGGER = ("active", "passive", "attack", "trigger", "wander")
# Share of "active" sleeper volumes among those that spawn anyone (passive left out) in V3.5 clear POIs with at
# least four: (75th, 90th percentile). Tiers 1-3 reach 100% at the 90th, so only 4 and 5 are checked.
ACTIVE_SHARE = {4: (0.80, 0.93), 5: (0.56, 0.69)}
SPILL_LAYERS = 3       # a loot room's sleeper box reaching this many layers past its own floor and ceiling slabs
                       # covers the room above or below (vanilla tier 3-5: 4 of 91 loot rooms)


def _loot_volume(props: dict, loot: dict, g: _Grid | None = None) -> dict | None:
    """The sleeper volume the loot room lies in: how it wakes, and how much of its box lies outside the room.
    A volume wakes when a player steps into its box or makes a noise inside it, so a box that also covers the
    corridor or antechamber wakes the loot room from out there."""
    if not props.get("SleeperVolumeStart"):
        return None
    starts = [tuple(int(v) for v in s.split(",")) for s in props["SleeperVolumeStart"].split("#")]
    sizes = [tuple(int(v) for v in s.split(",")) for s in props.get("SleeperVolumeSize", "").split("#") if s.strip()]
    flags = [int(x, 16) for x in props.get("SleeperVolumeFlags", "").split(",") if x.strip()]
    fired = [x.strip() for x in props.get("SleeperVolumeTriggeredBy", "").split("#")]

    def contains(i, cell):
        return all(starts[i][k] <= cell[k] < starts[i][k] + sizes[i][k] for k in range(3))

    indices = range(min(len(starts), len(sizes)))
    if loot.get("open"):
        # There is no reliable room boundary outdoors. Match the stash itself, without a spill estimate.
        hits = [(sum(contains(i, c) for c in loot["stash"]), -sizes[i][0] * sizes[i][1] * sizes[i][2], i)
                for i in indices]
        count, _, i = max(hits, default=(0, 0, None))
        return dict(volume=i) if count else None
    inside = [i for i in indices if contains(i, loot["at"])]
    if inside:
        i = min(inside, key=lambda i: sizes[i][0] * sizes[i][1] * sizes[i][2])
    else:
        # Boxes often stop short of a chest against the wall. Ignore boxes that merely clip the room.
        room_cells = loot.get("_cells", set())
        footprint = {(x, z) for x, _, z in room_cells}
        sleepers = {c for c in room_cells if g and g.gd.props(g.name(*c)).get("Class") == "Sleeper"}
        candidates = []
        for i in indices:
            overlap = len({(x, z) for x, y, z in room_cells if contains(i, (x, y, z))})
            spawns = sum(contains(i, c) for c in sleepers)
            if spawns or (overlap and 2 * overlap >= len(footprint)):
                candidates.append((spawns, overlap, i))
        if not candidates:
            return dict(volume=None)
        i = max(candidates)[2]
    (x0, y0, z0), (sx, sy, sz) = starts[i], sizes[i]
    ex, ez, ey = loot["extent"]["x"], loot["extent"]["z"], loot["extent"]["y"]
    room = lambda x, z: ex[0] - 1 <= x <= ex[1] + 1 and ez[0] - 1 <= z <= ez[1] + 1       # the room and its walls
    outside = sum(1 for x in range(x0, x0 + sx) for z in range(z0, z0 + sz) if not room(x, z))
    # layers of the box below the room's floor slab or above its ceiling slab: another storey
    layers = sum(1 for y in range(y0, y0 + sy) if not ey[0] - 1 <= y <= ey[1] + 1)
    f = flags[i] if i < len(flags) else 0
    return dict(volume=i, box=dict(start=list(starts[i]), size=list(sizes[i])), wakes=SLEEPER_TRIGGER[min(f & 7, 4)],
                fired_by_channel=bool(i < len(fired) and fired[i]), outside_room_pct=round(100 * outside / max(1, sx * sz)),
                layers_outside_storey=layers)


WRECK = re.compile(r"Destroyed|brickDestroyed|cubeTrimDestroyed")
OPPOSITE4 = {"north": "south", "south": "north", "east": "west", "west": "east"}


def _fence_gaps(g: _Grid, x, y, z, name, rot):
    """A bar panel on the cell edge can miss a narrow post even in the next occupied cell."""
    import shapes
    lo, hi = shapes.box(name, rot)
    for sign in (-1, 1):
        dx, dz = (sign, 0) if hi[0] - lo[0] > hi[2] - lo[2] else (0, sign)
        c = (x + dx, y, z + dz)
        post = g.name(*c)
        key = shapes.key(post)
        if not key.lower().startswith(("pillar", "pole", "post")) or not shapes.known(post):
            continue
        r = int(g.rot[c[2], c[1], c[0]])
        if r < 24:
            low, high = shapes.box(post, r)
            offset = (dx, 0, dz)
            if (low + offset > hi + 0.02).any() or (lo > high + offset + 0.02).any():
                yield c
            elif r < 8 and key in ("pillar100", "pillar100Open", "pillar100Destroyed", "pillar50Corner", "pillar50CornerDestroyed"):
                # A round post can touch the cell boundary well away from the end of the panel.
                centre = (low + high) / 2 + offset
                delta = centre - centre.clip(lo, hi)
                radius = max(high[0] - low[0], high[2] - low[2]) / 2
                if delta[0] ** 2 + delta[2] ** 2 > (radius + 0.02) ** 2:
                    yield c


def _built_wrong(g: _Grid, view: _WalkView) -> tuple[dict, list]:
    """Pieces put down the wrong way round or in the way, each found by a player walking a scripted POI: a rail
    between two cells of a walkway, wreckage facing into the hole it was broken out of, floor junk on a stair,
    a hanging across a door."""
    import fronts
    import furnish
    import shapes
    from .facing import STEP
    np = g.np
    rails, wrecks, away, on_stairs, over_door = [], 0, [], [], []
    overlap, beside, blocked, unrailed, hangings, doors, edges_open, off_wall, crowded = [], [], [], [], 0, 0, 0, [], []
    stair_hangings, approaches, roof_at_window = [], [], []
    fence_gaps, duplicates = set(), set()
    holes = {}                                             # stairwell hole cell -> [(floor cell beside it, unrailed?)]

    def opening(x, y, z):                                  # a window, a door, or nothing where a wall should be
        m = g.name(x, y, z)
        return "window" in m.lower() or g.traits(m)["door"] or g.traits(m)["kind"] == "air"

    def furniture(m):                                      # something a player can't walk through that isn't wall
        if not m or m == "air":
            return False
        t, pr = g.traits(m), g.gd.props(m)
        collide = pr.get("Collide")
        armoire = m.startswith("cnt") and pr.get("BlockTag") == "Door"
        return ((t["kind"] == "model" or m.startswith("cnt") or CHAIR.match(m)) and (not t["door"] or armoire)
                and pr.get("Class") not in ("Sleeper", "Light")
                and not DEBRIS.match(m) and not WALL_DECOR.match(m) and not m.startswith("rubble") and "Rail" not in m
                and (collide is None or "movement" in collide))

    def roomy(x, y, z, limit=12):
        """True when at least `limit` cells of floor can be walked from here without going through a door: a room,
        not a closet with a shelf in it."""
        seen, todo = {(x, z)}, [(x, z)]
        while todo and len(seen) < limit:
            cx, cz = todo.pop()
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                c = (cx + dx, cz + dz)
                if c not in seen and g.inb(c[0], y, c[1]) and g.passable(c[0], y, c[1], doors=False):
                    seen.add(c)
                    todo.append(c)
        return len(seen) >= limit

    def rail_between(a, b_, side):
        """A rail on the edge between floor cell a and stairwell cell b_ (side: a's edge toward b_)."""
        for c, edge in ((a, side), (b_, OPPOSITE4[side])):
            m = g.name(*c)
            if not m or m == "air":
                continue
            if "fence" in m.lower() or "ailing" in m and g.traits(m)["kind"] == "model":
                return True
            if shapes.known(m) and int(g.rot[c[2], c[1], c[0]]) < 4 and edge in shapes.edges(m, int(g.rot[c[2], c[1], c[0]])):
                return True
        return False

    def thin(m):                                           # air, or a rail standing in the cell
        return not m or m == "air" or (shapes.known(m) and bool(shapes.info(m).get("edges")) and not g.traits(m)["stair"])
    for c, par in g.parent.items():                        # the other half of a multi-block, where the file has a block
        if g.type[c[2], c[1], c[0]] != 0:
            overlap.append(c)
    overlap += [c for c in g.shared if c not in overlap]   # or the other half of another multi-block
    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        n = g.name_id(int(g.type[z, y, x]))
        r = int(g.rot[z, y, x])
        key = n.split(":")[-1]
        tr = g.traits(n)
        if (g.inside[z, y, x] and key.startswith(("wedge", "ramp", "gable")) and y + 1 < g.sy
                and not (g.solid(x, y - 1, z) and g.inside[z, y + 1, x] and g.passable(x, y + 1, z))  # a ramp on a floor
                and any("window" in g.name(x + dx, y, z + dz).lower() for dx, dz in STEP.values())):
            roof_at_window.append((x, y, z))
        if r < 4 and key in ("bars", "barsCentered", "fence", "fenceCentered", "fencePicketFull"):
            fence_gaps.update(_fence_gaps(g, x, y, z, n, r))
        if other := furnish.matching_appliance(view, x, y, z, n, r):
            duplicates.update(((x, y, z), other))
        if (g.gd.props(n).get("BlockTag") == "Door" and not n.startswith("cnt") and tr["kind"] == "model"
                and (g.gd.multidim(n) or (1, 1, 1))[1] == 2):                                  # armoires are tagged Door too
            doors += 1
            floor = [(x, y, z)] + [c for c, par in g.parent.items() if par == (x, y, z) and c[1] == y]
            # the wall runs along the axis where the door has something either side (wall, frame, stall post)
            def shut(dx, dz):
                m = g.name(x + dx, y, z + dz)
                return (not g.passable(x + dx, y, z + dz, doors=False) or g.traits(m)["door"]) and not furniture(m)
            wide_x, wide_z = len({c[0] for c in floor}) > 1, len({c[2] for c in floor}) > 1
            along_x = wide_x or not wide_z and ((shut(1, 0) and shut(-1, 0)) or not (shut(0, 1) and shut(0, -1)) and r % 2 == 0)
            sides = ((0, 1), (0, -1)) if along_x else ((1, 0), (-1, 0))
            if any(any(furniture(g.name(cx + dx, cy + h, cz + dz)) for h in (0, 1)) and roomy(cx + dx, cy, cz + dz)
                   for dx, dz in sides for cx, cy, cz in floor):
                blocked.append((x, y, z))
            elif any(all(g.passable(cx + dx, cy, cz + dz) and any(furniture(g.name(cx + 2 * dx, cy + h, cz + 2 * dz)) for h in (0, 1))
                         and roomy(cx + dx, cy, cz + dz) for cx, cy, cz in floor) for dx, dz in sides):
                approaches.append((x, y, z))
        if tr["stair"] and (g.passable(x, y + 1, z) or g.parent.get((x, y + 1, z)) == (x, y, z)):
            # the hole in a floor above this step: every side of it that has floor is somewhere to fall from
            for fy in (y + 2, y + 3, y + 4):
                # open above the step: air, a rail, or this stair's own rail half (which stops at the floor above)
                if not all(thin(g.name(x, yy, z)) or g.parent.get((x, yy, z)) == (x, y, z) for yy in range(y + 1, fy + 2)):
                    break
                for side, (dx, dz) in STEP.items():
                    fx, fz = x + dx, z + dz
                    under = g.name(fx, fy - 1, fz)
                    if (g.solid(fx, fy - 1, fz) and not g.traits(under)["stair"] and g.passable(fx, fy, fz)
                            and g.passable(fx, fy + 1, fz)):
                        edges_open += 1
                        open_edge = not rail_between((fx, fy, fz), (x, fy, z), OPPOSITE4[side])
                        holes.setdefault((x, fy, z), []).append(((fx, fy, fz), open_edge))
                        if open_edge:
                            unrailed.append((fx, fy, fz))
        if "catwalk" in key.lower() and "RailOnly" not in key and r < 4 and shapes.known(n):
            for side in shapes.edges(n, r):
                dx, dz = STEP[side]
                beyond = g.name(x + dx, y, z + dz)
                if "catwalk" in beyond.lower() and "RailOnly" not in beyond:
                    rails.append((x, y, z))
                    break
        elif WRECK.search(key) and "window" not in key.lower() and r < 24 and shapes.known(n):
            lean = shapes.lean(n, r)
            if max(abs(lean[0]), abs(lean[2])) >= 0.05:
                d = ((1 if lean[0] > 0 else -1), 0) if abs(lean[0]) > abs(lean[2]) else (0, (1 if lean[2] > 0 else -1))
                to, back = g.solid(x + d[0], y, z + d[1]), g.solid(x - d[0], y, z - d[1])
                if to or back:
                    wrecks += 1
                    if back and not to:
                        away.append((x, y, z))
        elif tr["kind"] == "model" and DEBRIS.match(n) and not furnish.clear_of_steps(g, x, y, z):
            on_stairs.append((x, y, z))
        elif tr["kind"] == "model" and WALL_DECOR.match(n) and not n.startswith(("pictureDesk", "signExit")) and r < 4:
            back = fronts.back_at(n, r)
            if back:
                dx, dz = STEP[back]
                cells = [(x, y, z)] + [c for c, par in g.parent.items() if par == (x, y, z)]
                if any(g.traits(g.name(cx + dx, cy, cz + dz))["door"] for cx, cy, cz in cells):
                    over_door.append((x, y, z))
                elif key.startswith(("picture", "painting", "signBulletin", "poster", "signPoster", "wallClock", "wallMirror")):
                    hangings += 1
                    if any(furnish.over_stairs(view, cx, cy, cz) or furnish.stair_backing(view, cx + dx, cy, cz + dz)
                           for cx, cy, cz in cells):
                        stair_hangings.append((x, y, z))
                    for cx, cy, cz in cells:               # the wall behind it must close its face toward it
                        w = (cx + dx, cy, cz + dz)
                        m, wr = g.name(*w), int(g.rot[w[2], w[1], w[0]]) if g.inb(*w) else 0
                        # (a model behind it is let be: vanilla hangs 113 of its 3,103 over furniture and fittings)
                        if (g.traits(m)["kind"] == "air" or w not in g.parent and g.traits(m)["kind"] == "solid"
                                and shapes.known(m) and wr < 24 and shapes.covers(m, wr, OPPOSITE4[back]) < 0.9):
                            off_wall.append((x, y, z))
                            break
                    ax, az = abs(dz), abs(dx)
                    ends = [(cx + sg * ax, cy, cz + sg * az) for cx, cy, cz in cells for sg in (1, -1)]
                    if any(e not in cells and not g.solid(*e) and opening(e[0] + dx, e[1], e[2] + dz) for e in ends):
                        beside.append((x, y, z))
                    if any((cx, cy + 1, cz) not in cells and furniture(g.name(cx, cy + 1, cz)) for cx, cy, cz in cells):
                        crowded.append((x, y, z))              # under a cupboard or a shelf
    stats = dict(fence_post_gaps=len(fence_gaps), duplicate_appliances=len(duplicates),
                 rails_across_walkway=len(rails), wreck_pieces_by_a_wall=wrecks, wreck_pieces_facing_away=len(away),
                 debris_on_stairs=len(on_stairs), hangings_over_doors=len(over_door),
                 multiblock_halves_in_blocks=len(overlap), doors=doors, doors_blocked=len(blocked), hangings=hangings,
                 hangings_beside_openings=len(beside), hangings_off_wall=len(off_wall), hangings_crowded=len(crowded),
                 hangings_on_stairs=len(stair_hangings), stair_edges=edges_open,
                 stair_edges_unrailed=len(unrailed))
    findings = []
    if fence_gaps:
        findings.append(dict(check="fence-post-gap", severity="warn", cells=sorted(fence_gaps)[:20],
                             message=f"Fence panels miss {len(fence_gaps)} post cells. Use full-width square posts or "
                                     "keep the panels continuous and put columns behind them."))
    if duplicates:
        findings.append(dict(check="duplicate-appliance", severity="info", cells=sorted(duplicates)[:20],
                             message="Matching appliances stand together facing the same way. Keep intentional banks, "
                                     "otherwise replace the spare with a counter or leave space."))
    if overlap:
        findings.append(dict(check="multiblock-overlaps", severity="error",
                             message=f"{len(overlap)} cells hold a block, or the half of another, where the other half of a "
                                     "two-cell block (a wide picture or board, a door, a desk) will go: on load the game puts "
                                     "that half there and what was there is gone, which shows as a hole in a wall. A build script that catches "
                                     "Builder.put's error used to keep the first half (fixed in kit 0.4: put now changes "
                                     "nothing when it fails); rebuild with the current kit.", cells=overlap[:20]))
    if rails:
        findings.append(dict(check="rail-across-walkway", severity="warn",
                             message=f"{len(rails)} catwalk pieces have a rail on an edge shared with another catwalk plate: a "
                                     "rail down the middle of the walkway. catwalkV2Rail has rails on both long edges; the "
                                     "one-rail plate is catwalkV2RailSingle and the corner catwalkV2RailCorner. "
                                     "furnish.platform picks the piece whose rails stand on exactly the outer edges "
                                     "(shapes.edges / shapes.rot_edges).", cells=rails[:20]))
    if len(away) > max(3, 0.15 * wrecks):
        findings.append(dict(check="wreck-facing-away", severity="warn",
                             message=f"{len(away)} of {wrecks} destroyed pieces beside a wall have their bulk toward open air "
                                     "and the wall behind them, so they read as loose chunks, not as what is left of the "
                                     "wall (vanilla: 2-3%). Don't give wreckage a random rotation: furnish.put_wreck turns "
                                     "each piece to lean on its solid neighbours.", cells=away[:20]))
    if on_stairs:
        findings.append(dict(check="debris-on-stairs", severity="warn",
                             message=f"{len(on_stairs)} pieces of floor junk sit on steps or landings, where they catch a player's "
                                     "feet. Keep stairs, ramps and the cell at their head and foot clear "
                                     "(furnish.clear_of_steps; furnish.dress_room and scatter do).", cells=on_stairs[:20]))
    if blocked:
        findings.append(dict(check="door-blocked", severity="info",
                             message=f"{len(blocked)} of {doors} doors have furniture in the cell right in front of or "
                                     "behind them, on a side that opens into a room. Vanilla does this to 4% of its doors "
                                     "(a barricade); check each of these is meant, because a row of cabinets run along a "
                                     "wall straight across a door is not. furnish.blocked_doors(b) lists the ones at floor level "
                                     "in a build script and furnish.tidy clears those; move a cupboard hung at head height "
                                     "in front of a door by hand.", cells=blocked[:20]))
    if roof_at_window:
        findings.append(dict(check="roof-through-window", severity="info", cells=roof_at_window[:20],
                             message="Sloped pieces sit indoors beside a window. Check whether a lower roof crosses "
                                     "the wall. Mark the upper rooms with mark_inside and build the roof with "
                                     "details.gable_roof(..., skip_inside=True)."))
    if approaches:
        findings.append(dict(check="door-approach-crowded", severity="info", cells=approaches[:20],
                             message=f"Furniture two cells in front of or behind {len(approaches)} doors forces an "
                                     "immediate turn. Check the approach on both sides after furnishing."))
    part, seen = [], set()                                 # per stairwell: hole cells that touch, on one level
    for start in holes:
        if start in seen:
            continue
        group, todo = [], [start]
        seen.add(start)
        while todo:
            c = todo.pop()
            group += holes[c]
            for dx, dz in STEP.values():
                nb = (c[0] + dx, c[1], c[2] + dz)
                if nb in holes and nb not in seen:
                    seen.add(nb)
                    todo.append(nb)
        if 0 < sum(1 for _c, bare in group if bare) < len(group):
            part += [c for c, bare in group if bare]
    if part:
        findings.append(dict(check="stair-opening-part-railed", severity="info",
                             message=f"{len(part)} floor edges round a hole stairs come up through have "
                                     "no rail while that hole's other edges do: a rail that stops part way round a stairwell reads as "
                                     "a mistake to a player. Open all round is normal (vanilla tier 3 leaves 287 of 302 such "
                                     "edges open) and so is railed all round. furnish.rail_opening rails "
                                     "every edge of the hole except the top step's; furnish.stair_flight does it for the "
                                     "hole it cuts.", cells=part[:20]))
    if len(beside) > max(1, 0.33 * hangings):
        findings.append(dict(check="hanging-beside-opening", severity="warn",
                             message=f"{len(beside)} of {hangings} pictures, posters, boards, clocks and mirrors hang hard against a window, a "
                                     "door or the end of a wall (vanilla tier 3: median 12%, nine in ten POIs under 33%). Hang "
                                     "them with a cell of plain wall either side, toward the middle of the stretch "
                                     "(furnish.hang refuses otherwise; furnish.tidy moves them).",
                             cells=beside[:20]))
    if stair_hangings:
        findings.append(dict(check="hanging-on-stairs", severity="warn", cells=stair_hangings[:20],
                             message=f"Wall decorations over steps, at their foot or on their supports ({len(stair_hangings)}). Move them "
                                     "to a plain wall. furnish.hang skips stair supports and furnish.tidy clears them."))
    # everything else vanilla backs flush onto a wall, against the wall's measured surface
    short = [(c, n, gap) for c, n, _wall, gap in g.surface_faults()["off_wall"] if c not in off_wall]
    stats["props_off_wall"] = len(short)
    if off_wall or short:
        names = sorted({n.split(":")[-1] for _, n, _ in short})
        said = []
        if off_wall:
            said.append(f"{len(off_wall)} of {hangings} pictures, posters, boards, clocks and mirrors have no wall "
                        "face flush behind them: across the open front of a built-in bookshelf, half a "
                        "block out from the hollow side of a half-thick wall, or with nothing behind at all. "
                        "furnish.hang refuses these and furnish.tidy takes them down (furnish.closes).")
        if short:
            said.append(f"{len(short)} other wall pieces hang or stand {min(v for *_, v in short):.2f}-"
                        f"{max(v for *_, v in short):.2f} blocks off the wall behind them ({', '.join(names[:8])}"
                        f"{', ...' if len(names) > 8 else ''}): its surface is back in its own cell (the hollow side of a "
                        "half-thick wall, a centred post, a window's pane).")
        findings.append(dict(check="hanging-off-wall", severity="warn", blocks=names,
                             cells=([tuple(c) for c in off_wall] + [c for c, *_ in short])[:20],
                             message=" ".join(said) + " Put them on the wall's flush side, turn the half blocks round, make "
                                     "the wall full there, or use the prop's Offset or HalfBlock variant: furnish.back_to takes "
                                     "one that reaches or refuses, surfaces.back_gap measures. Vanilla: "
                                     f"{OFF_WALL_VANILLA} of the other pieces."))
    if crowded:
        findings.append(dict(check="hanging-crowded", severity="warn",
                             message=f"{len(crowded)} of {hangings} pictures, posters, boards, clocks and mirrors hang "
                                     "right under a cupboard or a shelf (a picture in the gap between a kitchen's "
                                     "counter and its wall cupboards). Vanilla gives a hanging room: 1% have "
                                     "something in the cell above. furnish.hang refuses these spots, any with "
                                     "furniture beside it and any within two cells of a door; furnish.tidy moves the "
                                     "ones it can.", cells=crowded[:20]))
    if over_door:
        findings.append(dict(check="hanging-over-door", severity="warn",
                             message=f"{len(over_door)} wall hangings have a door behind them (usually the second half of a "
                                     "two-wide board or picture). furnish.hang checks every cell a hanging covers.",
                             cells=over_door[:20]))
    return stats, findings


def _window_frames(g: _Grid) -> tuple[dict, list]:
    """Side strips of a window frame that stop part way up the window because crown moulding, a cupboard or a
    shelf held the cell the rest of the strip wanted. (A strip that just ends, with air beyond, is left alone:
    vanilla frames the lower half of tall and arched windows that way.)"""
    from .catalog import NOT_WINDOW, TRIM
    from .facing import STEP

    def window(x, y, z):
        n = g.name(x, y, z)
        return "window" in n.lower() and not NOT_WINDOW.search(n)
    strips, short = 0, set()
    for i, n in g.nim.items():
        if not n.endswith((":windowTrim", ":windowTrimSides")):
            continue
        for z, y, x in ((int(v) for v in c) for c in g.np.argwhere(g.type == i)):
            strips += 1
            for dx, dz in STEP.values():                   # the wall on one side of the strip, the window one along it
                for wx, wz in ((x + dx + dz, z + dz + dx), (x + dx - dz, z + dz - dx)):
                    if window(wx, y, wz):
                        short.update((x, yy, z) for yy in (y - 1, y + 1)
                                     if window(wx, yy, wz) and g.traits(g.name(x, yy, z))["kind"] != "air"
                                     and not TRIM.search(g.name(x, yy, z)))
    findings = []
    if short:
        findings.append(dict(check="window-frame-cut-short", severity="warn",
                             message=f"{len(short)} cells beside a window have no side strip where the strip next to "
                                     "them stops: the frame runs part of the way up the window. Usually crown moulding "
                                     "or a cupboard was in the cell first. details.window_trim puts a strip in whole or "
                                     "not at all and takes the crown's cell; by hand, give the cell a windowTrim piece "
                                     "or leave that side strip out.", cells=sorted(short)[:20]))
    return dict(window_side_strips=strips, window_strips_cut_short=len(short)), findings


def _window_margins(g: _Grid) -> dict:
    """Outside windows with no wall beside them: side edges of a window, seen from outside, where the next cell
    along the wall is a door ("door") or where another wall, a chimney or a post stands in the cell the side strip
    would take ("corner"). Returns {"edges": all side edges, "door": cells, "corner": cells}."""
    import shapes
    from .catalog import NOT_WINDOW, TRIM
    from .facing import STEP
    # the prefab's own inside mask says which way is out (the flood from the edges gets in through a smashed wall);
    # a prefab with no mask, or one that marks nothing, goes by the flood
    indoors = g.inside if g.inside.any() else ~g.outside()
    side_of = {v: k for k, v in STEP.items()}

    def glass(m):                                          # a window, not trim or blinds, and not a door named for one
        return "window" in m.lower() and not NOT_WINDOW.search(m) and not g.traits(m)["door"]

    def inside(c):
        return g.inb(*c) and bool(indoors[c[2], c[1], c[0]])

    def wall(c, face):                                     # a wall block closing its face, not a trim piece
        n = g.name(*c)
        if not g.inb(*c) or not g.solid(*c) or TRIM.search(n):
            return False
        r = int(g.rot[c[2], c[1], c[0]])
        return not shapes.known(n) or r >= 24 or shapes.covers(n, r, face) >= 0.9
    out = {"edges": 0, "door": [], "corner": []}
    for i, n in g.nim.items():
        if not glass(n):
            continue
        for z, y, x in ((int(v) for v in c) for c in g.np.argwhere(g.type == i)):
            for face, (ox, oz) in STEP.items():
                o, back = (x + ox, y, z + oz), (x - ox, y, z - oz)
                if inside(o) or not inside(back):          # `face` is not the way out of the building here
                    continue
                for ax, az in ((abs(oz), abs(ox)), (-abs(oz), -abs(ox))):
                    s = (x + ax, y, z + az)
                    m = g.name(*s)
                    if glass(m):
                        continue
                    out["edges"] += 1
                    if g.traits(m)["door"] and "trim" not in m.lower():
                        out["door"].append((x, y, z))
                    elif wall(s, face) and wall((s[0] + ox, y, s[2] + oz), side_of[(-ax, -az)]):
                        out["corner"].append((x, y, z))
    return out


# Measured on the 354 v3.5 vanilla quest POIs with 4 or more rooms of 16+ floor cells: the most common room size
# (bounding box, either way round) covers a median 20% of rooms and at most 60% (school_02), with 3 sizes or more.
SAME_ROOM_MAX_PCT = 60
SAME_ROOM_MIN_ROOMS = 4


def _room_sizes(rooms: list) -> dict:
    """The most common room footprint and the share of rooms (16+ floor cells) cut to it; share 0 under 4 rooms."""
    big = [r for r in rooms if r["floor"] >= 16]
    dims = Counter(tuple(sorted((r["x"][1] - r["x"][0] + 1, r["z"][1] - r["z"][0] + 1))) for r in big)
    if len(big) < SAME_ROOM_MIN_ROOMS:
        return dict(rooms=len(big), distinct=len(dims), size=None, share=0)
    size, n = dims.most_common(1)[0]
    share = 100 * n / len(big)
    return dict(rooms=len(big), distinct=len(dims), size=size, share=round(share, 1), over=share > SAME_ROOM_MAX_PCT)


NOT_LAMP = ("decoComputer", "decoLaptop", "tv", "cntWoodBurningStove", "burningBarrel", "decoPumpkin")
LIVE_WORKSTATION_CLASSES = {"Collector", "Workstation", "Campfire", "Forge"}
# What to put instead of each player station: the block vanilla places, which players can search. The game turns the
# RandomLootHelpers into the wrecked station with its own loot, or a working one by the chance the world's
# WorkstationsInTheWild option gives, 0 by default (blockplaceholders.xml). The campfire and apiary have no wreck to
# search.
LOOTABLE_STATIONS = {"workbench": "cntWorkbenchBustedRandomLootHelper", "forge": "cntForgeBustedRandomLootHelper",
                     "cementMixer": "cntCementMixerBustedRandomLootHelper",
                     "chemistryStation": "cntChemistryStationBustedRandomLootHelper",
                     "cntDewCollector": "cntCollapsedDewCollector"}
EMPTY_STATIONS = {"cntCollapsedWorkbenchEmpty": "cntWorkbenchBustedRandomLootHelper"}      # wrecks with nothing to search


def _is_trader(props: dict) -> bool:
    return props.get("TraderArea", "").strip().lower() == "true"


def _is_station(props: dict, mods=()) -> bool:
    """A block players craft or collect at: its Class is one of the game's stations or, for a class of a mod's own,
    inherits from one (read from the DLLs of `mods`, the mod folders in use). Wrecks and the table saw have no such
    class."""
    cls = game_class(props.get("Class") or "", "Block", mods)
    return cls is not None and cls.removeprefix("Block") in LIVE_WORKSTATION_CLASSES


def _lights(g: _Grid) -> tuple[dict, list]:
    """Lamps switched off: BlockLight uses meta bit 2 (cMetaOn; meta 3 = original on + on). Builder.put writes
    meta 0 (off), so scripted POIs leave every lamp unlit unless Builder.light_on is called. Vanilla lights a
    median 36% of lamps and never leaves a POI with lamps completely unlit (0 of 483 quest POIs)."""
    np = g.np
    total = lit = 0
    off_cells = []
    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        if (x, y, z) in g.parent:
            continue
        n = g.name_id(int(g.type[z, y, x]))
        if n.startswith(NOT_LAMP) or g.gd.props(n).get("Class") != "Light":
            continue
        total += 1
        if (int(g.raw[z, y, x]) >> 22) & 2:
            lit += 1
        else:
            off_cells.append((x, y, z))
    pct = round(100 * lit / total, 1) if total else 0.0
    findings = []
    if total and (lit == 0 or total >= 5 and pct < 7.0):
        findings.append(dict(check="lights-unlit", severity="warn", cells=off_cells[:20],
                             message=f"{lit} of {total} lamps are switched on ({pct}%). Builder.put writes meta 0 "
                                     "(switched off); vanilla lights a median 36% of a POI's lamps (p10 16%, and 0 of "
                                     "483 quest POIs have none lit). Call b.light_on(x, y, z) on the lamps that should "
                                     "be lit (at least one in key rooms and along the route)."))
    return dict(lights=total, lights_on=lit, lights_on_pct=pct), findings


def _workstations(g: _Grid) -> tuple[dict, list]:
    """Live heat-generating player workstations/collectors (cntApiary, cntDewCollector, workbench, chemistryStation,
    forge, cementMixer, campfire): vanilla never places them in POIs (0 of 1,105) because they generate heatmap
    (attracting screamers) and hand out working crafting stations. Use busted/collapsed variants or custom lootable
    blocks without HeatMapStrength.

    A trader (TraderArea) gets its own, stricter check: a working station there is an error whether or not it makes
    heat, and a workbench wreck with nothing in it is flagged too. All 5 vanilla traders have one each of the busted
    workbench, forge, cement mixer and chemistry station, for players to search."""
    np = g.np
    trader = _is_trader(xml_props(g.base))
    mods = list(g.gd.mod_paths.values())
    station = {}                                    # block name -> _is_station, asked once a name
    live, empty = [], []
    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        if (x, y, z) in g.parent:
            continue
        n = g.name_id(int(g.type[z, y, x]))
        if n in EMPTY_STATIONS:
            empty.append((x, y, z, n))
        if n not in station:
            station[n] = _is_station(g.gd.props(n), mods)
        if not station[n]:
            continue
        p = g.gd.props(n)
        try:
            heat = float(p.get("HeatMapStrength") or 0)
        except ValueError:
            heat = 0.0
        if heat > 0 or trader:
            live.append((x, y, z, n))
    findings = []
    if trader:
        for cells, check, severity, what in (
                (live, "trader-working-station", "error", "working station(s), which players can craft at but not search"),
                (empty, "trader-empty-station", "warn", "wrecked workbench(es) with nothing to search")):
            if not cells:
                continue
            names = sorted({c[3] for c in cells})
            swaps = [f"{n} -> {to}" for n in names for to in [(LOOTABLE_STATIONS | EMPTY_STATIONS).get(n)] if to]
            other = [n for n in names if n not in LOOTABLE_STATIONS and n not in EMPTY_STATIONS]
            findings.append(dict(check=check, severity=severity, cells=[c[:3] for c in cells[:20]], blocks=names,
                                 message=f"This trader has {len(cells)} {what} ({', '.join(names[:6])}). All 5 vanilla traders "
                                         "have a busted workbench, forge, cement mixer and chemistry station that "
                                         "players can loot, and none has a working one."
                                         + (f" Swap {', '.join(swaps)} (same rotation)." if swaps else "")
                                         + (f" No lootable version is known for {', '.join(other)}: take it out or use a "
                                            "lootable prop." if other else "")))
    elif live:
        names = sorted({c[3] for c in live})
        findings.append(dict(check="live-workstation", severity="warn", cells=[c[:3] for c in live[:20]], blocks=names,
                             message=f"{len(live)} live heat-generating workstations or collectors ({', '.join(names[:6])}): "
                                     "vanilla never places functional player stations in POIs (0 of 1,105) because they "
                                     "generate heatmap that attracts screamers. Use busted/collapsed variants "
                                     "(cntWorkbenchBustedRandomLootHelper, cntChemistryStationBustedRandomLootHelper, "
                                     "cntCollapsed*) or a lootable prop without HeatMapStrength."))
    return {"live_workstations": len(live)}, findings


def measure(cfg: Config, base: Path) -> dict:
    g = _Grid(cfg, base)
    f_stats, f_find = _furniture(g)
    view = _WalkView(g)
    s_stats, s_find = _stairs(g, view)
    t_stats, t_find = _traps(g)
    p_stats, p_find = _paint_columns(g)
    for check in (_stair_paint(g), _post_caps(g), _on_slabs(g, view), _letters_off_board(g), _hung_off_ceiling(g),
                  _ladder_over_stairs(g)):
        p_stats.update(check[0])
        p_find += check[1]
    o_stats, o_find = _facing(g, view)
    w_stats, w_find = _built_wrong(g, view)
    l_stats, l_find = _lights(g)
    ws_stats, ws_find = _workstations(g)
    k_stats, k_find = _window_frames(g)
    k_stats.update(l_stats)
    k_stats.update(ws_stats)
    k_find += l_find + ws_find
    margins = _window_margins(g)
    k_stats.update(window_side_edges=margins["edges"], window_edges_at_doors=len(margins["door"]),
                   window_edges_at_corners=len(margins["corner"]))
    lr = _loot_room(g, {})
    if lr and not lr["open"]:                              # everything searchable in the loot room, boxes and all:
        near = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
        touched = {g.parent.get(c, c) for x, y, z in lr["_cells"]      # containers with any cell of theirs beside a
                   for c in ((x + a, y + b_, z + c_) for a, b_, c_ in near) if g.inb(*c)}     # cell someone can stand in
        k_stats["loot_room_containers"] = sum(
            1 for x, y, z in touched for n in [g.name_id(int(g.type[z, y, x]))]
            if n.startswith("cnt") and ("Helper" in n or g.gd.props(n).get("Class") == "CompositeTileEntity"))
    d = _rooms_and_dressing(g)
    from . import layout
    for check in (layout.windows_and_doors(g), layout.fences(g), layout.doors_walked_round(g),
                  layout.cramped_rooms(g, d["rooms"], d.pop("_levels")), layout.doors_and_their_ways(g),
                  layout.on_flat_plates(g),
                  layout.bathrooms_without_floor(g), layout.window_glazing(g),
                  layout.counters_and_umbrellas(g), layout.exterior_steps(g),
                  layout.doors_and_panes_in_walls(g), layout.sinks_in_counters(g), layout.hanging_shapes(g)):
        k_stats.update(check[0])
        k_find += check[1]
    ext = _exterior(g, d.pop("_n"), d.pop("_solid"))
    art = [r["pictures"] for r in d["rooms"] if len(r["pictures"]) > (r["floor"] + 79) // 80]
    if art:
        w_find.append(dict(check="picture-heavy-room", severity="info", cells=[c for group in art for c in group][:20],
                           message=f"{len(art)} rooms exceed one picture per 80 floor cells rounded up. "
                                   "Keep intentional galleries. Leave some walls bare elsewhere."))
    benches = d["bench_groups"]
    if benches:
        w_find.append(dict(check="indoor-park-benches", severity="info", cells=[c for group in benches for c in group][:20],
                           message=f"Review indoor rooms with three or more park benches ({len(benches)} found). "
                                   "For a waiting area, use indoor chairs facing reception, a side table and a clear aisle."))
    sizes = _room_sizes(d["rooms"])
    if sizes.get("over"):
        w_find.append(dict(check="repeated-room-size", severity="warn", size=sizes["size"],
                           message=f"{sizes['share']}% of the {sizes['rooms']} rooms are {sizes['size'][0]}x{sizes['size'][1]} "
                                   f"({sizes['distinct']} room sizes in all). Vanilla quest POIs with 4 or more rooms never "
                                   f"have more than {SAME_ROOM_MAX_PCT}% of their rooms one size and always have at least 3 sizes; "
                                   "a plan stamped from one grid cell reads the same on every floor and in every POI of a pack. "
                                   "Size each room for what it holds: a long hall, a big open floor, small closets, a corridor."))
    fl = max(1, d["floor_cells"])
    loose = d["loose_loot"]
    stats = dict(room_sizes=sizes["distinct"], same_size_room_pct=sizes["share"],
                 picture_heavy_rooms=len(art), rooms_with_park_benches=len(benches), floor_cells=d["floor_cells"], debris=d["debris"],
                 debris_per_100_floor=round(100 * d["debris"] / fl, 1),
                 wall_decor=d["wall_decor"], wall_decor_per_100_floor=round(100 * d["wall_decor"] / fl, 1),
                 loose_loot=loose, loose_loot_inside=d["loose_loot_inside"], quest_containers_inside=d["quest_containers_inside"], loose_loot_per_100_floor=round(100 * loose / fl, 1),
                 **ext, **f_stats, **s_stats, **t_stats, **p_stats, **o_stats, **w_stats, **k_stats)
    from . import catalog
    det = catalog.detail(cfg, base)
    bare = det.pop("_bare")
    det["floor_slab_cells"] = det.pop("floor_cells")       # not the walked floor and the wall windows counted above,
    det["windows_to_outside"] = det.pop("windows")         # which the rates above are of; windows_framed_pct is of these
    stats.update(det)
    return dict(stats=stats, rooms=d["rooms"], findings=f_find + s_find + t_find + p_find + o_find + w_find + k_find, _grid=g,
                _bare=bare, _margins=margins)


# Parts of the building graded for detail, most visible first: (figure, what it is, what to build it with).
DETAIL_PARTS = (
    ("wall_out_top", "the top course of the outside walls",
     "details.parapet round a flat roof (half blocks, quarter blocks, plates); eaves come with details.gable_roof"),
    ("roof", "the roof",
     "details.gable_roof (wedge60Tip / wedge60 / ramp, shingle or clay-tile paint); on a flat roof half blocks, plates "
     "and a rooftop part (`poi parts greeble_rooftop`, Builder.stamp)"),
    ("wall_out", "the outside walls",
     "details.window_trim round the windows, half-block ledges and pilasters, poles, awnings, a porch or doorway part "
     "(`poi parts`)"),
    ("wall_out_base", "the bottom course of the outside walls",
     "details.course (a plinth of cubeTrimHalfSplit or cubeBaseboard facing out), ramps and half blocks for steps"),
    ("wall_in_top", "the inside walls where they meet the ceiling",
     "details.crown (crown and crownInsideCorner), half-block bulkheads, floor joists in unfinished rooms"),
    ("wall_in_base", "the inside walls where they meet the floor", "details.baseboard (cubeBaseboard, face to the room)"),
    ("wall_in", "the inside walls", "half-thick partitions (cubeHalf on its side), plates, interior window panes, door trim"),
    ("ceiling", "the ceilings", "half blocks and plates (dropped ceilings), wedges under a pitched roof, floor joists"),
)
DETAIL = ("plain_cube_pct", "distinct_shapes", "windows_framed_pct") + tuple(f"{k}_shaped_pct" for k, _, _ in DETAIL_PARTS)
BANDED = ("debris_per_100_floor", "wall_decor_per_100_floor", "loose_loot_per_100_floor", "surface_worn_pct",
          "windows_broken_or_boarded_pct", "lot_debris", "wall_furniture_against_something_pct",
          "loot_room_containers") + DETAIL
# The kit files measure() is computed by on top of catalog.SCAN_CODE (paths under sdtdkit/poi). The cached bands are
# keyed on a hash of both.
BAND_CODE = ("design.py", "layout.py", "facing.py", "scripts/fronts.py", "scripts/fronts.json", "scripts/furnish.py",
             "scripts/prefab_builder.py", "scripts/terrain.py", "scripts/surfaces.py", "scripts/surfaces.npz")


@vanilla_only()
def vanilla_band(cfg: Config, tier: int, refresh: bool = False) -> dict:
    """p25 / median / p75 of the design figures over vanilla POIs of a tier (cached; first run takes a few minutes)."""
    poi_dir = _game(cfg) / "Data/Prefabs/POIs"
    stamp = _vanilla_stamp(poi_dir)
    from . import catalog
    cache = cfg.cache_dir / "poi" / f"design-tier{tier}-{stamp}-{_code_key(catalog.SCAN_CODE + BAND_CODE)}.json"
    if cache.is_file() and not refresh:
        return json.loads(cache.read_text())
    vals = {k: [] for k in BANDED}
    rooms = []
    n = 0
    for xmlf in sorted(poi_dir.glob("*.xml")):
        t = xmlf.read_text(encoding="utf-8", errors="ignore")
        if f'name="DifficultyTier" value="{tier}"' not in t or "QuestTags" not in t:
            continue
        base = xmlf.with_suffix("")
        if not base.with_name(base.name + ".tts").is_file() or not catalog.is_building(base.name):     # a culvert
            continue
        try:
            m = measure(cfg, base)
            m.pop("_grid", None)
        except Exception:
            continue
        n += 1
        for k in BANDED:
            if k in m["stats"] or k not in DETAIL + ("loot_room_containers",):     # absent when the POI has no such part
                vals[k].append(m["stats"].get(k, 0))
        rooms += [r for r in m["rooms"] if r["floor"] >= 30]

    def band(v):
        v = sorted(v)
        if not v:
            return {}
        q = lambda f: v[min(len(v) - 1, int(round(f * (len(v) - 1))))]
        return {"p10": q(0.1), "p25": q(0.25), "median": q(0.5), "p75": q(0.75), "p90": q(0.9)}

    out = {"tier": tier, "vanilla_pois": n, **{k: band(v) for k, v in vals.items()},
           "room_dressing_per_100_floor": band([100 * (r["debris"] + r["wall_decor"]) / r["floor"] for r in rooms])}
    catalog._write_whole(cache, json.dumps(out))
    return out


def _detail_findings(cfg: Config, s: dict, band: dict, tier: int, props: dict, bare: dict) -> list:
    """Where the prefab is plainer than nine in ten vanilla POIs of its tier, with what vanilla builds there."""
    from . import catalog
    tags = {x.strip().lower() for x in props.get("Tags", "").split(",")}
    theme = next((x for x in catalog.THEMES if x in tags), "all")
    parts = catalog.vanilla(cfg)["themes"].get(theme, {}).get("parts", {})
    out = []
    b = band.get("plain_cube_pct") or {}
    if b and s.get("structure_cells", 0) >= 200 and s["plain_cube_pct"] > b["p90"]:
        out.append(dict(check="mostly-plain-cubes", severity="warn",
                        message=f"{s['plain_cube_pct']}% of the structure is plain cubes. Vanilla tier {tier}: median "
                                f"{b['median']}%, nine in ten POIs under {b['p90']}%. The findings below say which parts "
                                f"of the building are plain; `7dtd-kit poi palette {theme}` lists what vanilla builds "
                                "each part from, `poi shape <name>` how a shape sits, and scripts/details.py builds the "
                                "common assemblies (window trim, baseboards, crown, parapets, pitched roofs)."))
    b = band.get("distinct_shapes") or {}
    if b and s.get("structure_cells", 0) >= 200 and s["distinct_shapes"] < b["p10"]:
        out.append(dict(check="few-shapes", severity="warn",
                        message=f"{s['distinct_shapes']} different shapes in use. Vanilla tier {tier}: median {b['median']}, "
                                f"nine in ten POIs over {b['p10']}. `7dtd-kit poi shapes --where <part>` lists the shapes "
                                "vanilla uses in a part of a building, most used first."))
    for key, label, how in DETAIL_PARTS:
        k = f"{key}_shaped_pct"
        b = band.get(k) or {}
        if not b or k not in s or s[k] >= b["p10"]:
            continue
        used = ", ".join(f"{name} {pct}%" for name, pct in (parts.get(key) or {}).get("shapes", [])[:6])
        out.append(dict(check=f"plain-{key.replace('_', '-')}", severity="warn",
                        message=f"{label[0].upper() + label[1:]}: {s[k]}% of {s[key + '_cells']} cells are something other "
                                f"than a plain cube. Vanilla tier {tier}: median {b['median']}%, nine in ten POIs over "
                                f"{b['p10']}%." + (f" Vanilla ({theme}) puts there: {used}." if used else "") +
                                f" Build it with: {how}."))
    cb = catalog.bare_concrete_band(cfg, theme)
    if cb and s.get("outside_bare_concrete_pct", 0) > max(cb["p90"], 20):
        paints = catalog.paint_names(_gamedata(cfg))      # with the prefab's mods' paints
        shown = ", ".join(f"{m}{' paint ' + str(p) + ' ' + paints.get(str(p), '') if p else ' unpainted'} {pct}%"
                          for m, p, pct in s.get("outside_finish", []))
        out.append(dict(check="bare-concrete-outside", severity="warn",
                        message=f"{s['outside_bare_concrete_pct']}% of the outside wall faces are bare concrete ({shown}). "
                                f"Vanilla {theme}: median {cb['median']}%, nine in ten POIs under {cb['p90']}%. Vanilla "
                                "builds houses and farms in painted wood siding, brick and stucco, shops in brick and "
                                "painted stucco, industry in corrugated metal: `7dtd-kit poi schemes "
                                f"{theme}` lists each POI's wall finishes, bottom course and roof. Pick a main finish "
                                "and a second one, paint concrete trim only on sills, plinths and parapet caps, and "
                                "give each POI in a pack its own main finish."))
    b = band.get("windows_framed_pct") or {}
    if b and "windows_framed_pct" in s and s["windows_framed_pct"] < b["p10"]:
        out.append(dict(check="windows-unframed", severity="warn",
                        message=f"{s['windows_framed_pct']}% of {s['windows_to_outside']} outside window cells have trim next to them. "
                                f"Vanilla tier {tier}: median {b['median']}%, nine in ten POIs over {b['p10']}% (houses "
                                "frame most, shop fronts few). details.window_trim adds the sill, lintel and "
                                "side strips vanilla uses (windowTrimBottom, windowTrim).",
                        cells=bare.get("windows", [])))
    return out


SPAWN_COMMAND = re.compile(r"(?:^|\^)\s*spawn\s")    # an SVS script command; '^' separates commands


def _wakes(props, maxima):
    """How each sleeper volume that spawns anyone wakes (flags' low 3 bits), passive ones left out. A volume spawns
    from its group maximum or from a spawn command in its SVS<index> script; the game reads a missing flag as 0."""
    flags = [int(x, 16) & 7 for x in props.get("SleeperVolumeFlags", "").split(",") if x.strip()]
    flags += [0] * (len(maxima) - len(flags))
    return [f for i, (f, n) in enumerate(zip(flags, maxima))
            if (n > 0 or SPAWN_COMMAND.search(props.get(f"SVS{i}", ""))) and f != 1]


def _wake_check(tier, props, maxima):
    """wake_types for the stats, and sleepers-mostly-active when a tier 4-5 POI leans on "active" rooms."""
    from prefab_builder import SLEEPER_WAKE_MIX
    findings = []
    wakes = _wakes(props, maxima)
    sneaky = sum(f == 0 for f in wakes)
    stats = dict(wake_types={SLEEPER_TRIGGER[min(f, 4)]: n for f, n in sorted(Counter(wakes).items())})
    if tier in ACTIVE_SHARE and len(wakes) >= 4 and sneaky > ACTIVE_SHARE[tier][0] * len(wakes):
        mix, (p75, p90) = SLEEPER_WAKE_MIX[tier], ACTIVE_SHARE[tier]
        findings.append(dict(check="sleepers-mostly-active", severity="warn" if sneaky > p90 * len(wakes) else "info",
                             message=f"{sneaky} of {len(wakes)} sleeper volumes are \"active\": they only wake on noise or "
                                     "being seen, so a player can walk up to most of them. In vanilla tier "
                                     f"{tier}, three POIs in four stay at or under {round(100 * p75)}% and nine in ten at or under "
                                     f"{round(100 * p90)}%. Overall they are {mix['active']}% active, {mix['attack']}% attack, "
                                     f"{mix['trigger']}% trigger and {mix['wander']}% wander. Deal the types out with "
                                     "sleeper_wakes and build trigger rooms with Builder.ambush."))
    return (stats if wakes else {}), findings


def _script_spawns(script: str) -> int:
    """The most an SVS script spawns, run as MinScript does, loops included. '^' separates commands."""
    lines = [w for w in (cmd.split() for cmd in script.split("^")) if w and not w[0].startswith("/")]
    labels = {w[1]: k for k, w in enumerate(lines) if w[0] == "label" and len(w) > 1}
    total, at, left = 0.0, 0, 0
    for _ in range(10_000):                                # a loop without an end
        if at >= len(lines):
            break
        w = lines[at]
        try:
            if w[0] == "spawn" and len(w) > 1:
                total += float(w[3] if len(w) > 3 else w[2] if len(w) > 2 else 1)
            elif w[0] == "loop" and len(w) == 3 and w[1] in labels:
                left = (int(w[2]) if left <= 0 else left) - 1
                if left > 0:
                    at = labels[w[1]]
        except ValueError:
            pass
        at += 1
    return math.ceil(total)


def _spawn_maxima(props: dict) -> list[int]:
    """The most each sleeper volume spawns: its group maximum and what its SVS<index> script adds. An old prefab lists only
    a group name for each volume, which the game gives 5 (PrefabSleeperVolumeList)."""
    fields = [s.strip() for s in props.get("SleeperVolumeGroup", "").split(",")]
    volumes = len([s for s in props.get("SleeperVolumeStart", "").split("#") if s.strip()])
    maxima = [int(s) if s.isdigit() else 0 for s in fields[2::3]]
    if len(fields) == volumes and not any(s.isdigit() for s in fields):
        maxima = [5] * volumes
    return [n + _script_spawns(props.get(f"SVS{i}", "")) for i, n in enumerate(maxima)]


def _woken_together(props: dict, n: int) -> list[set[int]]:
    """For each of the first n sleeper volumes, those the game wakes with it: itself, and the ones that share its
    SleeperVolumeGroupId. "trigger" volumes neither wake nor get woken by a link: only their channel spawns them
    (SleeperVolume.IsTriggerAndNoRespawn)."""
    ids = [x.strip() for x in props.get("SleeperVolumeGroupId", "").split(",")] + ["0"] * n
    flags = [int(x, 16) & 7 for x in props.get("SleeperVolumeFlags", "").split(",") if x.strip()] + [0] * n
    links = [i for i in range(n) if ids[i].isdigit() and int(ids[i]) and SLEEPER_TRIGGER[min(flags[i], 4)] != "trigger"]
    return [{i, *(j for j in links if i in links and ids[j] == ids[i])} for i in range(n)]


def _loot_fight(props: dict, loot: dict, index: int | None, maxima: list[int]) -> set[int]:
    """The volumes that wake when a player walks into the loot room: `index` (its own), others in the room, and those
    linked to any of them (_woken_together)."""
    if index is None:
        return set()
    starts, sizes = ([tuple(int(v) for v in s.split(",")) for s in props.get(k, "").split("#") if s.strip()]
                     for k in ("SleeperVolumeStart", "SleeperVolumeSize"))
    n = min(len(starts), len(sizes), len(maxima))
    cells = loot.get("_cells") or set()
    floor = {(x, z) for x, _, z in cells}
    here = {index}
    for i in range(n):
        shared = {(x, z) for x, y, z in cells if all(starts[i][k] <= c < starts[i][k] + sizes[i][k] for k, c in enumerate((x, y, z)))}
        if shared and (2 * len(shared) >= len(floor) or 2 * len(shared) >= sizes[i][0] * sizes[i][2]):
            here.add(i)
    together = _woken_together(props, n)
    return here.union(*(together[i] for i in here if i < n))


def _pacing(tier, props, rooms, loot, volume, floor=None):
    """Volume limits describe possible encounters. Markers are alternate sites, not extra zombies."""
    from prefab_builder import FEWEST_SLEEPERS, LARGE_GROUPS, SLEEPER_TARGETS, sleeper_total
    maxima = _spawn_maxima(props)
    active = [n for n in maxima if n > 0]
    wake_stats, wake_findings = _wake_check(tier, props, maxima)
    if tier not in SLEEPER_TARGETS or not active:
        return wake_stats, wake_findings
    target, peak = sleeper_total(tier, floor), SLEEPER_TARGETS[tier][1]
    quiet = sum(r["sleeper_sites"] == 0 for r in rooms)
    small = sum(n <= 2 for n in active)
    index = volume.get("volume") if volume else None
    fight = _loot_fight(props, loot, index, maxima) if loot else set()
    stash = sum(maxima[i] for i in fight if i < len(maxima)) if fight else None
    stats = dict(quiet_rooms=quiet, encounter_sizes=dict(Counter(active)), sleeper_spawn_max=sum(active),
                 tier_spawn_target=target, loot_spawn_max=stash, loot_spawn_target=peak)
    findings = []
    if sum(active) < FEWEST_SLEEPERS[tier]:
        findings.append(dict(check="few-sleepers", severity="warn",
                             message=f"{sum(active)} sleepers at most in the whole POI. Nine in ten vanilla tier {tier} POIs have "
                                     f"{FEWEST_SLEEPERS[tier]} or more, and the median is {SLEEPER_TARGETS[tier][0]}. "
                                     "`7dtd-kit poi edit rebalance-sleepers <src> <out>` raises the counts within the spawn "
                                     "spots there are."))
    # A short route can fall below the tier quota while still having plenty of variety.
    mostly_small = 4 * small >= 3 * len(active)
    flat = len(active) >= 3 and (len(set(active)) == 1 or
                                mostly_small and len(active) - small < LARGE_GROUPS[tier])
    if flat or (len(rooms) >= 4 and quiet == 0):
        findings.append(dict(check="uniform-sleeper-pacing", severity="info",
                             message=f"{small} of {len(active)} groups have one or two spawns at most. "
                                     f"{quiet} of {len(rooms)} indoor rooms have no normal sleeper sites. "
                                     f"Vary the groups and leave some rooms quiet. Use sleeper_plan for tier {tier} "
                                     f"with about {target} spawns across the route."))
    stats.update(wake_stats)
    findings += wake_findings
    ordinary = sorted(n for i, n in enumerate(maxima) if i not in fight and n > 0)
    typical = ordinary[len(ordinary) // 2] if ordinary else 0
    if loot and (not loot["open"] or volume) and (stash is None or stash < peak or stash <= typical):
        findings.append(dict(check="light-loot-encounter", severity="info", cells=[loot["at"]],
                             message=f"The stash has {'no matching volume' if stash is None else f'a fight of {stash} at most'}. "
                                     f"Plan a stronger fight than a typical room, around {peak} at tier {tier}: every volume in the "
                                     "loot room and those linked to them (Builder.sleeper_volume link=) wake together. "
                                     "Fit the volume to the room and check its normal spawn sites, or run "
                                     "`7dtd-kit poi edit rebalance-sleepers <src> <out>`."))
    return stats, findings


def design(cfg: Config, name_or_path: str, tier: int | None = None, refresh: bool = False) -> dict:
    base = find(cfg, name_or_path)
    props = xml_props(base)
    t = tier if tier is not None else int(props.get("DifficultyTier", "0") or 0)
    m = measure(cfg, base)
    g = m.pop("_grid")
    bare = m.pop("_bare")
    margins = m.pop("_margins")
    band = vanilla_band(cfg, t, refresh)
    findings = list(m["findings"]) + _ground_findings(g)
    s = m["stats"]
    findings += _detail_findings(cfg, s, band, t, props, bare)
    g_stats, g_find, gates = _gates(g, _trigger_records(g))
    s.update(g_stats)
    findings += g_find
    from . import layout
    wg_stats, wg_find = layout.weak_gated_doors(g, gates)
    s.update(wg_stats)
    findings += wg_find
    loot = _loot_room(g, gates)
    if loot:
        theme = " ".join([props.get("Tags", ""), props.get("ThemeTags", ""), base.name])
        vault = any(d["name"].startswith(("vaultDoor", "vaultHatch")) for d in loot["doors"])
        if not loot["open"] and (vault or loot["steel_wall_pct"] >= 50) and not STEEL_THEMES.search(theme):
            what = "behind a vault door" if vault else "a steel box"
            findings.append(dict(check="loot-room-vault", severity="warn",
                                 message=f"The loot room (around {tuple(loot['at'])}) is {what} ({loot['steel_wall_pct']}% of its "
                                         "walls steel). Vanilla tier 3: only 15 of 106 POIs have a vault door anywhere and ~5 "
                                         "put the loot in a steel-walled room (army camps, bunkers); most loot rooms use the "
                                         "building's own walls. Unless the theme calls for a vault (bank, gun shop), use a locked "
                                         "back office or storeroom, a room behind a door a key rack or switch elsewhere opens, "
                                         "an attic or basement reached by a hatch, or a hidden room behind a breakable wall.",
                                 cells=[tuple(loot["at"])]))
    if loot:
        quest = [(int(x), int(y), int(z)) for i, n in g.nim.items() if n == QUEST_LOOT for z, y, x in g.np.argwhere(g.type == i)]
        near = [q for q in quest if any(max(abs(q[0] - c[0]), abs(q[2] - c[2])) + 4 * abs(q[1] - c[1]) <= BY_STASH
                                        for c in loot["stash"])]
        s.update(quest_containers=len(quest), quest_containers_by_stash=len(near))
        if len(quest) >= 2 and len(near) > len(quest) / 2:
            findings.append(dict(check="quest-loot-at-stash", severity="warn",
                                 message=f"{len(near)} of the {len(quest)} {QUEST_LOOT} blocks stand within {BY_STASH} cells (one up or down counting as four) "
                                         "of the loot room's containers or a hero chest. Vanilla spreads them through the building (tier "
                                         "1-3: one in ten stands that near, and 4 of 342 POIs have over half of them there): one is the "
                                         "fetch satchel when a quest picks it and the rest turn into purses, backpacks and "
                                         "small piles, which is most of what a player finds to search on the way in. Set "
                                         "them down a room apart, on the route and in its dead ends.", cells=near[:20]))
    if loot and not _is_trader(props):                   # a trader's building has no loot room to keep players from
        from . import layout
        o_stats, o_find = layout.loot_from_outside(g, loot, gates, m["rooms"])
        s.update(o_stats)
        findings += o_find
    volume = _loot_volume(props, loot, g) if loot else None
    pacing, advice = _pacing(t, props, m["rooms"], loot, volume, s.get("floor_cells"))
    s.update(pacing)
    findings += advice
    if loot:
        loot.pop("_cells")
        loot["sleeper_volume"] = volume
    # a "trigger" volume has no sleepers until its channel fires (SleeperVolume.IsTriggerAndNoRespawn), so its box wakes nobody
    if (volume and not loot["open"] and volume.get("volume") is not None and volume["wakes"] not in ("passive", "trigger")
            and (volume["outside_room_pct"] > 30 or volume["layers_outside_storey"] >= SPILL_LAYERS)):
        findings.append(dict(check="loot-volume-wider-than-room", severity="warn",
                             message=f"The sleeper volume round the loot room (start {volume['box']['start']}, size "
                                     f"{volume['box']['size']}) has {volume['outside_room_pct']}% of its floor area outside "
                                     f"the room and {volume['layers_outside_storey']} of its layers on another storey. A volume wakes when a player steps into its box or makes a noise inside it, "
                                     "so the loot room's sleepers wake from the corridor or antechamber, before the door. "
                                     "Vanilla fits the box to the room (three in four loot rooms have none of it outside; one in "
                                     "eight has over 30%). Give the space outside its own volume, and make the loot room's "
                                     "trigger=\"attack\" (they go for whoever steps in; 45% of vanilla loot rooms) or fire it "
                                     "from a trigger_volume just inside the door (13%).",
                             cells=[tuple(loot["at"])]))
    # 90th percentile of distinct unlock sources in V3.5 Clear POIs. One switch can open several doors.
    usual_max = {1: 1, 2: 1, 3: 2, 4: 2, 5: 5}.get(t)
    if usual_max is not None and s["door_controls"] > usual_max:
        findings.append(dict(check="many-door-controls", severity="info",
                             message=f"{s['door_controls']} key racks or switches unlock doors. At least 90% of vanilla "
                                     f"tier {t} Clear POIs use {usual_max} or fewer. Keep useful exit shortcuts and "
                                     "replace repeated stops along the route with open passages or ordinary doors."))
    for k, label, hint in (
        ("debris_per_100_floor", "floor debris", "scatter garbage_decor1-3, newspaperDecor01-04, rubbishDecor, bloodDecor, "
                                                 "glassBroken_* under windows, cntTrashPile*, rubblePile* under damage"),
        ("wall_decor_per_100_floor", "wall decor", "exit signs, bulletin boards, clocks, conduit and pipes where they fit"),
        ("loose_loot_per_100_floor", "things to search lying about (not furniture, not the stash)",
         "cntTrashPile01-09, cntBagsRandomLootHelper, cntClothesPileFloor01, cntCoolerRandomLootHelper, sports bags and "
         "luggage, in houses laundry baskets and shoe piles, spread over the rooms (furnish.dress_room puts some in "
         "each room; furnish.LOOSE_LOOT / HOUSE_LOOT)"),
        ("surface_worn_pct", "exterior wear", "brickDestroyed / concreteDestroyed / *HalfDestroyed shapes on walls and parapet "
                                             "edges, a collapsed corner, holes; run `poi edit weather` for worn paint"),
        ("windows_broken_or_boarded_pct", "broken or boarded windows", "window01Broken/Broken02/Broken03, windowBoarded, "
                                                                     "empty frames"),
        ("lot_debris", "debris on the lot", "trash piles, rubble, garbage_decor, wrecked cars"),
    ):
        b = band.get(k) or {}
        if b and s.get(k, 0) < b.get("p25", 0):
            findings.append(dict(check=f"low-{k}", severity="warn",
                                 message=f"{label}: {s.get(k)} against a vanilla tier {t} band of {b['p25']}-{b['p75']} "
                                         f"(median {b['median']}). Add {hint}."))
    lb = band.get("loot_room_containers") or {}
    if lb and s.get("loot_room_containers", 0) > lb["p75"]:
        findings.append(dict(check="loot-room-overstocked", severity="warn",
                             message=f"{s['loot_room_containers']} things to search in the loot room against a vanilla "
                                     f"tier {t} band of {lb['p25']}-{lb['p75']} (median {lb['median']}). A tier 1 loot room "
                                     "is the hero chest, the infested cache, an ammo pile and one or two of a crate, a "
                                     "medic pile and a food pile (about five stash pieces together, seven in the whole "
                                     "POI); what stands round them is decoration (palletBrownBoxesTop, empty boxes), "
                                     "not more boxes to search.",
                             cells=[tuple(loot["at"])] if loot else []))
    if "infested" in props.get("QuestTags", "") and not any(n.startswith("cntQuestInfested") and (g.type == i).any() for i, n in g.nim.items()):
        findings.append(dict(check="no-infested-cache", severity="warn",
                             message=f"QuestTags has infested but there is no cntQuestInfestedT{max(1, min(t, 5))}LootHelper: "
                                     "the cache an infested quest pays out with, which vanilla sets beside the hero "
                                     "chest. Add one, or take infested off QuestTags."))
    house = "residential" in props.get("Tags", "").lower()
    tight = margins["corner"] + (margins["door"] if house else [])
    if margins["edges"] >= 8 and len(tight) > 0.1 * margins["edges"]:
        findings.append(dict(check="window-crowded", severity="warn",
                             message=f"{len(tight)} of {margins['edges']} window sides, seen from outside, run straight into "
                                     + ("a door or " if house else "") + "another wall, a chimney or a post, with no wall "
                                     "block between: there is no room for the side strip of the frame, and the sill "
                                     "ends in the door frame or the corner. Leave one wall block beside every window. "
                                     "Vanilla does in all but a few (over a tenth of a POI's window sides: 8 of 82 houses).",
                             cells=sorted(set(tight))[:20]))
    # the figure above counts the yard and porch too
    if s["floor_cells"] >= 100 and not s["loose_loot_inside"] and not s["quest_containers_inside"]:
        findings.append(dict(check="no-loose-loot-indoors", severity="warn",
                             message=f"Nothing to search lies about indoors ({s['loose_loot']} on the whole lot), and no "
                                     f"{QUEST_LOOT} stands there either: the rooms have furniture and the stash and "
                                     "nothing else. 4 of 345 vanilla tier 1-3 "
                                     "POIs with this much floor have none indoors. furnish.dress_room puts some in each "
                                     "room (furnish.LOOSE_LOOT / HOUSE_LOOT)."))
    rb = band.get("room_dressing_per_100_floor") or {}
    if rb:
        bare = [r for r in m["rooms"] if r["floor"] >= 30 and 100 * (r["debris"] + r["wall_decor"]) / r["floor"] < rb["p25"] / 2]
        if bare:
            findings.append(dict(check="bare-rooms", severity="warn",
                                 message=f"{len(bare)} rooms have less than half the vanilla p25 of floor debris + wall decor "
                                         f"({rb['p25']} per 100 floor cells).",
                                 rooms=[{k: r[k] for k in ("y", "x", "z", "floor", "debris", "wall_decor")} for r in bare[:15]]))
    order = {"error": 0, "warn": 1}
    findings.sort(key=lambda f: order.get(f["severity"], 2))
    return {"prefab": str(base), "tier": t, "stats": s, "vanilla_band": band, "findings": findings,
            "rooms": len(m["rooms"]), "loot_room": loot,
            "note": "Thresholds come from vanilla POIs of the tier. Not checked: flow (dead ends, detours outside, "
                    "one-way drops), rails missing for no visible reason, sight lines. Render and walk it for those."}
