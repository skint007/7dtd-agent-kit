"""Design checks for a POI: the things a player notices that a load check never will.

Each check is measured against the game's own POIs, so its thresholds come from vanilla rather than taste:
  - furniture: chairs beside desks instead of at them, wall furniture (file cabinets, single shelves, fridges,
    cupboards) standing in the open with nothing behind it
  - stairs: flights whose top step runs into a block face (the player has to jump), flights whose bottom step
    hangs in the air, hollow stair shapes sitting on full cubes (a triangular notch shows on the side)
  - false floors (trap doors): a trap group that splits a floor with no way round it, so a careful player can't
    avoid it
  - dressing: floor debris and wall decor per room and overall, against the vanilla band of the tier
  - exterior wear: share of the outside surface made of destroyed/broken shapes, broken windows, lot debris
  - paint direction: banded paints (trim, baseboard, wainscot, garage door) run up a 1-wide column, where vanilla
    only ever runs them sideways
  - loot room: what closes it off (door kind, lock, key rack / switch) and how much of its wall is steel; a vault door
    or steel box in a POI whose theme isn't military, a bunker or a bank reads as out of place
  - gated doors: trigger channels fired by nothing or firing nothing, and key racks / switches that can only be
    reached through the door they open

`design(cfg, prefab, tier)` returns the figures, the vanilla band and a list of findings with cells to look at.
"""

from __future__ import annotations

import json
import re
import struct
from collections import Counter, deque
from pathlib import Path

from ..config import Config
from .analyze import PrefabError, _game, _gamedata, find, xml_props

# Block families, by name. Measured on v3.4 vanilla POIs (see references/poi-design.md).
DEBRIS = re.compile(r"^(garbage_decor|bloodDecor|glassBroken|rubble|cntTrashPile|rubbishDecor|newspaperDecor|glassDebris|gore|"
                    r"cntBookPile0|paperDecor|.*:woodDebris|.*Destroyed|terrDestroyed|cntCardboard)", re.I)
WALL_DECOR = re.compile(r"^(conduit|pipe|sign(?!Letter)|wallClock|wallMirror|picture|painting|poster|lightSconce|vent|cobweb|"
                        r"spiderWeb|fireExtinguisher|bulletin)", re.I)
AGAINST_WALL = re.compile(r"^(cntFileCabinet|cntBookShelfSingle|cntBookShelf(?!Double)|cntFridge|cntCupboard|cntLocker|"
                          r"cntGunSafe|cntDresser|cntWardrobe|cntMedicineCabinet)", re.I)
DESK = re.compile(r"^(cntDesk|officeDesk|deskOffice|cntDeskWood)", re.I)
CHAIR = re.compile(r"^(officeChair|oldChair|chairWood|woodChair|chair\d|diningChair|metalChair)", re.I)
# Paints with a horizontal pattern (bands, boards, panels). Measured on all v3.4 vanilla prefabs: each runs as a
# 1-tall band along a wall hundreds of times and as a 1-wide vertical strip 0-6% of the time, so on a pillar or
# pilaster its bands stack up the column like a stack of plates.
HORIZONTAL_PAINTS = {39: "Cabinet_old_counter", 49: "Adobe_trim_white", 51: "Drywall_creme_baseboard", 57: "Corrugated_metal",
                     87: "Metal_plate_wall", 88: "Smokestack_red", 94: "Concrete_trim", 141: "Garage_door2",
                     177: "wainscotting_Red", 178: "wainscotting_Oak"}
# what vanilla paints on columns instead (pillar shapes and 1-wide strips): the default texture (paint 0), or
COLUMN_PAINTS = "76 concrete_wall, 161 Concrete_grey, 151 Concrete_white, 156 Concrete_red, 169 GraniteBlack, 118 oak"
# Loot containers that make a loot room: the editor's treasure-room set plus the classic stash pieces.
LOOT_ROOM = re.compile(r"(Safe|hardenedChest|cntLootChest|WeaponsBag|[Mm]unitions|ootlocker|AmmoPile|ammoPile|gunRack|armorRack|"
                       r"ammoDisplay|cntChest|cntWoodenChest|MedicLootPile|MedicalPile|FoodPile|cntQuestInfested)")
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
        from .scripts.poi_edit import rotate
        from .scripts.tts import Prefab, read_nim
        self.np = np
        self.base = base
        self.gd = _gamedata(cfg)
        _, self.nim = read_nim(str(base.with_name(base.name + ".blocks.nim")))
        p = Prefab(str(base.with_name(base.name + ".tts")))
        self.sx, self.sy, self.sz = p.sx, p.sy, p.sz
        self.raw = p.blocks
        self.damage = p.damage
        self.textures = p.textures
        self.tail = p.tail
        self.type = (p.blocks & 0xFFFF).astype(np.int64)
        self.rot = ((p.blocks >> 16) & 0x1F).astype(np.int64)
        child = (p.blocks & (1 << 30)) != 0
        self.type[child] = 0            # children are re-added from their parent below
        self.parent = {}                # child cell (x, y, z) -> parent cell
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
                        d = rotate((ox, oy, oz), r)
                        if d is None:
                            continue
                        c = (int(x) + d[0], int(y) + d[1], int(z) + d[2])
                        if self.inb(*c):
                            self.parent[c] = (int(x), int(y), int(z))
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
                        or cls == "Light" or "RailOnly" in n)   # edge rails: the cell itself can be stood in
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


