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


def measure(cfg: Config, base: Path) -> dict:
    g = _Grid(cfg, base)
    f_stats, f_find = _furniture(g)
    s_stats, s_find = _stairs(g)
    t_stats, t_find = _traps(g)
    d = _rooms_and_dressing(g)
    ext = _exterior(g, d.pop("_n"), d.pop("_solid"))
    fl = max(1, d["floor_cells"])
    stats = dict(floor_cells=d["floor_cells"], debris=d["debris"], debris_per_100_floor=round(100 * d["debris"] / fl, 1),
                 wall_decor=d["wall_decor"], wall_decor_per_100_floor=round(100 * d["wall_decor"] / fl, 1),
                 **ext, **f_stats, **s_stats, **t_stats)
    return dict(stats=stats, rooms=d["rooms"], findings=f_find + s_find + t_find)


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
    band = vanilla_band(cfg, t, refresh)
    findings = list(m["findings"])
    s = m["stats"]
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
            "rooms": len(m["rooms"]),
            "note": "Thresholds come from vanilla POIs of the tier. Not checked: flow (dead ends, detours outside, "
                    "one-way drops), rails missing for no visible reason, sight lines. Render and walk it for those."}