# --- checks ---------------------------------------------------------------------------------------

def _furniture(g: _Grid) -> tuple[dict, list]:
    np = g.np
    findings, stats = [], {}
    # desks: the cells each desk covers, and its user side (+z of the desk at rotation 0, turned)
    desks = {}
    for z, y, x in np.argwhere(g.type != 0):
        n = g.name_id(int(g.type[z, y, x]))
        if DESK.match(n):
            r = int(g.rot[z, y, x]) % 4
            cells = [(int(x), int(y), int(z))] + [c for c, par in g.parent.items() if par == (int(x), int(y), int(z))]
            user = {0: (0, 1), 1: (1, 0), 2: (0, -1), 3: (-1, 0)}[r]
            desks[(int(x), int(y), int(z))] = (cells, user)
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
    free, total = [], 0
    for z, y, x in np.argwhere(g.type != 0):
        n = g.name_id(int(g.type[z, y, x]))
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
    stats["wall_furniture"] = total
    stats["wall_furniture_against_something_pct"] = round(100 * (total - len(free)) / max(1, total), 1)
    if total and len(free) > 0.15 * total:
        findings.append(dict(check="freestanding-wall-furniture", severity="warn",
                             message=f"{len(free)} of {total} file cabinets / single shelves / fridges / cupboards have open air "
                                     "behind them. Vanilla puts ~93% of them with their back to a wall or another piece "
                                     "(rotation r turns the back to south, west, north, east for r = 0..3).",
                             cells=[c[:3] for c in free[:20]]))
    return stats, findings


KNOCKED = re.compile(r"(?i)fallen|leaning|folded|broken")


def _facing(g: _Grid) -> tuple[dict, list]:
    """Props turned the wrong way, judged by each prop's own front (fronts.json): wall props (toilets, sinks, TVs,
    cabinets, hangings) with their front against a wall and their back to the room, and seats beside a table that
    face another way."""
    import fronts
    from .facing import NOT_SEAT, SEAT, SIDES, STEP, TABLE
    np = g.np
    backwards, away, wall_props, seats = [], [], 0, 0
    for z, y, x in np.argwhere(g.type != 0):
        x, y, z = int(x), int(y), int(z)
        n = g.name_id(int(g.type[z, y, x]))
        r = int(g.rot[z, y, x])
        if r > 3 or g.traits(n)["kind"] != "model":
            continue
        v = fronts.info(n)
        f = fronts.facing_at(n, r) if v else None
        if not f:
            continue
        if SEAT.search(n) and not NOT_SEAT.search(n):
            if KNOCKED.search(n):
                continue              # fallen / folded chairs lie any way
            tables = [s for s in SIDES if TABLE.search(g.name(x + STEP[s][0], y, z + STEP[s][1]) or "")]
            if len(tables) == 1:
                seats += 1
                if tables[0] != f:
                    away.append((x, y, z, n))
            continue
        if v["basis"] != "wall" or (v.get("hug") or 0) < 0.9 or v.get("share", 0) < 0.9 or v.get("n", 0) < 20:
            continue                  # vanilla doesn't set it one way against a wall: nothing to judge by
        fx, fz = STEP[f]
        front_wall, back_wall = g.solid(x + fx, y, z + fz), g.solid(x - fx, y, z - fz)
        if front_wall or back_wall:
            wall_props += 1
            if front_wall and not back_wall:
                backwards.append((x, y, z, n))
    stats = {"wall_props": wall_props, "wall_props_backwards": len(backwards), "seats_at_tables": seats,
             "seats_facing_away": len(away)}
    findings = []
    if backwards:
        findings.append(dict(check="prop-facing-wall", severity="warn",
                             message=f"{len(backwards)} of {wall_props} wall props face the wall with their back to the room. "
                                     "Props don't share a front (toilets, ATMs, wall clocks face south at rotation 0, most "
                                     "others north): place them with furnish.back_to / fronts.rot_back_to, and check one "
                                     "with `7dtd-kit poi facing <block> --render x.png`.",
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


def _stairs(g: _Grid) -> tuple[dict, list]:
    np = g.np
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
        if not thin and not g.traits(ahead)["stair"] and not g.traits(ahead_up)["stair"]:
            # top step: the cell ahead at the same height should be the landing
            if g.passable(x + dx, y, z + dz) and _full_block(g, x + dx, y + 1, z + dz):
                jump.append((x, y, z))
        bx, bz = x - dx, z - dz
        if not g.traits(g.name(bx, y - 1, bz))["stair"] and not g.traits(g.name(bx, y, bz))["stair"]:
            flights += 1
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
    return {"stair_flights": flights}, findings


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
    names = np.array([g.name_id(i) for i in range(max(g.nim) + 1)] if g.nim else [""], dtype=object)
    n_arr = names[g.type]
    for c, par in g.parent.items():
        x, y, z = c
        n_arr[z, y, x] = g.name(*par)
    is_debris = np.vectorize(lambda n: bool(n) and bool(DEBRIS.match(n)))(n_arr)
    is_wall = np.vectorize(lambda n: bool(n) and bool(WALL_DECOR.match(n)))(n_arr)
    solid = np.vectorize(lambda n: g.traits(n)["kind"] in ("solid", "terrain") and not g.traits(n)["walk"])(n_arr)
    below = np.zeros_like(solid)
    below[:, 1:, :] = solid[:, :-1, :]
    floor = g.inside & ~solid & below
    rooms = []
    for y in range(1, g.sy - 1):
        lvl = floor[:, y, :] & ~np.vectorize(lambda n: g.traits(n).get("door", False))(n_arr[:, y, :])
        if lvl.sum() < 12:
            continue
        lab = _components(lvl)
        groups = {}
        for (x, z), k in lab.items():
            groups.setdefault(k, []).append((x, z))
        for cells in groups.values():
            if len(cells) < 16:
                continue
            deb = sum(1 for x, z in cells if is_debris[z, y, x])
            wd = sum(1 for x, z in cells for dy in (0, 1, 2) if y + dy < g.sy and is_wall[z, y + dy, x])
            xs = [c[0] for c in cells]
            zs = [c[1] for c in cells]
            rooms.append(dict(y=y, x=(min(xs), max(xs)), z=(min(zs), max(zs)), floor=len(cells), debris=deb, wall_decor=wd))
    total_floor = int(floor.sum())
    return dict(floor_cells=total_floor, debris=int((floor & is_debris).sum()),
                wall_decor=int((g.inside & is_wall).sum()), rooms=rooms, _n=n_arr, _solid=solid)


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
    windows = np.vectorize(lambda n: bool(n) and "window" in n.lower())(n_arr) & adj
    broken_w = windows & np.vectorize(lambda n: bool(n) and ("Broken" in n or "Boarded" in n or "Empty" in n))(n_arr)
    is_debris = np.vectorize(lambda n: bool(n) and bool(DEBRIS.match(n)))(n_arr)
    return dict(surface=int(surf.sum()), surface_worn_pct=round(100 * float((surf & worn).sum()) / max(1, int(surf.sum())), 1),
                surface_damaged_pct=round(100 * float((surf & (g.damage > 0)).sum()) / max(1, int(surf.sum())), 1),
                windows=int(windows.sum()), windows_broken_or_boarded_pct=round(100 * float(broken_w.sum()) / max(1, int(windows.sum())), 1),
                lot_debris=int((out & is_debris).sum()))


FACE_DIR = {2: (0, 1), 3: (-1, 0), 4: (0, -1), 5: (1, 0)}      # paint byte -> outward direction (north, west, south, east)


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
            if pnt in HORIZONTAL_PAINTS and not g.solid(x + dx, y, z + dz):
                faces.setdefault((x, z, f), {})[y] = (pnt, pillar)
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
                if len(run) >= 3 and column >= 2 * len(run) / 3:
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
        findings.append(dict(check="banded-paint-on-column", severity="warn",
                             message=f"{len(strips)} pillars / pilasters / narrow strips 3+ tall are painted with a banded paint "
                                     f"({', '.join(f'{p} {HORIZONTAL_PAINTS[p]}' for p in used)}). Its stripes run sideways, so up a "
                                     "column they stack like plates; vanilla never runs these paints vertically. Keep them for "
                                     f"horizontal bands (sills, slab edges, parapet caps) and paint columns with {COLUMN_PAINTS}, "
                                     "or the shape's own texture.",
                             cells=[(x, y, z) for x, y, z, *_ in strips[:20]]))
    return {"banded_columns": len(strips)}, findings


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
        self.children_of = {}
        for c, par in g.parent.items():
            self.children_of.setdefault(par, []).append(c)

    def inb(self, x, y, z):
        return self.g.inb(x, y, z)

    def name(self, x, y, z):
        return self.g.name(x, y, z) or "air"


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
                                 message=f"{len(stuck)} key racks / switches can only be reached through the door they open "
                                         "(walking; breaking in isn't modelled). Right for an exit door (the key at the end of "
                                         "the route opens a door back by the entrance; vanilla does this in about a third of "
                                         "its gated POIs). Wrong if the door is on the way in: the player has to break it and "
                                         "the key does nothing. Prove the intent in the build with furnish.walk(gates=...).",
                                 cells=stuck[:20]))
    return {"gated_doors": len(gates)}, findings, gates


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
    while q and len(seen) < 900:
        c = q.popleft()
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
    return dict(containers=len(best), at=best[0], room_cells=len(seen), open=len(seen) >= 900, doors=list(doors.values()),
                steel_wall_pct=round(100 * steel / max(1, sum(walls.values()))))


def measure(cfg: Config, base: Path) -> dict:
    g = _Grid(cfg, base)
    f_stats, f_find = _furniture(g)
    s_stats, s_find = _stairs(g)
    t_stats, t_find = _traps(g)
    p_stats, p_find = _paint_columns(g)
    o_stats, o_find = _facing(g)
    d = _rooms_and_dressing(g)
    ext = _exterior(g, d.pop("_n"), d.pop("_solid"))
    fl = max(1, d["floor_cells"])
    stats = dict(floor_cells=d["floor_cells"], debris=d["debris"], debris_per_100_floor=round(100 * d["debris"] / fl, 1),
                 wall_decor=d["wall_decor"], wall_decor_per_100_floor=round(100 * d["wall_decor"] / fl, 1),
                 **ext, **f_stats, **s_stats, **t_stats, **p_stats, **o_stats)
    return dict(stats=stats, rooms=d["rooms"], findings=f_find + s_find + t_find + p_find + o_find, _grid=g)


BANDED = ("debris_per_100_floor", "wall_decor_per_100_floor", "surface_worn_pct", "windows_broken_or_boarded_pct", "lot_debris",
          "wall_furniture_against_something_pct")


def vanilla_band(cfg: Config, tier: int, refresh: bool = False) -> dict:
    """p25 / median / p75 of the design figures over vanilla POIs of a tier (cached; first run takes a few minutes)."""
    poi_dir = _game(cfg) / "Data/Prefabs/POIs"
    stamp = int(poi_dir.stat().st_mtime)
    cache = cfg.cache_dir / "poi" / f"design-tier{tier}-{stamp}.json"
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
        if not base.with_name(base.name + ".tts").is_file():
            continue
        try:
            m = measure(cfg, base)
            m.pop("_grid", None)
        except Exception:
            continue
        n += 1
        for k in BANDED:
            vals[k].append(m["stats"].get(k, 0))
        rooms += [r for r in m["rooms"] if r["floor"] >= 30]

    def band(v):
        v = sorted(v)
        if not v:
            return {}
        q = lambda f: v[min(len(v) - 1, int(round(f * (len(v) - 1))))]
        return {"p25": q(0.25), "median": q(0.5), "p75": q(0.75)}

    out = {"tier": tier, "vanilla_pois": n, **{k: band(v) for k, v in vals.items()},
           "room_dressing_per_100_floor": band([100 * (r["debris"] + r["wall_decor"]) / r["floor"] for r in rooms])}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return out


def design(cfg: Config, name_or_path: str, tier: int | None = None, refresh: bool = False) -> dict:
    base = find(cfg, name_or_path)
    props = xml_props(base)
    t = tier if tier is not None else int(props.get("DifficultyTier", "0") or 0)
    m = measure(cfg, base)
    g = m.pop("_grid")
    band = vanilla_band(cfg, t, refresh)
    findings = list(m["findings"])
    s = m["stats"]
    g_stats, g_find, gates = _gates(g, _trigger_records(g))
    s.update(g_stats)
    findings += g_find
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
    if not gates and t >= 2:
        findings.append(dict(check="no-gated-door", severity="info",
                             message="No door is opened by a key rack or switch. Vanilla gates one in about half of its "
                                     "tier 2-4 POIs (49 of 106 at tier 3): a locked door on the route, and its key rack "
                                     "(houses keyRackWood01, shops/offices keyRackBoxMetal01) or power switch (industrial) "
                                     "~10 blocks away in a side room. furnish.gated_door does the wiring."))
    for k, label, hint in (
        ("debris_per_100_floor", "floor debris", "scatter garbage_decor1-3, newspaperDecor01-04, rubbishDecor, bloodDecor, "
                                                 "glassBroken_* under windows, cntTrashPile*, rubblePile* under damage"),
        ("wall_decor_per_100_floor", "wall decor", "pictures, wall clocks, posters, exit signs, bulletin boards, conduit and pipes"),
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
