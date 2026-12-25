"""How the game's own POIs are built, measured once: every block shape's geometry and usage, and the blocks
vanilla puts in each part of a building, by theme.

An agent with only `fill(..., "concreteShapes:cube")` to hand builds boxes: plain cubes are under half of a
vanilla POI's structure (median 46%) and were 50-90% of the first scripted ones. The rest is about 2,500 shapes
nobody can learn by reading a list, so this module reads the game instead:

  - scripts/shapes.json (ships with the kit): each shape's bounding box, volume, centre of mass and face coverage,
    measured from its mesh, and the side it faces. scripts/shapes.py turns that into rotations. Rebuilt by
    `7dtd-kit poi shapes --rebuild` (needs uv, like renders).
  - vanilla usage (measured from the installed game on first use, cached per game build and SCAN_CODE): where
    vanilla puts each shape (how often, what stands on each side of it, in which part of a building, in which POIs),
    and the palette: per theme (residential, commercial, industrial...) and per part of a building (outside walls
    and their top and bottom courses, inside walls, floors, ceilings, roofs, the lot), the materials, shapes, paints
    and props vanilla uses there.

`Scan` is the per-prefab reading both come from; `poi design` uses it to grade a prefab's detail against the same
parts.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from ..config import Config
from .analyze import PrefabError, _code_key, _game, _gamedata, _vanilla_stamp, find, vanilla_only, xml_props

SCRIPTS = Path(__file__).resolve().parent / "scripts"
SHAPES = SCRIPTS / "shapes.json"
SURFACES = SCRIPTS / "surfaces.npz"

AIR, PART, FULL, MODEL, TERRAIN, OTHER = range(6)
# The kit files Scan and the vanilla tables are computed by (paths under sdtdkit/poi). The vanilla cache is keyed on
# a hash of them, so an edit to one measures vanilla again.
SCAN_CODE = ("catalog.py", "analyze.py", "scripts/shapes.py", "scripts/shapes.json", "scripts/tts.py",
             "scripts/poi_edit.py", "scripts/gamedata.py")
# Parts of a building a structural cell can belong to (a cell in a one-thick outside wall is both wall_out and
# wall_in; a slab between storeys is both floor and ceiling).
ROLES = {
    "wall_out": "outside walls (between the bottom and top course)",
    "wall_out_top": "top course of outside walls: parapets, eaves, cornices",
    "wall_out_base": "bottom course of outside walls: plinths, foundation lines",
    "wall_in": "inside walls (between floor and ceiling)",
    "wall_in_top": "inside walls where they meet the ceiling: crown moulding",
    "wall_in_base": "inside walls where they meet the floor: baseboards",
    "floor": "floors of rooms",
    "ceiling": "ceilings of rooms",
    "roof": "roof surface",
    "lot": "the lot outside: kerbs, fences, paths",
}
THEMES = ("residential", "countryresidential", "commercial", "downtown", "industrial", "rural", "countrytown",
          "wilderness", "oldwest")
WINDOW = re.compile(r"(?i)window")
NOT_WINDOW = re.compile(r"(?i)trim|curtain|blind|shutter|awning|sill|drapes")
SLEEPER = re.compile(r"(?i)sleeper|^cntQuest|^spawn")
TRIM = re.compile(r"trim|sill|shutter|awning|gutter", re.I)
WINDOW_TRIM = re.compile(r"window.*trim|sill|shutter|awning", re.I)
# Shares of the view through a cell a shape's solid parts block (shapes.json blocks): under SCREEN along every axis,
# it is a screen a wall shows through; ROOF or more of the view up, it keeps the sky off the air under it.
SCREEN = 0.25
ROOF = 0.8
# A shape no thicker than FLAT lying against a cell face lies flat there: road paint (0.004), plates (0.1), sidewalk
# plates (0.15). Lying on the ground outdoors it is a decal on the lot, not part of a wall.
FLAT = 0.16
# Road structures: a deck over a road reads like a canopy over pumps, so these are not graded as buildings and stay
# out of vanilla's building figures (bridge_*, rwg_bridge_*, departure_bridge_*, perishton_bridge, perishton_tunnel_*,
# culvert_01). Their shapes still count in shape usage.
NOT_BUILDING = re.compile(r"(?i)(?:^|_)(?:bridge|tunnel)(?:_|\d|$)|^culvert_")
SIX = ("top", "bottom", "north", "west", "south", "east")
SLOT_LETTERS = "TBNWSEM"         # paint slots as shapes.json names them: the six faces' and the middle one (M, unpaintable)
VEC = {"top": (0, 1, 0), "bottom": (0, -1, 0), "north": (0, 0, 1), "south": (0, 0, -1), "east": (1, 0, 0), "west": (-1, 0, 0)}


# Paints that read as bare concrete, and unpainted concrete blocks. Measured on v3.5 vanilla outside walls (the
# faces of the body and bottom course looking at outdoor air): the median house and farm shows 1-5%, the median shop
# 11-12%, downtown 18%, and nine in ten POIs of a theme stay under 23-33% (downtown 42%). The first scripted pack ran
# 27-96% (median 64%): concrete boxes.
WALLS = ("wall_out", "wall_out_base")       # the outside walls a player walks past: the body and the bottom course
MIN_WALL_FACES = 60                         # fewer outside wall faces than this: a kiosk or a ruin, not graded
BARE_CONCRETE = frozenset((2, 6, 76, 91, 94, 98, 99, 151, 161, 162, 182))
_SLOTS = None
_UPRIGHT = None
_UP = None
_DOWN = None


def _scripts_on_path():
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))


def _face_slots() -> dict:
    """rotation -> world side -> the paint slot (index into SIX) of the block's own face that ends up there
    (45-degree turns, 24 and up, are left out)."""
    global _SLOTS
    if _SLOTS is None:
        import numpy as np
        _scripts_on_path()
        import shapes as shapes_mod
        offsets = {r: {s: tuple(int(c) for c in shapes_mod.ROT[r] @ np.array(VEC[s])) for s in SIX} for r in range(24)}
        _SLOTS = {r: {world: SIX.index(own) for own in SIX for world in SIX if offsets[r][own] == VEC[world]} for r in range(24)}
    return _SLOTS


def _up_axis():
    """rotation -> the shape's own axis (0 x, 1 y, 2 z) that points up as placed. 45-degree turns (24 and up) keep
    y up."""
    global _UP
    if _UP is None:
        import numpy as np
        slots = _face_slots()
        table = np.ones(32, np.int8)
        for r in range(24):
            table[r] = (1, 1, 2, 0, 2, 0)[slots[r]["top"]]        # SIX order: top bottom north west south east
        _UP = table                                       # whole, so a scan on another thread never sees it half built
    return _UP


def _down_face():
    """rotation -> the shape's own face (index into SIX) that looks down as placed. 45-degree turns keep y up."""
    global _DOWN
    if _DOWN is None:
        import numpy as np
        slots = _face_slots()
        table = np.ones(32, np.int8)
        for r in range(24):
            table[r] = slots[r]["bottom"]
        _DOWN = table                                     # whole, so a scan on another thread never sees it half built
    return _DOWN


def _flat(g: dict | None) -> int:
    """The own faces (bits in SIX order) a shape lies flat against: no thicker than FLAT across from that face, and
    touching it."""
    if not g:
        return 0
    out = 0
    for i, (axis, high) in enumerate(((1, True), (1, False), (2, True), (0, False), (2, False), (0, True))):
        lo, hi = g["lo"][axis], g["hi"][axis]
        if hi - lo <= FLAT and (hi >= 0.98 if high else lo <= 0.02):
            out |= 1 << i
    return out


def _touch(g: dict | None) -> int:
    """The own faces (bits in SIX order) a shape's bounding box reaches; a shape with no geometry reaches all six."""
    if not g:
        return 0b111111
    lo, hi = g["lo"], g["hi"]
    return sum(1 << i for i, ok in enumerate((hi[1] >= 0.98, lo[1] <= 0.02, hi[2] >= 0.98, lo[0] <= 0.02, lo[2] <= 0.02,
                                              hi[0] >= 0.98)) if ok)


def _panel(g: dict | None) -> bool:
    """A thin panel across a whole cell (a trellis, a railing, bars): no thicker than FLAT one way across and
    spanning the cell the other way. A ladder is narrower and an open truss fills the cell."""
    if not g:
        return False
    ex, ez = (g["hi"][i] - g["lo"][i] for i in (0, 2))
    return (ex <= FLAT and ez >= 0.95) or (ez <= FLAT and ex >= 0.95)


def is_building(name: str) -> bool:
    """False for road structures (NOT_BUILDING): bridges, tunnels and culverts."""
    return not NOT_BUILDING.search(name)


def _upright():
    """[see-through axes (Names see_through), rotation] -> the world axes a screen is seen through along as placed
    (bits: 1 x, 2 z); an axis the turn stands upright drops out. A 45-degree turn (24 and up) stands a screen across
    the cell's diagonal, so it is seen through both ways."""
    global _UPRIGHT
    if _UPRIGHT is None:
        import numpy as np
        slots = _face_slots()
        table = np.zeros((4, 32), np.int8)
        for bits in range(4):
            for axis, faces in ((1, ("east", "west")), (2, ("north", "south"))):
                if bits & axis:
                    for r in range(24):
                        world = next(w for w in SIX if SIX[slots[r][w]] in faces)     # where that side ends up
                        table[bits, r] |= {"east": 1, "west": 1, "north": 2, "south": 2}.get(world, 0)
            table[bits, 24:] = 3 if bits else 0
        _UPRIGHT = table                                  # whole, so a scan on another thread never sees it half built
    return _UPRIGHT


def by_paint(found: Counter) -> Counter:
    """finishes() keyed (material, paint) only. Counts are faces, in fractions where a face shows several slots."""
    out = Counter()
    for (m, p, _t), n in found.items():
        out[(m, p)] += n
    return out


def paint_textures() -> dict:
    """paint id -> the texture it shows (painting.xml TextureId), with the current call's mods' paints."""
    from .scripts import gamedata
    return gamedata.current().paint_texture


def bare_textures() -> frozenset:
    """The textures that read as bare concrete: those vanilla's BARE_CONCRETE paints show (unpainted concrete blocks
    show paint 2's), whatever block carries them. Vanilla's, so a mod that repaints paint 2 doesn't make its new
    texture concrete."""
    from .scripts import gamedata
    with vanilla_only():
        return frozenset(t for p, t in gamedata.current().paint_texture.items() if p in BARE_CONCRETE)


def bare_share(found: Counter) -> float:
    """Share (0-100) of the faces finishes() counted that show bare concrete."""
    bare, total = bare_textures(), sum(found.values()) or 1
    return round(100 * sum(n for (_m, _p, t), n in found.items() if t in bare) / total, 1)


def load_shapes(path: Path = SHAPES) -> dict:
    if not path.is_file():
        raise PrefabError(f"No shapes table at {path}; run: 7dtd-kit poi shapes --rebuild")
    return json.loads(path.read_text())["shapes"]


# --- names: what each block is, shared by every prefab read --------------------------------------------

def _see_through(key: str, g: dict | None) -> int:
    """A screen a player sees through, as the axes at rotation 0 a player looks through it along (bits: 1 x, 2 z; 0:
    not a screen): a shape standing the full cell height whose solid parts (shapes.json blocks) hide under SCREEN
    of the view through the cell along every axis. It is looked through along x when it reaches half way across
    the cell along z or more, and the other way round, so a pole too narrow to stand across the cell stays part of
    the wall behind it. Bars, railings, chain-link and ladders hide nothing, straight, at a corner, on the diagonal
    or broken. A diagonal plate half hides 50%, a broken board fence 42% and a braced post 28%, so they hide what
    is behind them. Trim and windows are part of the wall they sit on, whatever their shape."""
    if not g or TRIM.search(key) or (WINDOW.search(key) and not NOT_WINDOW.search(key)):
        return 0
    ex, ey, ez = (min(1.0, hi) - max(0.0, lo) for lo, hi in zip(g["lo"], g["hi"]))
    if ey < 0.75 or max(g.get("blocks", (1, 1, 1))) >= SCREEN:
        return 0
    return (1 if ez >= 0.5 else 0) | (2 if ex >= 0.5 else 0)


def _pitched(g: dict | None) -> tuple:
    """Per own axis (x, y, z) as it may point up: whether a shape is a piece of a sloping roof (a wedge, a ramp, a
    slope plate). It hides half the view up or more, but fills under 0.9 of what it hides over its own height,
    which a cube, a half block, a plate or a corner post fills whole. An open mesh counts when it's thicker than FLAT."""
    if g is None:
        return (False,) * 3
    size = [min(1.0, hi) - max(0.0, lo) for lo, hi in zip(g["lo"], g["hi"])]
    vol = g.get("vol")
    return tuple(b >= 0.5 and (h > FLAT if vol is None else vol < 0.9 * b * h)
                 for b, h in zip(g.get("blocks", (1, 1, 1)), size))


def _fill(g: dict | None) -> float | None:
    """At most how much of its own cell a shape fills (None: an open mesh, a pane or a fence). vol is the whole
    mesh's, so a shape that reaches into the cells around it is also held to its bounding box clipped to the cell
    and to the view through the cell it blocks along each axis (blocks): arch3mFull's mesh fills 1.024 cells but its
    own cell only above half height, and a destroyed 3x3 trap block's mesh fills 1.75 cells with its own cell open
    to the sky. A whole 3x3 trap block fills its own cell as well as the eight around it."""
    vol = (g or {}).get("vol")
    if vol is None:
        return None
    box = 1.0
    for lo, hi in zip(g["lo"], g["hi"]):
        box *= max(0.0, min(1.0, hi) - max(0.0, lo))
    return min(vol, box, *g.get("blocks", (1, 1, 1)))


def _slots(g: dict | None) -> tuple:
    """Per local cell face (SIX order), the paint slots it is drawn from as ((slot, share), ...), shares adding up
    to 1: shapes.json slots ("B50N50", or "N" for one slot), or else the face's own slot."""
    table = (g or {}).get("slots", {})
    out = []
    for letter in SLOT_LETTERS[:6]:
        parts = [(SLOT_LETTERS.index(k), int(v or 100)) for k, v in re.findall(r"([TBNWSEM])(\d*)", table.get(letter, letter))]
        total = sum(v for _k, v in parts)
        out.append(tuple((k, v / total) for k, v in parts))
    return tuple(out)


def _drawn(pr: dict, mod: tuple | None = None) -> tuple:
    """The model a Shape=New block or shape draws: (Model in lower case, ModelOffset as numbers, its mod's (bundle,
    prefab) or None for a vanilla model). As the renderer reads them (build_scene.shape_model, model_offset): paths
    ignore case and the offset defaults to 1,0,1, so "@:Shapes/CUBE.fbx" at "1, 0, 1" is vanilla's cube. An offset
    that isn't three numbers counts as the default: one bad mod block must not stop the scan."""
    try:
        offset = tuple(float(c) for c in (pr.get("ModelOffset") or "1,0,1").split(","))
    except ValueError:
        offset = ()
    return (pr.get("Model") or "").lower(), offset if len(offset) == 3 else (1.0, 0.0, 1.0), mod


class Names:
    """Per block name: structural or not, its shape, material, and the flags the readings need.

    Geometry comes from the vanilla table (shapes.json, `geo`), by shape name. With mods loaded (gd from a call with
    mods), a Shape=New block that draws another model than in vanilla (a mod's own "#@modfolder:" model, or a shape
    a mod points at another model) takes the geometry of that model instead: a vanilla shape's that draws it, or
    else measured (mod_geometry). prepare() measures a prefab's names in one go."""

    def __init__(self, gd, geo: dict):
        import numpy as np
        self.np = np
        self.gd, self.geo = gd, geo
        self.ids = {"": 0, "air": 0}
        self.rows = [dict(name="", kind=AIR, key="", base="", plain=False, roofing=(False,) * 3,
                          covers=(False,) * 3, pitched=(False,) * 3, window=False, trim=False,
                          see_through=0, flat=0, panel=False, touch=0, door=None, tex=(0,) * 7, slots=_slots(None), hide={})]
        self._arrays = None
        self._vanilla = None            # the game's own GameData when gd has mods loaded (manifest.json names them)
        if gd.mod_paths:
            from .scripts import gamedata
            with vanilla_only():
                self._vanilla = gamedata.current()
        self._by_model = None           # _drawn(...) of a vanilla model -> a vanilla table key that draws it
        self._measured = {}             # model -> geometry measured for this call's mods

    def _model(self, name: str, p: dict) -> tuple | None:
        """What a Shape=New block draws when a mod changed it (_drawn): None when it draws what it draws in vanilla,
        or with no mods."""
        if self._vanilla is None or p.get("Shape") != "New" or not p.get("Model"):
            return None
        want = _drawn(p, self.gd.mod_model(name))
        return None if want == _drawn(self._vanilla.props(name)) else want

    def _vanilla_key(self, model: tuple) -> str | None:
        """A vanilla table entry measured from this model, if any (shapes, then blocks with their own model, as
        shape_geometry.main reads them)."""
        if self._by_model is None:
            v, found = self._vanilla, {}
            for k in self.geo:
                found.setdefault(_drawn(v._props(v.shapes, k) if k in v.shapes else v.props(k)), k)
            self._by_model = found
        return self._by_model.get(model)

    def prepare(self, names) -> None:
        """Measure, in one run, the models these block names draw that the vanilla table has no entry for, so a
        scan starts at most one measuring subprocess, and none when no name draws a mod-changed model. Scan passes
        the names its prefab places; gid() reads what this measured and measures nothing itself."""
        todo = set()
        for name in names:
            if name not in self.ids:
                m = self._model(name, self.gd.props(name))
                if m and m not in self._measured and self._vanilla_key(m) is None:
                    todo.add(m)
        if todo:
            self._measured.update(mod_geometry(sorted(todo, key=str)))

    def _geometry(self, name: str, key: str, p: dict) -> tuple[dict | None, str | None, bool]:
        """The geometry a block draws, the vanilla table entry it comes from (None for a measured mod model), and
        whether it is final: the table's for its shape, or for a mod-changed model (see Names). Not final for a mod
        model prepare() hasn't measured (a name one prefab's block map lists but never places): gid() doesn't keep
        that row, so a later prefab that places the block gets it measured."""
        m = self._model(name, p)
        if m is None:
            return self.geo.get(key), key, True
        k = self._vanilla_key(m)
        if k is not None:
            return self.geo[k], k, True
        return self._measured.get(m), None, m in self._measured

    def gid(self, name: str) -> int:
        i = self.ids.get(name)
        if i is not None:
            return i
        p = self.gd.props(name)
        shape = p.get("Shape", "")
        key = name.split(":", 1)[1] if ":" in name else name
        g, src, final = self._geometry(name, key, p)
        row = dict(name=name, key=key, base=name.split(":", 1)[0], plain=False, roofing=(False,) * 3,
                   covers=(False,) * 3, pitched=(False,) * 3, window=False, trim=False,
                   see_through=0, flat=0, panel=False, touch=0, door=None)
        tex = [int(t) for t in str(p.get("Texture") or "0").replace(" ", "").split(",") if t.isdigit()] or [0]
        tex = (tex + [tex[0]] * 7)[:7]                     # per paint slot, unpainted; missing slots take the first, as in game
        row["paintable"] = p.get("Mesh", "opaque") == "opaque"                             # glass ignores paint, as in game
        alt = str(p.get("ShapeAltTexture") or "").replace(" ", "").split(",")              # a shape's own face textures
        row["tex"] = tuple(int(a) if i < len(alt) and alt[i].isdigit() else t for i, (t, a) in enumerate(zip(tex, alt + [""] * 7)))
        row["slots"] = _slots(g if shape == "New" else None)
        row["hide"] = {SLOT_LETTERS.index(k): v for k, v in re.findall(r"(.)(.)", (g or {}).get("hide", "") if shape == "New" else "")}
        if p.get("BlockTag") == "Door" and not name.startswith("cnt"):       # armoires are tagged Door too
            row["door"] = self.gd.multidim(name) or (1, 1, 1)
        if name.startswith("terr") or shape == "Terrain":
            row["kind"] = TERRAIN
        elif shape == "New" and (p.get("Class") == "Loot" or name.startswith("cnt")):
            row["kind"] = MODEL                              # cabinets and counters: furniture, not structure
        elif shape == "New":
            vol = g.get("vol") if g else None
            fill = _fill(g)                                  # its own cell's share, what the scan reads a cell by
            row["kind"] = FULL if fill is not None and fill >= 0.98 else PART
            # the cube shape, unless a mod made it draw another vanilla model (a half block, a trim cube) or a model of
            # its own that isn't a plain cube: a full block with every face covered, each drawn from its own slot
            row["plain"] = key == "cube" and (src == "cube" if src else row["kind"] == FULL and not g.get("slots")
                                              and min(g["cover"]) >= 0.99)
            # roofing, per own axis (x, y, z) as it may point up: whether it keeps the sky off the air under it. A
            # sloped roof plate fills a tenth of its cell and covers neither its top nor its bottom face, but blocks
            # the whole view up; turned on its side it blocks next to none.
            solid = g is None or (vol is not None and vol >= 0.3)
            row["roofing"] = tuple(solid or b >= ROOF for b in (g or {}).get("blocks", (1, 1, 1)))
            row["covers"] = tuple(solid or b > 0 for b in (g or {}).get("blocks", (1, 1, 1)))   # any of the view up
            row["pitched"] = _pitched(g)
            # Generic trim panels also run the full length of a wall, even under bare windows.
            row["trim"] = bool(WINDOW_TRIM.search(key)) and (vol is None or vol < 0.25)
            row["see_through"] = _see_through(key, g)
            row["flat"] = _flat(g)
            row["panel"] = bool(row["see_through"]) and _panel(g)
            row["touch"] = _touch(g)
        elif shape == "ModelEntity":
            row["kind"] = MODEL
        else:
            row["kind"] = OTHER
        if row["kind"] == FULL or shape != "New":
            row["touch"] = 0b111111                         # a full block or a legacy shape reaches every face
        row["window"] = row["kind"] in (PART, FULL, MODEL) and bool(WINDOW.search(key)) and not NOT_WINDOW.search(key)
        if final:
            self.ids[name] = len(self.rows)
        self.rows.append(row)
        self._arrays = None
        return len(self.rows) - 1

    def arrays(self) -> dict:
        if self._arrays is None:
            np = self.np
            self._arrays = {k: np.array([r[k] for r in self.rows]) for k in ("kind", "plain", "roofing", "covers", "pitched", "window", "trim", "see_through", "flat", "panel", "touch")}
        return self._arrays


def _shift(a, dz=0, dy=0, dx=0, fill=False):
    """a moved so that out[z, y, x] = a[z + dz, y + dy, x + dx]; cells that fall off the array read `fill`."""
    import numpy as np
    out = np.full_like(a, fill)
    src = [slice(None)] * 3
    dst = [slice(None)] * 3
    for i, d in enumerate((dz, dy, dx)):
        if d > 0:
            src[i], dst[i] = slice(d, None), slice(None, -d)
        elif d < 0:
            src[i], dst[i] = slice(None, d), slice(-d, None)
    out[tuple(dst)] = a[tuple(src)]
    return out


def _beside(a, fill=False):
    """True where any of the four horizontal neighbours is set."""
    return _shift(a, dx=1, fill=fill) | _shift(a, dx=-1, fill=fill) | _shift(a, dz=1, fill=fill) | _shift(a, dz=-1, fill=fill)


def _shift2(a, dz, dx):
    """A [z, x] mask moved so that out[z, x] = a[z + dz, x + dx]."""
    return _shift(a[:, None, :], dz=dz, dx=dx)[:, 0, :]


class Scan:
    """One prefab read into arrays (indexed [z, y, x]): what each cell is, which air is indoors, and the part of
    the building each structural cell belongs to."""

    def __init__(self, base: Path, names: Names):
        import numpy as np
        _scripts_on_path()
        from tts import CHILD_MASK, Prefab, read_nim
        self.np, self.names, self.base = np, names, base
        _, nim = read_nim(str(base.with_name(base.name + ".blocks.nim")))
        p = Prefab(str(base.with_name(base.name + ".tts")))
        self.sx, self.sy, self.sz = p.sx, p.sy, p.sz
        top = min(max(nim), 0xFFFF) if nim else 0          # block ids are 16 bits: a corrupt map must not size the table
        ids = (p.blocks & 0xFFFF).astype(np.int64)
        ids[(p.blocks & CHILD_MASK) != 0] = 0
        names.prepare(nim.get(int(i), "") for i in np.unique(ids))       # only the blocks the prefab places
        lut = np.array([names.gid(nim.get(i, "")) for i in range(top + 1)])
        ids[ids >= len(lut)] = 0
        self.gid = lut[ids]
        self.rot = ((p.blocks >> 16) & 0x1F).astype(np.int64)
        self.textures = p.textures
        a = names.arrays()
        self.kind = a["kind"][self.gid]
        self.struct = (self.kind == PART) | (self.kind == FULL)
        self.plain = a["plain"][self.gid]
        self.door = self._doors()
        self._zones = None

    def _doors(self):
        """Cells closed by a door: the door block and its other cells (the file stores only the parent)."""
        np = self.np
        from .scripts.poi_edit import child_offset
        out = np.zeros(self.gid.shape, bool)
        dims = {i: r["door"] for i, r in enumerate(self.names.rows) if r["door"]}
        for z, y, x in np.argwhere(np.isin(self.gid, list(dims))) if dims else ():
            dim = dims[int(self.gid[z, y, x])]
            for ox in range(-(dim[0] // 2), round(dim[0] / 2 + 0.1)):
                for oy in range(dim[1]):
                    for oz in range(-(dim[2] // 2), round(dim[2] / 2 + 0.1)):
                        dx, dy, dz = child_offset((ox, oy, oz), int(self.rot[z, y, x]))
                        c = (int(z) + dz, int(y) + dy, int(x) + dx)
                        if 0 <= c[0] < self.sz and 0 <= c[1] < self.sy and 0 <= c[2] < self.sx:
                            out[c] = True
        return out

    def zones(self) -> dict:
        """in_air / out_air: air (and props) indoors and outdoors. Indoors is under a roof and not reachable from
        the open by something three cells wide, so a doorway, a broken window or the strip under an eave doesn't
        turn a room into the outdoors, while an open shed or a collapsed front does.

        Upright screens a player sees through (bars, railings, chain-link: Names see_through) standing against a wall
        or a block and open to the sky or next to outdoor air are outdoor air too, so the wall behind them still faces
        the outdoors. So is a screen one cell in front of a wall with outdoor air beyond it, and the walkway between
        (bars along the edge of an overhang), unless the screen stands in a wall's own line (bars in a window, with
        a corridor behind). Shapes lying flat on the ground outdoors (road paint, sidewalk plates: Names flat) are
        outdoor air too: decals on the lot, which hide no wall. None of these take part in finding the indoors, so
        they never open a room. open_air is the outdoor air without them; solid is the structure less them; decals
        are the flat shapes; roofed is what stands under a roof (not just terrain) somewhere above it."""
        if self._zones is not None:
            return self._zones
        np = self.np
        a = self.names.arrays()
        terrain = self.kind == TERRAIN
        space = ~self.struct & ~terrain
        roof_s = a["roofing"][self.gid, _up_axis()[self.rot]] & self.struct
        roofed = _shift(np.logical_or.accumulate(roof_s[:, ::-1, :], axis=1)[:, ::-1, :], dy=1)
        covered = roofed | _shift(np.logical_or.accumulate(terrain[:, ::-1, :], axis=1)[:, ::-1, :], dy=1)
        passage = space & ~self.door                      # a closed door is a wall to the outdoors, however wide
        wide = passage.copy()                             # space with space all round it (3 x 3, level)
        for dz in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dz or dx:
                    wide &= _shift(passage, dz=dz, dx=dx, fill=True)
        reach = wide & ~covered
        reach[[0, -1], :, :] |= wide[[0, -1], :, :]
        reach[:, :, [0, -1]] |= wide[:, :, [0, -1]]
        while True:
            grow = (_beside(reach) | _shift(reach, dy=1) | _shift(reach, dy=-1)) & wide & ~reach
            if not grow.any():
                break
            reach |= grow
        fat = reach.copy()
        for dz in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dz or dx:
                    fat |= _shift(reach, dz=dz, dx=dx)
        fat[[0, -1], :, :] = True                         # beyond the prefab's sides is the open too
        fat[:, :, [0, -1]] = True
        open_air = space & (fat | ~covered)
        # shapes lying flat on the lot outdoors: on terrain or a block that reaches the top of its cell and is not a
        # screen panel standing upright (a trellis; a grate lying flat, a ladder or an open truss holds them) at the world's ground level or a kerb above it, with no indoor air
        # over it unless open air is beside it, and beside air standing on anything at that level or a block lower (a
        # kerb), or the world's ground past the prefab's edge, or joined to one that is through others: paving, a
        # slab on the ground (over a cellar too); not a wall top, a roof deck or a room's floor
        flat = self.struct & ((a["flat"][self.gid] >> _down_face()[self.rot]) & 1 > 0)
        level = self._ground_level()                      # 0: the prefab's bottom layer stands on the world's ground
        upright = a["panel"][self.gid] & (_upright()[a["see_through"][self.gid], self.rot] > 0)
        up = np.array((1, 0, 4, 5, 2, 3), np.int8)[_down_face()[self.rot]]          # the own face opposite the bottom
        reaches = (a["touch"][self.gid] >> up) & 1 > 0
        on_ground = _shift(terrain | self.struct, dy=-1, fill=level == 0)
        held = _shift(terrain | (self.struct & reaches & ~upright), dy=-1, fill=level == 0)
        lot_level = np.zeros((1, self.sy, 1), bool)        # the world's ground level and a kerb above it
        if level is not None:
            lot_level[:, level:level + 2, :] = True
        lying = flat & held & lot_level & (~_shift(space & ~open_air, dy=1) | _beside(open_air, fill=True))
        street = space & on_ground
        decals = lying & _beside(street | (space & _shift(street, dy=-1)))
        if level is not None:                             # past the edge, the world's ground and a kerb on it
            decals[:, level:level + 2, :] |= (lying & _beside(np.zeros_like(space), fill=True))[:, level:level + 2, :]
        while True:
            grow = lying & _beside(decals) & ~decals
            if not grow.any():
                break
            decals |= grow
        thin = a["see_through"][self.gid]
        facing = np.where(self.struct, _upright()[thin, self.rot], 0)     # screens standing upright as placed
        # screens standing against something (bars round a cage are its walls), open to the sky or next to open
        # air (past the edge too); one step, so a run of bars into a building doesn't carry the outdoors in with it
        block = self.struct & (facing == 0) & ~decals
        against = ((((facing & 1) > 0) & (_shift(block, dx=1) | _shift(block, dx=-1)))   # a block behind it, not beside
                   | (((facing & 2) > 0) & (_shift(block, dz=1) | _shift(block, dz=-1))))
        # a screen one cell in front of a block with open air beyond it: the cell between is a walkway when the
        # screen is not in a wall's own line (a railing between posts, not a barred window in a wall with a corridor
        # behind): screens outnumber blocks within four cells along its line or open air is over it, and no wall
        # closes the screen above or below where the air behind it goes on (a window's lintel or sill), unless open
        # air is over it (a railing on a curb)
        walk = np.zeros_like(space)
        for bit, (az, ax) in ((1, (0, 1)), (2, (1, 0))):       # seen through along x: the line runs along z; and so on
            seen = (facing & bit) > 0
            line = sum(_shift(seen.astype(np.int8), dz=k * ax, dx=k * az) - _shift(block.astype(np.int8), dz=k * ax, dx=k * az)
                       for k in range(-4, 5))
            front = seen & ((line > 0) | _shift(open_air, dy=1))    # open air over it: a railing, not a window
            for d in (1, -1):
                look = front & _shift(open_air | decals, dz=d * az, dx=d * ax, fill=True)   # open air past the screen
                behind = (space & ~open_air & _shift(seen, dz=d * az, dx=d * ax)              # a screen, then a block
                          & _shift(block, dz=-d * az, dx=-d * ax))
                wall = _shift(block, dz=d * az, dx=d * ax)          # the screen's own line, seen from behind it
                window = (behind & ~_shift(open_air, dz=d * az, dy=1, dx=d * ax)
                          & ((_shift(wall, dy=1) & _shift(space, dy=1)) | (_shift(wall, dy=-1) & _shift(space, dy=-1))))
                while True:                                         # the whole height of that window
                    grow = behind & (_shift(window, dy=1) | _shift(window, dy=-1)) & ~window
                    if not grow.any():
                        break
                    window |= grow
                hit = behind & _shift(look, dz=d * az, dx=d * ax) & ~window
                walk |= hit
                against |= look & _shift(hit, dz=-d * az, dx=-d * ax)
        screens = against & (~covered | _beside(open_air | decals, fill=True) | _shift(open_air, dy=1) | _shift(open_air, dy=-1))
        out_air = open_air | screens | decals | walk
        self._zones = dict(space=space, in_air=space & ~out_air, out_air=out_air, open_air=open_air,
                           solid=self.struct & ~out_air, covered=covered, roofed=roofed, terrain=terrain, decals=decals)
        return self._zones

    def _ground_level(self) -> int | None:
        """The first layer above the world's ground round the prefab: minus YOffset (vanilla sets it to minus the
        number of ground layers at the border). None when that is not a layer of the prefab (a positive YOffset
        puts the ground below it)."""
        try:
            y = float(xml_props(self.base).get("YOffset", "0"))
        except ValueError:
            return None
        level = -int(y) if y.is_integer() else None       # a fraction or inf names no layer
        return level if level is not None and 0 <= level < self.sy else None

    def _standing(self, s, foot, under, sky, rooms=False):
        """Structure standing on a roof (a parapet, a wall, a sign, a rooftop unit, and a coping on any of them):
        a band of a layer's solid cells between open air that drops onto the roof (the deck) and, on the far side,
        air that drops past it (two cells or more below the layer). The band is one cell across, or two or three on
        a deck at least six across (a stepped roof's top course is about as wide as the step below it). With the
        deck on both sides it is up to three across, one of them level for three cells, so the slopes either side of
        a pitched roof's ridge are no deck to it. The roof is a slab with `under` air somewhere below it (or beside that, over
        a pillar), and it is the slab the band stands on: the deck air lands at or above the band's `foot` (the
        bottom of each solid run), so a fascia under the band doesn't matter and a lower canopy beside it is another
        roof. A cap over a canopy has air dropping past the slab on both sides, and a course of a pitched roof or a
        ramp runs on into the next one up, so both stay roof. A cell between a wall going on up and such a drop, or
        a step down when the wall rises two cells or more, is a ledge on the wall and stands too. A second look
        counts six cells of level deck on through what the first found standing on it, so a rooftop unit near a
        parapet doesn't cut the deck short (#109), while a roof sloping down past it is still no deck.

        With `rooms`, for a slab over indoor air, only a plain parapet stands: a band on a level deck six across whose
        far side drops into outdoor air past that deck, its top running on three cells or more, open to the sky or
        under a coping one cell high. Two sloping rows from the drop are a roof, and so is one with a course above it.
        The drop is past the deck or the bottom of the wall, so ground coming up the wall outside doesn't matter. The
        courses of a pitched or mansard roof over rooms match each of the other tests, stepping down onto the next
        course or into the attic (#108).

        Returns the top cells that stand: the sky above them and not right over air."""
        np = self.np
        ys = np.arange(self.sy)[None, :, None]
        ground = s | (self.kind == TERRAIN)
        last = np.maximum.accumulate(np.where(ground, ys, -1), axis=1)       # what air drops onto
        cover = ground & _shift(np.logical_or.accumulate(under, axis=1), dy=-1)
        cover |= s & _beside(cover)                                         # soil on a slab too
        deck = np.where(sky & np.take_along_axis(cover, np.maximum(last, 0), axis=1) & (last >= 0), last, -1)
        far = deck                                    # the deck the tests count past its first cell

        def onto(dz, dx, n, level=False, past=None):
            """Solid cells with n cells of deck air on that side landing at or above their foot (all at one height).
            past: the deck to count on instead (past_units)."""
            first = _shift(deck if past is None else past, dz=dz, dx=dx, fill=-1)
            out = s & (first >= foot)
            for k in range(2, n + 1):
                then = _shift(far if past is None else past, dz=k * dz, dx=k * dx, fill=-1)
                out &= (then == first) if level else (then >= foot)
            return out

        def band(a, b, dz, dx):
            """Cells of the layer with a on this side and b on the far side, the two no more than three across."""
            a, b = [a], [b]                               # [n]: within n cells of that side, through the layer
            for _ in range(2):
                a.append(a[-1] | (s & _shift(a[-1], dz=dz, dx=dx)))
                b.append(b[-1] | (s & _shift(b[-1], dz=-dz, dx=-dx)))
            return (a[0] & b[2]) | (a[1] & b[1]) | (a[2] & b[0])

        y16 = ys.astype(np.int16)
        gap = np.maximum.accumulate(np.where(s, -1, y16), axis=1)         # the last cell of no structure below

        def up(out):
            """out and what stands on it, up to the top: the solid run above each of its cells."""
            return out | (s & (np.maximum.accumulate(np.where(out, y16, -1), axis=1) > gap))
        open_up = _shift(sky, dy=1, fill=True)
        # a sloping piece is no parapet's top: a pitched roof's courses step up like a coping on a band
        pitched = self.names.arrays()["pitched"][self.gid, _up_axis()[self.rot]]
        level_top = s & open_up & ~pitched
        capped = s & _shift(level_top, dy=1)                              # under a coping one cell high
        ends = np.minimum.accumulate(np.where(s, self.sy, ys)[:, ::-1], axis=1)[:, ::-1]        # where the run above ends
        unit = s & ~open_up & ((ends == self.sy) | np.take_along_axis(sky, np.minimum(ends, self.sy - 1), axis=1))
        small = unit                                          # those no more than six cells long either way
        for dz, dx in ((1, 0), (0, 1)):
            start = long = np.logical_and.reduce([_shift(unit, dz=k * dz, dx=k * dx) for k in range(7)])
            for k in range(1, 7):
                long = long | _shift(start, dz=-k * dz, dx=-k * dx)
            small = small & ~long

        def past_units(dz, dx):
            """The deck, running on from that side under what stands on it higher than this layer, up to six cells
            long either way: a rooftop unit between a parapet and the rest of the deck (#130). A unit is solid up to
            the sky, where an upper storey has a room in it, and a wall across the roof is longer. A canopy or an
            upper roof in line with the parapet has nothing standing behind it, so no deck runs on to it."""
            out = deck
            for _ in range(6):
                out = np.where((out < 0) & small, _shift(out, dz=dz, dx=dx, fill=-1), out)
            return out

        def run3(a, dz, dx):
            """Cells of a with three or more in a row along the band."""
            along = [_shift(a, dz=k * dx, dx=k * dz) for k in (-2, -1, 1, 2)]
            return a & ((along[1] & along[2]) | (along[0] & along[1]) | (along[2] & along[3]))

        def settle(out):
            """out with its corners filled and what stands on it. A corner, where no deck air or drop lines up across
            it, is a cell with the band on two sides of it, not one (a roof's edge), open to the sky, under a coping
            one cell high that runs on beside it or out to the drop (over rooms, so not a rooftop unit in the corner),
            or under a cell of the band found on the layer above (a coping on its inner ring, #109)."""
            for _ in range(5):
                n = sum(_shift(out, dz=dz, dx=dx).astype(np.int8) for dz, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                coped = capped & rooms & (outer | _beside(capped & (out | outer)))
                out |= rim & (n >= 2) & (open_up | coped | _shift(out, dy=1))
            return up(out)
        out, rim, outer, edges = np.zeros_like(s), np.zeros_like(s), np.zeros_like(s), {}
        for dz, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):                      # the deck air on this side
            drop = s & _shift(~s, dz=-dz, dx=-dx, fill=True)
            below = _shift(last, dz=-dz, dx=-dx, fill=-1)
            corner = edge = drop & (below < ys - 1)
            if rooms:
                near, past = onto(dz, dx, 6, True), past_units(dz, dx)
                hidden = onto(dz, dx, 6, True, past) & level_top                       # with a unit in the way
                level = np.where(near | hidden, _shift(past, dz=dz, dx=dx, fill=-1), -1)    # the deck it stands on
                for _ in range(2):                                                     # carried across the band
                    level = np.maximum(level, np.where(s, _shift(level, dz=dz, dx=dx, fill=-1), -1))
                edge &= _shift(self.zones()["out_air"], dz=-dz, dx=-dx, fill=True)
                corner, edge = edge, edge & ((below < level) | (below < foot))     # any drop will do for a corner
                # its top runs on three cells or more along the band, where a pitched roof's course seen along
                # the ridge is one or two across (a short gable or a dormer beside a flat roof)
                slope = pitched & _shift(pitched, dz=dz, dx=dx)                # two sloping rows from the drop: a roof
                for run in ((band(near, edge & ~slope, dz, dx) & open_up)
                            | (band(hidden, edge & ~pitched, dz, dx) & level_top),
                            band(near, edge & ~pitched, dz, dx) & capped):
                    out |= run3(run, dz, dx)
            else:
                # a ledge open to the sky with a wall going on up beside it: by the drop, or by a step down (a curb
                # by a ramp) when the wall rises two cells or more (the next course of a pitched roof rises one)
                wall = s & _shift(s, dy=1)
                rise = _shift(sky, dy=1, fill=True) & _shift(wall, dz=dz, dx=dx)
                ledge = rise & (edge | (drop & (below < ys) & _shift(wall & _shift(s, dy=2), dz=dz, dx=dx)))
                out |= (onto(dz, dx, 1) & edge) | ledge | band(onto(dz, dx, 6), edge, dz, dx)
                out |= band(onto(dz, dx, 3, True), onto(-dz, -dx, 1), dz, dx)
            rim |= band(s, corner, dz, dx) | onto(dz, dx, 1)
            outer |= corner & (_shift(deck, dz=-dz, dx=-dx, fill=-1) < 0)       # off the deck, not down onto it
            edges[dz, dx] = edge
        stood = settle(out)
        if not rooms:                         # a second look, with the deck running on under what stands on it
            bare = np.maximum.accumulate(np.where(ground & ~stood, ys, -1), axis=1)     # where it lands without that
            on_deck = stood & np.take_along_axis(cover, np.maximum(bare, 0), axis=1) & (bare >= 0)
            far = np.maximum(deck, np.where(on_deck, bare, -1))
            for (dz, dx), edge in edges.items():
                out |= band(onto(dz, dx, 6, True), edge, dz, dx)
                hidden = band(onto(dz, dx, 6, True, past_units(dz, dx)) & level_top, edge & ~pitched, dz, dx) & level_top
                out |= hidden & run3(out | hidden, dz, dx)
            stood = settle(out)
        return stood & open_up & _shift(s, dy=-1)

    def roles(self) -> dict:
        """Role name -> mask of the structural cells in that part of the building. Outdoor screens and decals (zones
        solid) are no part of the walls, roof or slabs, but a fence on the lot stays lot, and so do decals."""
        np = self.np
        z = self.zones()
        s, in_air, out_air = z["solid"], z["in_air"], z["out_air"]
        ground = s | z["terrain"]
        in_floor = in_air & _shift(ground, dy=-1)          # indoor air standing on something
        in_ceil = in_air & _shift(s, dy=1)                 # indoor air with something overhead
        out_ground = out_air & _shift(ground, dy=-1)
        # anything beside indoor air is wall (walls, baseboards, crown, counters); slabs are what is left
        wall_in = s & _beside(in_air)
        floor = s & _shift(in_air, dy=1) & ~wall_in
        ceiling = s & _shift(in_air, dy=-1) & ~wall_in
        # a slab with the sky above and indoor air somewhere under it is a roof, unless it is a parapet on one (below)
        roof = s & _shift(out_air, dy=1, fill=True) & _shift(np.logical_or.accumulate(in_air, axis=1), dy=-1)

        def round_it(cols, n):
            """[z, x] columns and n cells round them."""
            for _ in range(n):
                cols = cols | _shift2(cols, 1, 0) | _shift2(cols, -1, 0) | _shift2(cols, 0, 1) | _shift2(cols, 0, -1)
            return np.broadcast_to(cols[:, None, :], s.shape)
        # the building: columns with a room in them and two cells round that for wall thickness and trim, or with
        # a roof over open air (an open shed, a carport, a canopy) and the cell round that its posts and walls
        # stand in, and the structure that joins the roof over the sheltered air (a wall two thick under the
        # shed's roof, not a wall out on the lot)
        rooms = round_it(in_air.any(axis=1), 2)
        sheltered = out_air & z["roofed"]
        over = _shift(np.logical_or.accumulate(sheltered, axis=1), dy=-1)      # sheltered air somewhere under it
        # structure over the sheltered air joins what touches it face to face four cells on (a two-thick wall's
        # corner, an eave stepping down, a facade rising past the roof), never across a gap. Past that, solid
        # structure in the joined columns joins when solid structure in those columns ties it to them, however far
        # (that wall down to its foot, cladding on it, the wall under a window). Something in those columns with
        # only air or paving plates (decals) between it and them stays out (a wall on the lot under rafters,
        # #101). So does a wall that only paving of full blocks ties to them: a course one high on the ground joins,
        # and so does more of it, but not a wall it runs up to, nor the top of one holding the ground up (#125). A knee
        # wall against the shed's posts touches them above the ground row too. Screens and decals in those columns are
        # in the building as before.
        near = s & over
        for _ in range(4):
            near |= s & (_beside(near) | _shift(near, dy=1) | _shift(near, dy=-1))
        cols = round_it(near.any(axis=1), 0)
        # with nothing standing on it (a railing), though paint may lie on it
        paving = ((self.kind == FULL) & s & ~_shift(self.struct & ~z["decals"], dy=1)
                  & _shift(z["terrain"], dy=-1, fill=self._ground_level() == 0))
        joined = s & over
        while True:
            grow = (_beside(joined & ~paving) | (_beside(joined & paving) & paving)
                    | _shift(joined, dy=1) | _shift(joined, dy=-1)) & cols & s & ~joined
            if not grow.any():
                break
            joined |= grow
        footprint = rooms | round_it(sheltered.any(axis=1), 1) | joined | (cols & self.struct & ~s)
        # a slab with the sky above and sheltered air right under its solid run (soil on it included) is a roof too
        # when it covers any of the view up (not a sign) and doesn't stand on a roof (a parapet). Near the
        # rooms only air two deep counts (a porch): under a one-cell eave it has the open sky beside it, or air under
        # a roof at another height (a canopy past it), and that eave is the top course.
        sky = out_air & ~z["covered"]
        ys = np.arange(self.sy)[None, :, None]
        foot = np.maximum.accumulate(np.where(s, -1, ys), axis=1) + 1                        # bottom of each solid run
        stands = self._standing(s, foot, sheltered | in_air, sky)
        parapet = self._standing(s, foot, sheltered | in_air, sky, rooms=True)      # a parapet over rooms is no roof
        roof &= ~parapet
        a, up = self.names.arrays(), _up_axis()[self.rot]
        roofing = a["roofing"][self.gid, up] & self.struct
        lid = np.minimum.accumulate(np.where(roofing, ys, self.sy)[:, ::-1], axis=1)[:, ::-1]
        lid = _shift(lid, dy=1, fill=self.sy)                  # the height of the first roofing above each cell
        opening = np.zeros_like(s)
        for dz, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            other = _shift(out_air, dz=dz, dx=dx) & (_shift(lid, dz=dz, dx=dx) != lid)
            opening |= _shift(sky, dz=dz, dx=dx, fill=True) | other
        deep = sheltered & (~rooms | ~opening)
        bed = np.maximum.accumulate(np.where(s | z["terrain"], -1, ys), axis=1) + 1
        under = np.take_along_axis(deep, np.maximum(bed - 1, 0), axis=1) & (bed > 0)
        roof |= s & a["covers"][self.gid, up] & _shift(sky, dy=1, fill=True) & under & ~stands
        # past the prefab's edge is outdoors; what stands on a roof is a wall (a parapet's top course)
        wall_out = s & (_beside(out_air, fill=True) | stands | parapet) & ~roof & footprint
        # past the edge is outdoor ground at the world's ground level, so a wall built on the edge has a bottom course
        edge = _beside(np.zeros_like(s), fill=True)
        edge[:, np.arange(self.sy) != self._ground_level(), :] = False      # all False when there is no such layer
        r = {"floor": floor, "ceiling": ceiling, "roof": roof}
        r["wall_in_base"] = wall_in & _beside(in_floor)
        r["wall_in_top"] = wall_in & _beside(in_ceil) & ~r["wall_in_base"]
        r["wall_in"] = wall_in & ~r["wall_in_base"] & ~r["wall_in_top"]
        up = _shift(self.struct, dy=1)                               # a screen standing on a wall is above it
        r["wall_out_top"] = wall_out & ~up & ~_beside(up)           # nothing above it or above what it hangs on
        r["wall_out_base"] = wall_out & (_beside(out_ground) | edge) & ~r["wall_out_top"]
        r["wall_out"] = wall_out & ~r["wall_out_top"] & ~r["wall_out_base"]
        r["lot"] = self.struct & ((~footprint & ~z["covered"]) | z["decals"])
        return r

    def faces(self, cells, side: str) -> Counter:
        """(gid, paint slot, paint id) -> how many of these cells' faces on a world side show it. A face drawn from
        several slots (a trim line, a window's frame and glass, a corner roof's two slopes: shapes.json slots) counts
        each by its share, so the counts add up to the number of faces. A slot the game drops next to the neighbour
        on its side (shapes.json hide: the edges between panels in a run) gives its share to the others. Slots
        belong to the block's own faces, so which ones these are depends on its rotation (45-degree turns are left
        out). The middle slot takes no paint (paint id 0)."""
        np = self.np
        found = Counter()
        rows = self.names.rows
        for r in np.unique(self.rot[cells]):
            if r >= 24:
                continue
            sel = cells & (self.rot == r)
            own = _face_slots()[int(r)]
            face = own[side]                                    # the block's own face that looks that way
            toward = {slot: world for world, slot in own.items()}    # where each of its slots looks
            at, words, gids = np.nonzero(sel), self.textures[sel], self.gid[sel]
            for g in np.unique(gids):
                one = gids == g
                row, w = rows[int(g)], words[one]
                parts = row["slots"][face]
                weight = np.array([[share] * len(w) for _slot, share in parts])
                hide = [i for i, (slot, _s) in enumerate(parts) if slot != face and slot in row["hide"]]
                if hide and len(parts) > 1:
                    cell = tuple(c[one] for c in at)
                    for i in hide:
                        slot = parts[i][0]
                        weight[i] *= ~self._hidden(row["hide"][slot], int(g), int(r), cell, toward[slot])
                    total = weight.sum(0)
                    base = np.array([[share] for _slot, share in parts])
                    weight = np.where(total > 0, weight / np.where(total > 0, total, 1), base)   # all hidden: as drawn
                for (slot, _share), wt in zip(parts, weight):
                    paint = (w >> (8 * slot)) & 0xFF if slot < 6 else np.zeros(len(w), np.int64)
                    v, inv = np.unique(paint, return_inverse=True)
                    for p, k in zip(v, np.bincount(inv.ravel(), weights=wt)):
                        if k:
                            found[(int(g), slot, int(p))] += float(k)
        return found

    def _hidden(self, letter: str, g: int, r: int, cell: tuple, side: str):
        """Per cell (z, y, x arrays) of block g at turn r: whether the game drops its slot mesh with this occlusion
        letter next to the neighbour on a world side, as build_scene.hidden does. Rules that match the neighbour's own
        letter are read from the block alone: A (two faces that both carry it, a field of farm plots) as the same
        block, P and C as a full block or terrain. Past the prefab's edge and the other cells of a multi-block hide nothing."""
        np = self.np
        dx, dy, dz = VEC[side]
        z, y, x = cell[0] + dz, cell[1] + dy, cell[2] + dx
        inside = (z >= 0) & (z < self.sz) & (y >= 0) & (y < self.sy) & (x >= 0) & (x < self.sx)
        ng, nr = np.zeros(len(z), np.int64), np.zeros(len(z), np.int64)
        ng[inside], nr[inside] = self.gid[z[inside], y[inside], x[inside]], self.rot[z[inside], y[inside], x[inside]]
        kind = self.names.arrays()["kind"][ng]
        full = (kind == FULL) | (kind == TERRAIN)                  # build_scene's is_solid: terrain closes a face too
        same = (ng == g) & (nr == r)
        return {"Y": ng != 0, "O": ng == g, "A": ng == g, "H": same, "F": full, "C": full, "P": full | same}.get(letter, np.zeros(len(z), bool))

    def finishes(self, parts=WALLS, roles: dict | None = None) -> Counter:
        """(material, paint id, texture shown) -> how many faces of these parts of the building show it to the
        outdoors: the faces of the walls that look at outdoor air (past the prefab's edge counts), or the top faces
        of the roof. Paint 0 is the block's own texture. A face drawn from several paint slots counts each by its
        share (faces()), so counts are fractional and still add up to the faces. This is what a player walking round
        the building sees."""
        roles = roles or self.roles()
        out_air = self.zones()["out_air"]
        rows = self.names.rows
        painted = paint_textures()
        found = Counter()

        def add(cells, side):
            for (g, slot, p), n in self.faces(cells, side).items():
                row = rows[g]
                p = p if row.get("paintable", True) else 0
                # a paint id painting.xml doesn't have draws the block's own texture, as in game
                found[(row["base"], p, painted.get(p) or row["tex"][slot])] += n
        for part in ((parts,) if isinstance(parts, str) else parts):
            mask = roles[part]
            if part == "roof":
                add(mask, "top")
                continue
            for side, (dz, dx) in (("south", (-1, 0)), ("west", (0, -1)), ("north", (1, 0)), ("east", (0, 1))):
                add(mask & _shift(out_air, dz=dz, dx=dx, fill=True), side)
        return found

    def detail(self) -> dict:
        """The figures `poi design` grades: how much of the structure is plain cubes, overall and per part of the
        building, how many shapes are in use, whether windows are framed (doors are not graded: vanilla puts
        trim next to only 5% of them) and what the outside walls are finished in."""
        np = self.np
        a = self.names.arrays()
        n = int(self.struct.sum())
        gids = np.unique(self.gid[self.struct])
        shapes = {self.names.rows[int(g)]["key"] for g in gids}
        out = dict(structure_cells=n, plain_cube_pct=round(100 * float(self.plain.sum()) / max(1, n), 1),
                   distinct_shapes=len(shapes))
        roles = self.roles()
        found = self.finishes(WALLS, roles)
        fin = by_paint(found)
        faces = round(sum(fin.values()), 6)                # shares add up to whole faces, less float error
        if faces >= MIN_WALL_FACES:
            out["outside_bare_concrete_pct"] = bare_share(found)
            out["outside_finish"] = [[m, p, round(100 * v / faces, 1)] for (m, p), v in fin.most_common(4)]
        for role, mask in roles.items():
            cells = int(mask.sum())
            out[f"{role}_cells"] = cells
            if cells >= 20:
                out[f"{role}_shaped_pct"] = round(100 * float((mask & ~self.plain).sum()) / cells, 1)
        trim = a["trim"][self.gid] & self.struct
        near_trim = trim.copy()
        for dz in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dz or dy or dx:
                        near_trim |= _shift(trim, dz=dz, dy=dy, dx=dx)
        outdoors = _beside(self.zones()["open_air"], fill=True)          # screens don't bring windows nearer
        window = a["window"][self.gid] & (outdoors | _beside(outdoors))
        out["windows"] = int(window.sum())
        if out["windows"] >= 4:
            out["windows_framed_pct"] = round(100 * float((window & near_trim).sum()) / out["windows"], 1)
        out["_bare"] = {"windows": [(int(x), int(y), int(z)) for z, y, x in np.argwhere(window & ~near_trim)[:12]]}
        if not is_building(self.base.name):               # a road structure: nothing to grade as a building's
            for k in [k for k in out if k.startswith("outside_") or k.endswith("_shaped_pct") or k == "windows_framed_pct"]:
                del out[k]
            out["not_graded"] = "A bridge, tunnel or culvert by its name: its parts and outside finish are not graded."
        return out


def detail(cfg: Config, base: Path) -> dict:
    return Scan(base, Names(_gamedata(cfg), load_shapes())).detail()


# --- measuring vanilla ------------------------------------------------------------------------------

def _vanilla(cfg: Config) -> list[Path]:
    poi_dir = _game(cfg) / "Data/Prefabs/POIs"
    return [f.with_suffix("") for f in sorted(poi_dir.glob("*.tts")) if f.with_suffix(".blocks.nim").is_file()]


def _shape_geometry(cfg: Config, args: list[str], out: Path):
    """Run render/shape_geometry.py (UnityPy through uv) and read the JSON it writes to `out` (None for its other files)."""
    from . import _env
    uv = cfg.tool("uv") or shutil.which("uv")
    if not uv:
        raise PrefabError("Measuring shape geometry needs uv on PATH (or in the kit config tools section).")
    p = subprocess.run([uv, "run", "-q", "--no-project", "--python", "3.12", "--with", "UnityPy", "--with", "numpy", "--with", "pillow",
                        "--with", "lz4", "--with", "texture2ddecoder", "python", "-I",
                        str(SCRIPTS / "render" / "shape_geometry.py"), *args],
                       capture_output=True, encoding="utf-8", errors="replace", env=_env(cfg))
    if p.returncode != 0 or not out.is_file():
        raise PrefabError("Shape geometry failed: " + (p.stdout + p.stderr).strip()[-600:])
    return json.loads(out.read_text()) if out.suffix == ".json" else None


def _geometry(cfg: Config, legacy: list[str]) -> dict:
    """Every shape's geometry at rotation 0, read from the game's meshes (UnityPy through uv)."""
    with tempfile.TemporaryDirectory(prefix="shape-geo-") as d:
        out, extra = Path(d) / "geo.json", Path(d) / "names.txt"
        extra.write_text("\n".join(legacy), encoding="utf-8")
        return _shape_geometry(cfg, [str(out), str(extra)], out)


def build_surfaces(cfg: Config, names: list[str], out: Path = SURFACES) -> None:
    """Write surfaces.npz: every shape as a solid grid and every prop's size (scripts/surfaces.py reads it). Copied beside
    the old one and swapped in, so a script reading it meanwhile sees one or the other whole."""
    with tempfile.TemporaryDirectory(prefix="shape-geo-") as d:
        new, extra = Path(d) / "surfaces.npz", Path(d) / "names.txt"
        extra.write_text("\n".join(names), encoding="utf-8")
        _shape_geometry(cfg, ["--surfaces", str(new), str(extra)], new)
        beside = out.with_name(f"{out.name}.{os.getpid()}.tmp")
        try:
            shutil.copyfile(new, beside)
            os.replace(beside, out)
        finally:
            beside.unlink(missing_ok=True)


def mod_geometry(models: list[tuple]) -> dict:
    """model -> its geometry at rotation 0 (shape_geometry.measure; None when it has no mesh to read), for models
    (_drawn: Model, ModelOffset, (bundle, prefab) or None) the vanilla table has no entry for. Each is cached on disk with
    the size and mtime of the file it comes from (a mod's bundle, or the game's shapes bundle) and of the measuring
    code, so a rebuilt bundle is measured again; entries whose file is gone (a throwaway mod) are dropped."""
    import hashlib
    from ..config import load
    cfg = load()
    code = hashlib.sha1(b"".join((SCRIPTS / "render" / f).read_bytes()
                                 for f in ("shape_geometry.py", "build_scene.py"))).hexdigest()[:12]
    shapes = _game(cfg) / "Data/Addressables/Standalone/shapes_assets_all.bundle"

    def entry(m):
        """(cache key: the model and the file it comes from, that file's stamp or None when it is missing)"""
        f = Path(m[2][0]) if m[2] else shapes
        try:
            st = f.stat()
        except OSError:
            st = None
        return json.dumps([m[0], m[1], m[2] and m[2][1], str(f)]), st and [st.st_size, st.st_mtime_ns, code]
    path = cfg.cache_dir / "poi" / "mod-shapes.json"
    try:
        cache = json.loads(path.read_text())
    except (OSError, ValueError):
        cache = {}
    out, todo = {}, {}
    for m in models:
        key, st = entry(m)
        hit = cache.get(key)
        if st is not None and hit is not None and hit["stamp"] == st:
            out[m] = hit["geo"]
        else:
            todo[m] = (key, st)
    if todo:
        with tempfile.TemporaryDirectory(prefix="shape-geo-") as d:
            jobs, res = Path(d) / "models.json", Path(d) / "geo.json"
            jobs.write_text(json.dumps([[m[0], list(m[1]), m[2] and list(m[2])] for m in todo]), encoding="utf-8")
            measured = _shape_geometry(cfg, ["--models", str(jobs), str(res)], res)
        cache = {k: v for k, v in cache.items() if os.path.exists(json.loads(k)[3])}
        for (m, (key, st)), g in zip(todo.items(), measured):
            cache[key] = {"stamp": st, "geo": g}
            out[m] = g
        _write_whole(path, json.dumps(cache, separators=(",", ":")))
    return out


def _legacy_names(cfg: Config, bases: list[Path]) -> list[str]:
    """Blocks vanilla places that carry their own shape model instead of taking one from shapes.xml."""
    _scripts_on_path()
    from tts import read_nim
    gd = _gamedata(cfg)
    seen = set()
    for base in bases:
        try:
            seen.update(read_nim(str(base.with_name(base.name + ".blocks.nim")))[1].values())
        except Exception:
            continue
    return sorted(n for n in seen if ":" not in n and n not in gd.shapes and gd.props(n).get("Shape") == "New"
                  and gd.props(n).get("Model"))


def _front(geo: dict, sides: dict) -> str | None:
    """The side a shape faces at rotation 0: away from the wall it hugs; for a full cube, the face that carries
    its trim; failing both, the side vanilla leaves open while the opposite one is backed."""
    cen = geo["cen"]
    dx, dz = cen[0] - 0.5, cen[2] - 0.5
    if max(abs(dx), abs(dz)) >= 0.05 and abs(abs(dx) - abs(dz)) >= 0.02:
        if abs(dz) > abs(dx):
            return "north" if dz < 0 else "south"
        return "east" if dx < 0 else "west"
    if max(abs(dx), abs(dz)) >= 0.05:
        return None                                        # sits in a corner: two backs
    split = [s for s in ("north", "west", "south", "east") if "TBNWSE"[SIX.index(s)] in geo.get("split", "")]
    if len(split) == 1:
        return split[0]
    best = None
    for a, b in (("north", "south"), ("south", "north"), ("east", "west"), ("west", "east")):
        if a in sides and b in sides and sides[a]["air"] - sides[b]["air"] >= 30 and sides[b]["full"] >= 50:
            if best is None or sides[a]["air"] > sides[best]["air"]:
                best = a
    return best


@vanilla_only()
def survey(cfg: Config, geo: dict, progress=None) -> dict:
    """One pass over every vanilla POI: per-shape usage and the per-theme palette."""
    import numpy as np
    _scripts_on_path()
    import shapes as shapes_mod
    gd = _gamedata(cfg)
    names = Names(gd, geo)
    paints = {pid: (p.get("name") or "").replace("txName_", "") for pid, p in gd.paints.items()}
    use = defaultdict(lambda: dict(n=0, pois=0, rot=Counter(), mats=Counter(), where=Counter(), eg=[],
                                   side=defaultdict(Counter), near=defaultdict(Counter)))
    pal = defaultdict(lambda: defaultdict(lambda: dict(cells=0, plain=0, mat=Counter(), shape=Counter(), paint=Counter())))
    props = defaultdict(lambda: dict(inside=Counter(), outside=Counter()))
    themed = Counter()
    bases = _vanilla(cfg)
    offsets = {r: {s: tuple(int(c) for c in shapes_mod.ROT[r] @ np.array(VEC[s])) for s in SIX} for r in range(24)}
    schemes = defaultdict(list)
    for i, base in enumerate(bases):
        if progress and i % 100 == 0:
            progress(f"{i}/{len(bases)} prefabs")
        building = is_building(base.name)
        try:
            sc = Scan(base, names)
            roles = sc.roles() if building else {}
        except Exception:
            continue
        tags = {t.strip().lower() for t in xml_props(base).get("Tags", "").split(",")}
        themes = (["all"] + [t for t in THEMES if t in tags]) if building else []     # a bridge counts in shapes only
        for t in themes:
            themed[t] += 1
        scheme = _scheme(sc, roles, base.name) if building else None
        if scheme:
            for t in themes:
                schemes[t].append(scheme)
        rows = names.rows
        zones = sc.zones()
        # palette: what fills each part of the building
        for role, mask in roles.items():
            if not mask.any():
                continue
            g, c = np.unique(sc.gid[mask], return_counts=True)
            pc = Counter()

            def count(cells, side):
                """Paint on the face each of these cells turns to a world side, every slot it shows by its share."""
                for (_g, _slot, p), n in sc.faces(cells, side).items():
                    if p:
                        pc[p] += n
            if role in ("roof", "floor", "lot"):
                count(mask, "top")
            elif role == "ceiling":
                count(mask, "bottom")
            else:
                # a wall's paint: only the faces that look at this side's air, so a one-thick wall's inside paint
                # stays out of the outside palette and buried faces don't count. Past the prefab's edge is outdoors.
                out = role.startswith("wall_out")
                air = zones["out_air"] if out else zones["in_air"]
                for side, (dz, dx) in (("south", (-1, 0)), ("west", (0, -1)), ("north", (1, 0)), ("east", (0, 1))):
                    count(mask & _shift(air, dz=dz, dx=dx, fill=out), side)
            # A slab can be both a ceiling and a roof. Keep both uses for --where.
            for gi, n in zip(g, c):
                use[rows[int(gi)]["key"]]["where"][role] += int(n)
            for t in themes:
                d = pal[t][role]
                d["cells"] += int(mask.sum())
                d["paint"].update(pc)
                for gi, n in zip(g, c):
                    row = rows[int(gi)]
                    if row["plain"]:
                        d["plain"] += int(n)
                    if row["kind"] == FULL:
                        d["mat"][row["base"]] += int(n)
                    if not row["plain"]:
                        d["shape"][row["key"]] += int(n)
        model = sc.kind == MODEL
        for where, mask in (("inside", model & zones["in_air"]), ("outside", model & zones["out_air"])):
            g, c = np.unique(sc.gid[mask], return_counts=True)
            found = {rows[int(gi)]["name"]: int(n) for gi, n in zip(g, c) if not SLEEPER.search(rows[int(gi)]["name"])}
            for t in themes:
                props[t][where].update(found)
        # shapes: every structural cell
        target = sc.struct
        if not target.any():
            continue
        cells = np.argwhere(target)
        cz, cy, cx = cells[:, 0], cells[:, 1], cells[:, 2]
        cg, cr = sc.gid[target], sc.rot[target]
        klass = np.full(sc.gid.shape, 3, np.int8)          # neighbour class: 0 air, 1 full block, 2 other shape, 3 rest
        klass[zones["space"]] = 0
        klass[sc.kind == FULL] = 1
        klass[sc.kind == PART] = 2
        G = len(rows) + 1
        per = Counter()
        for gi, n in zip(*np.unique(cg, return_counts=True)):
            row = rows[int(gi)]
            u = use[row["key"]]
            u["n"] += int(n)
            u["mats"][row["base"]] += int(n)
            per[row["key"]] += int(n)
        for (gi, rr), n in zip(*_pairs(np, cg, np.where(cr < 4, 0, np.where(cr < 8, 1, np.where(cr < 24, 2, 3))), 4)):
            use[rows[gi]["key"]]["rot"][("upright", "upside-down", "on a side", "diagonal")[rr]] += n
        for key, n in per.items():
            u = use[key]
            u["pois"] += 1
            u["eg"].append((n, base.name))
            u["eg"] = sorted(u["eg"], reverse=True)[:3]
        for r in np.unique(cr):
            if r >= 24:
                continue
            sel = cr == r
            z0, y0, x0, g0 = cz[sel], cy[sel], cx[sel], cg[sel]
            for s in SIX:
                dx, dy, dz = offsets[int(r)][s]
                z1, y1, x1 = z0 + dz, y0 + dy, x0 + dx
                ok = (z1 >= 0) & (z1 < sc.sz) & (y1 >= 0) & (y1 < sc.sy) & (x1 >= 0) & (x1 < sc.sx)
                kl = np.full(len(z0), 3, np.int8)
                kl[ok] = klass[z1[ok], y1[ok], x1[ok]]
                for (gi, k), n in zip(*_pairs(np, g0, kl, 4)):
                    use[rows[gi]["key"]]["side"][s][("air", "full", "shape", "other")[k]] += n
                nb = np.zeros(len(z0), np.int64)
                nb[ok] = sc.gid[z1[ok], y1[ok], x1[ok]]
                nb[kl == 0] = 0
                for (gi, ni), n in zip(*_pairs(np, g0, nb, G)):
                    if ni and not rows[ni]["plain"]:
                        use[rows[gi]["key"]]["near"][s][rows[ni]["key"]] += n
    return dict(use=use, palette=pal, props=props, themed=themed, prefabs=len(bases), paints=paints, schemes=schemes)


def _scheme(sc: Scan, roles: dict, name: str, min_faces: int = MIN_WALL_FACES) -> dict | None:
    """What one POI's outside is finished in: the walls' finishes most used first (material, paint, share of the
    wall faces), the bottom course's and the roof's main finish, how much of the walls is bare concrete, and the
    walls' look: the share of their faces showing each texture, every texture counted."""
    found = sc.finishes(WALLS, roles)
    walls = by_paint(found)
    faces = round(sum(walls.values()), 6)                 # shares add up to whole faces, less float error
    if faces < min_faces:                                 # a tower, a ruin or a lot with no building to speak of
        return None
    shown, bare = Counter(), bare_textures()
    for (_m, _p, t), n in found.items():
        shown["bare concrete" if t in bare else str(t)] += n      # one grey or another reads as the same concrete

    def main(part):
        top = by_paint(sc.finishes(part, roles)).most_common(1)
        return list(top[0][0]) if top else None
    return {"poi": name, "walls": [[m, p, round(100 * n / faces)] for (m, p), n in walls.most_common(6) if n / faces >= 0.03],
            "base": main("wall_out_base"), "roof": main("roof"),
            "bare_concrete_pct": bare_share(found),
            "look": {t: round(n / faces, 4) for t, n in shown.most_common()}}


def look(scheme: dict) -> dict:
    """A scheme's walls as a player sees them: the share of the wall faces showing each texture. A painted face
    shows its paint's texture whatever the block is made of, an unpainted one its block's own (paint 2 Concrete and
    unpainted concreteShapes are the same texture)."""
    return scheme["look"]


def paint_names(gd) -> dict:
    """str(paint id) -> its painting.xml name less "txName_", from a GameData: with the call's mods' paints, for
    texture_label and finish_label."""
    return {str(pid): (p.get("name") or "").replace("txName_", "") for pid, p in gd.paints.items()}


def texture_label(texture, paints: dict) -> str:
    """A texture by the paint that shows it (the lowest paint id with that TextureId)."""
    if not str(texture).isdigit():
        return str(texture)
    ids = sorted(p for p, t in paint_textures().items() if t == int(texture) and p)
    return f"paint {ids[0]} {paints.get(str(ids[0]), '?')}" if ids else f"texture {texture}"


def overlap(a: dict, b: dict) -> float:
    """How alike two looks are: the share of wall faces they have in common, 0 (nothing) to 1 (the same)."""
    return round(sum(min(v, b.get(k, 0)) for k, v in a.items()), 3)


def _pairs(np, a, b, width):
    """Unique (a, b) pairs and their counts, as python ints."""
    v, n = np.unique(a.astype(np.int64) * width + b.astype(np.int64), return_counts=True)
    return [(int(x) // width, int(x) % width) for x in v], [int(c) for c in n]


def _top(counter: Counter, k: int, floor: float = 0.0) -> list:
    total = sum(counter.values()) or 1
    return [[name, round(100 * n / total, 1)] for name, n in counter.most_common(k) if n / total >= floor]


def _tables(s: dict, geo: dict) -> dict:
    """The survey boiled down: per-shape usage and the per-theme palette."""
    use = {}
    for name, u in s["use"].items():
        g = {"n": u["n"], "pois": u["pois"], "where_counts": dict(u["where"])}
        if u["n"] >= 20:
            g["rot"] = dict(_top(u["rot"], 4, 0.01))
            g["mats"] = _top(u["mats"], 3, 0.05)
            g["where"] = _top(u["where"], 3, 0.08)
            sides = {}
            for side in SIX:
                c = u["side"].get(side)
                if c:
                    tot = sum(c.values())
                    sides[side] = [round(100 * c[k] / tot) for k in ("full", "shape", "air")]
            g["sides"] = sides
            near = {}
            for side in SIX:
                c, tot = u["near"].get(side), sum((u["side"].get(side) or {}).values()) or 1
                top = [[k, round(100 * n / tot)] for k, n in (c.most_common(3) if c else []) if n / tot >= 0.08]
                if top:
                    near[side] = top
            if near:
                g["near"] = near
            g["eg"] = [poi for _n, poi in u["eg"]]
        use[name] = g
    themes = {}
    for theme, n in s["themed"].items():
        if n < 20:
            continue
        roles = {}
        for role in ROLES:
            d = s["palette"][theme].get(role)
            if not d or d["cells"] < 200:
                continue
            total = d["cells"]
            roles[role] = {
                "cells_per_poi": round(total / n),
                "plain_cube_pct": round(100 * d["plain"] / total, 1),
                "materials": _top(d["mat"], 8, 0.02),
                "shapes": [[k, round(100 * v / total, 1)] for k, v in d["shape"].most_common(14) if v / total >= 0.004],
                "paints": [[f"{pid} {s['paints'].get(pid, '?')}", pct] for pid, pct in _top(d["paint"], 8, 0.03)],
            }
        themes[theme] = {"pois": n, "parts": roles,
                         "props_inside": _top(s["props"][theme]["inside"], 40, 0.004),
                         "props_outside": _top(s["props"][theme]["outside"], 30, 0.004),
                         "schemes": sorted(s.get("schemes", {}).get(theme, []), key=lambda x: x["poi"])}
    return {"prefabs": s["prefabs"], "use": use, "themes": themes, "paints": {str(k): v for k, v in s["paints"].items()}}


def _cache(cfg: Config) -> Path:
    stamp = _vanilla_stamp(_game(cfg) / "Data/Prefabs/POIs")
    return cfg.cache_dir / "poi" / f"vanilla-build-{stamp}-{_code_key(SCAN_CODE)}.json"


def _write_whole(path: Path, text: str) -> None:
    """Write beside the file and swap it in, so another kit command never reads half a cache."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def vanilla(cfg: Config, refresh: bool = False) -> dict:
    """Where vanilla puts every shape and what it builds each part of a building from: measured from the
    installed game on first use (about 15 s), then cached per game build and SCAN_CODE."""
    cache = _cache(cfg)
    if cache.is_file() and not refresh:
        return json.loads(cache.read_text())
    geo = load_shapes()
    data = _tables(survey(cfg, geo), geo)
    _write_whole(cache, json.dumps(data, separators=(",", ":")))
    return data


@vanilla_only()
def build(cfg: Config, out: Path = SHAPES, progress=None) -> dict:
    """Measure every shape's geometry from the installed game's meshes and write shapes.json (needs uv), then
    re-measure vanilla's usage."""
    bases = _vanilla(cfg)
    legacy = _legacy_names(cfg, bases)
    geo = _geometry(cfg, legacy)
    if out == SHAPES:
        build_surfaces(cfg, legacy)
    s = survey(cfg, geo, progress)
    data = _tables(s, geo)
    shapes = {}
    for name in sorted(geo):
        g = dict(geo[name])
        u = data["use"].get(name, {})
        sides = {k: dict(zip(("full", "shape", "air"), v)) for k, v in u.get("sides", {}).items()}
        front = _front(g, sides)
        if front:
            g["front"] = front
        g.pop("split", None)                                # measure-time only: read by _front above
        for k in ("slots", "hide", "edges"):
            if not g.get(k):
                g.pop(k, None)
        if g["blocks"] == [1, 1, 1]:
            g.pop("blocks")                                 # hides everything behind it: implied when left out
        if g["ends"] == ([0xFFFF] * 6 if min(g["cover"]) == 1 else [0] * 6):
            g.pop("ends", None)                             # nothing on any face, or a full cube: both are implied
        for k in ("lo", "hi", "cen", "cover", "blocks"):
            if k in g:
                g[k] = [int(c) if float(c).is_integer() else c for c in g[k]]
        if u:
            g["n"], g["pois"] = u["n"], u["pois"]
        shapes[name] = g
    about = ("Every block shape at rotation 0, from the game's meshes: lo/hi bounding box in the unit cell (x east, y "
             "up, z north), vol share of the cell filled (null: open mesh), cen centre of mass, cover share of each cell "
             "face covered (top, bottom, north, west, south, east), slots per cell face the paint slots it is drawn from "
             "(T B N W S E, M the unpaintable middle one) with each one's percent of what shows looking straight at it "
             "(B50N50; one letter: that slot alone), for faces not drawn from their own slot alone (a trim line, a window's "
             "frame and glass, a roof slope), hide for those slots the game's rule for dropping one next to a neighbour "
             "(EO: slot E, rule O; Y next to anything, O and A the same block, H the same block and turn, F P C a full block or terrain), "
             "cat the game's shape categories, edges the sides (S W N E) where a thin "
             "shape stands upright (a catwalk's rails), front the side it faces, ends the sixteenths of each cell "
             "face it closes (16-bit masks in cover order; left out for full cubes and shapes that touch no face), "
             "blocks per axis (x, y, z) the share of the view through the cell its solid parts (an eighth of a cell "
             "across or more) block: 1 up for a sloped roof plate, 0 across for bars and railings (left out when 1 "
             "every way), n "
             "placements in vanilla POIs and pois using it. "
             "Measured by sdtdkit.poi.catalog; rebuild: 7dtd-kit poi shapes --rebuild")
    body = ",\n".join(f"{json.dumps(k)}:{json.dumps(v, separators=(',', ':'))}" for k, v in shapes.items())
    head = json.dumps({"about": about, "game": _game(cfg).name, "prefabs": s["prefabs"]}, separators=(",", ":"))[:-1]
    _write_whole(out, head + ',"shapes":{\n' + body + "\n}}\n")
    _write_whole(_cache(cfg), json.dumps(data, separators=(",", ":")))
    return {"ok": True, "written": str(out), "prefabs": s["prefabs"], "shapes": len(shapes),
            "shapes_vanilla_places": sum(1 for v in shapes.values() if "n" in v),
            "with_a_front": sum(1 for v in shapes.values() if "front" in v),
            "themes": {k: v["pois"] for k, v in data["themes"].items()}}


# --- lookups ----------------------------------------------------------------------------------------

def _rotations(name: str, g: dict) -> dict:
    """Ready-made rotations for the common ways a shape is put down."""
    _scripts_on_path()
    import shapes as sm
    out = {}
    if g.get("front"):
        out["front_to"] = {s: sm.rot_facing(name, s) for s in ("north", "east", "south", "west")}
    lean = [g["cen"][i] - 0.5 for i in range(3)]
    if max(abs(c) for c in lean) >= 0.02:
        asks = {"on the floor": ("bottom",), "under the ceiling": ("top",)}
        for s in ("north", "east", "south", "west"):
            asks[f"against the {s} wall"] = (s,)
            asks[f"against the {s} wall, at the ceiling"] = (s, "top")
            asks[f"against the {s} wall, at the floor"] = (s, "bottom")
        for label, sides in asks.items():
            try:
                out[label] = sm.rot_toward(name, *sides)
            except sm.UnknownShape:
                pass
    return out


def shape_report(cfg: Config, name: str, render_png: str | None = None) -> dict:
    """Everything the table knows about one shape, plus rotations for the usual placements."""
    table = load_shapes()
    key = name.split(":", 1)[1] if ":" in name else name
    g = table.get(key)
    if g is None:
        close = sorted(k for k in table if key.lower() in k.lower())[:25]
        raise PrefabError(f"No shape {key!r} in the table." + (f" Close: {', '.join(close)}" if close else
                          " List them with `7dtd-kit poi shapes --search <text>`."))
    g = {**g, **vanilla(cfg)["use"].get(key, {})}
    g.pop("where_counts", None)
    out = {"shape": key, **g}
    if "sides" in g:
        out["sides"] = {s: dict(zip(("full_block_pct", "other_shape_pct", "air_pct"), v)) for s, v in g["sides"].items()}
        out["rot"] = g["rot"]
    out["size"] = [round(h - l, 3) for l, h in zip(g["lo"], g["hi"])]
    if "sides" not in g:
        out["vanilla"] = (f"Vanilla POIs place it {g.get('n', 0)} times: too few to learn its usual place from. Render "
                          "it (--render) before relying on it.")
    out["rotations"] = _rotations(key, g)
    block = "woodShapes:" + key if key in _gamedata(cfg).shapes else key
    out["note"] = (f"Geometry is at rotation 0 (x east, y up, z north). Place as {block}. "
                   f"`poi examples {key} --render x.png` shows it in a vanilla POI.")
    if render_png:
        out["render"] = _render_shape(cfg, key, g, render_png)
    return out


def _render_shape(cfg: Config, key: str, g: dict, png: str) -> dict:
    """The shape at rotations 0-3 in front of a wall, seen from the south-east."""
    from . import render
    gd = _gamedata(cfg)                                    # sets SEVEN_DAYS_TO_DIE, which the scripts read on import
    _scripts_on_path()
    from prefab_builder import Builder, paint
    name = ("woodShapes:" + key) if key in gd.shapes else key
    dim = gd.multidim(name) or (1, 1, 1)                   # a multi-block gets the room it takes at any turn
    m = max(dim[0], dim[2])
    b = Builder(4 * (m + 2) + 1, max(5, dim[1] + 2), m + 4)
    b.fill(0, 0, 0, b.sx - 1, 0, b.sz - 1, "concreteShapes:cube", 0, paint(2))
    b.fill(0, 1, b.sz - 1, b.sx - 1, max(3, dim[1]), b.sz - 1, "concreteShapes:cube", 0, paint(2))
    for r in range(4):
        b.put(1 + (m + 1) // 2 + (m + 2) * r, 1, b.sz - 2 - m // 2, name, r)
    with tempfile.TemporaryDirectory(prefix="shape-") as d:
        base = Path(d) / "shape"
        b.save(str(base))
        res = render(cfg, str(base), png, ["--from", "160", "--pitch", "25", "--size", "1600x600"])
    res["layout"] = "rotations 0, 1, 2, 3 from left to right, on a floor with a wall right behind it on the north"
    return res


def shape_list(cfg: Config, search: str | None = None, category: str | None = None, where: str | None = None,
               limit: int = 60) -> dict:
    """Shapes by vanilla use, filtered by text in the name, the game's category, or the part of a building."""
    use = vanilla(cfg)["use"]
    table = {k: {**g, **use.get(k, {})} for k, g in load_shapes().items()}
    rows = []
    for k, g in table.items():
        if search and search.lower() not in k.lower():
            continue
        if category and category.lower() not in g.get("cat", "").lower():
            continue
        placed = g.get("where_counts", {}).get(where, 0) if where else g.get("n", 0)
        if where and not placed:
            continue
        rows.append((placed, k, g))
    rows.sort(key=lambda r: (-r[0], r[1]))
    cats = Counter(c for g in table.values() for c in g.get("cat", "").split(",") if c)
    return {"matched": len(rows), "shapes": [
        {"shape": k, "placed": n, "pois": g.get("pois", 0), "cat": g.get("cat", ""),
         "size": [round(h - l, 2) for l, h in zip(g["lo"], g["hi"])], "vol": g.get("vol"),
         "where": " ".join(f"{w} {p}%" for w, p in g.get("where", [])[:2])} for n, k, g in rows[:limit]],
        "categories": dict(cats.most_common()), "parts_of_a_building": list(ROLES),
        "note": "placed: times vanilla POIs use it" + (f" in {where}" if where else "") +
                ". `poi shape <name>` for one shape's geometry, neighbours and rotations."}


def palette(cfg: Config, theme: str = "all", part: str | None = None) -> dict:
    """What vanilla builds each part of a building from, for one theme."""
    themes = vanilla(cfg)["themes"]
    data = {"roles": ROLES}
    if theme not in themes:
        raise PrefabError(f"No theme {theme!r}. Choose from: {', '.join(sorted(themes))}")
    t = themes[theme]
    if part:
        if part not in t["parts"]:
            raise PrefabError(f"No part {part!r}. Choose from: {', '.join(t['parts'])}")
        return {"theme": theme, "pois": t["pois"], "part": part, "what": data["roles"][part], **t["parts"][part]}
    return {"theme": theme, "pois": t["pois"], "parts": {k: {"what": data["roles"][k], **v} for k, v in t["parts"].items()},
            "props_inside": t["props_inside"], "props_outside": t["props_outside"],
            "themes": {k: v["pois"] for k, v in themes.items()},
            "note": "Percentages: materials of the part's full blocks, shapes of the part's cells (plain cubes left out), "
                    "paints of its painted faces. `poi shape <name>` says how a shape sits and which rotation to use; "
                    "details.py builds the common assemblies."}


def finish_label(f, paints: dict) -> str | None:
    """[material, paint] or [material, paint, share] as "woodShapes paint 21 Siding_white 40%"."""
    if not f:
        return None
    m, p = f[0], f[1]
    out = f"{m} paint {p} {paints.get(str(p), '?')}" if p else f"{m} unpainted"
    return out + (f" {f[2]}%" if len(f) > 2 else "")


def _band(values: list) -> dict:
    v = sorted(values)
    if not v:
        return {}
    q = lambda f: v[min(len(v) - 1, int(round(f * (len(v) - 1))))]
    return {"p25": q(0.25), "median": q(0.5), "p75": q(0.75), "p90": q(0.9)}


def bare_concrete_band(cfg: Config, theme: str) -> dict:
    """p25 / median / p75 / p90 of the share of outside wall faces in bare concrete, over vanilla POIs of a theme."""
    t = vanilla(cfg)["themes"].get(theme) or vanilla(cfg)["themes"].get("all") or {}
    return _band([x["bare_concrete_pct"] for x in t.get("schemes", [])])


def schemes(cfg: Config, theme: str = "all", material: str | None = None, limit: int = 40) -> dict:
    """How vanilla finishes the outside of a theme's buildings: the wall finishes it builds them in (how many POIs
    use each as their main one) and, per POI, the walls' finishes most used first with the bottom course and the
    roof. A finish is a material (woodShapes, brickShapes...) and a paint (0: the block's own texture)."""
    data = vanilla(cfg)
    themes = data["themes"]
    if theme not in themes:
        raise PrefabError(f"No theme {theme!r}. Choose from: {', '.join(sorted(themes))}")
    paints = data.get("paints", {})

    def label(f):
        return finish_label(f, paints)
    rows = themes[theme].get("schemes", [])
    if material:
        rows = [r for r in rows if any(material.lower() in w[0].lower() for w in r["walls"][:2])]
    mains = Counter(tuple(r["walls"][0][:2]) for r in rows if r["walls"])
    # one example per main finish first, so a short list still shows the range
    seen, first, rest = set(), [], []
    for r in rows:
        key = tuple(r["walls"][0][:2]) if r["walls"] else None
        (rest if key in seen else first).append(r)
        seen.add(key)
    first.sort(key=lambda r: -mains[tuple(r["walls"][0][:2])] if r["walls"] else 0)
    picked = (first + rest)[:limit]
    return {"theme": theme, "pois": themes[theme]["pois"], "with_outside_walls": len(rows),
            "bare_concrete_pct": _band([r["bare_concrete_pct"] for r in rows]),
            "main_finishes": {label(k): n for k, n in mains.most_common(20)},
            "schemes": [{"poi": r["poi"], "walls": [label(w) for w in r["walls"][:4]], "base": label(r["base"]),
                         "roof": label(r["roof"]), "bare_concrete_pct": r["bare_concrete_pct"]} for r in picked],
            "note": "walls: what the outside walls show, most used first, as a share of their faces; base: the bottom "
                    "course; roof: the roof's top faces. Paint a material with paint(<id>) from prefab_builder; "
                    "`poi render <poi> <png>` shows one. Give each POI in a pack its own main finish."}


def examples(cfg: Config, block: str, render_png: str | None = None, limit: int = 8, pick: int = 0) -> dict:
    """Vanilla POIs that use a block or shape, where in each, and a close-up render of one place."""
    import numpy as np
    _scripts_on_path()
    from tts import CHILD_MASK, Prefab, read_nim
    hits = []
    for base in _vanilla(cfg):
        try:
            _, nim = read_nim(str(base.with_name(base.name + ".blocks.nim")))
        except Exception:
            continue
        # a full block name is matched as written; a bare shape name in any material
        ids = [i for i, n in nim.items() if n == block or (":" not in block and ":" in n and n.split(":", 1)[1] == block)]
        if ids:
            hits.append((base, ids, nim))
    if not hits:
        shape = block.split(":", 1)[1] if ":" in block else None
        raise PrefabError(f"No vanilla POI uses {block!r}." + (f" Ask for the shape alone to see it in any material: "
                          f"poi examples {shape}" if shape else ""))
    rows = []
    for base, ids, nim in hits:
        p = Prefab(str(base.with_name(base.name + ".tts")))
        t = (p.blocks & 0xFFFF)
        m = np.isin(t, ids) & ((p.blocks & CHILD_MASK) == 0)
        n = int(m.sum())
        if not n:
            continue
        cells = np.argwhere(m)
        # the most typical place: the cell with the most of the same block around it
        mid = cells[len(cells) // 2]
        near = cells[(np.abs(cells - mid).max(1) <= 4)]
        z, y, x = (int(c) for c in near[len(near) // 2])
        rows.append(dict(poi=base.name, placed=n, at=[x, y, z], rotation=int((p.blocks[z, y, x] >> 16) & 0x1F),
                         block=nim[int(t[z, y, x])], _base=base))
    rows.sort(key=lambda r: -r["placed"])
    out = {"block": block, "pois": len(rows), "placed": sum(r["placed"] for r in rows),
           "examples": [{k: v for k, v in r.items() if k != "_base"} for r in rows[:limit]]}
    if render_png and rows:
        from . import render
        r = rows[min(pick, len(rows) - 1)]
        x, y, z = r["at"]
        out["render"] = render(cfg, str(r["_base"]), render_png,
                               ["--target", f"{x},{y},{z}", "--span", "10", "--ymax", str(y), "--pitch", "40"])
        out["render"]["shows"] = (f"{r['poi']} around {r['at']}, cut just above y {y} so a piece under a ceiling shows; "
                                  "--pick N renders example N. For another angle: poi render <poi> --target x,y,z "
                                  "--span 10 --ymax N --from deg")
    return out


def parts(cfg: Config, search: str | None = None, limit: int = 80) -> dict:
    """The game's ready-made parts (Data/Prefabs/Parts): porches, sheds, rooftop clutter, signs, fences,
    driveways, doorways, furniture groups. Builder.stamp copies one into a prefab."""
    folder = _game(cfg) / "Data/Prefabs/Parts"
    names = sorted(f.stem for f in folder.glob("*.tts"))
    kinds = Counter(re.sub(r"(_\d+)+$", "", re.sub(r"_(signs|\dway)$", "", n)).removeprefix("part_") for n in names)
    rows = []
    for n in names:
        if search and search.lower() not in n.lower():
            continue
        with open(folder / f"{n}.tts", "rb") as f:
            head = f.read(14)
        rows.append({"part": n, "size": list(struct.unpack_from("<hhh", head, 8)) if len(head) == 14 else None})
    return {"parts": len(names), "matched": len(rows), "list": rows[:limit],
            "kinds": dict(kinds.most_common(70)) if not search else None,
            "note": "size is x, y, z at turns=0. Look before stamping: `7dtd-kit poi render <part> out.png`. "
                    "In a build script: b.stamp(\"<part>\", x, y, z, turns=0..3) copies blocks, water and signs. "
                    "It skips sleeper volumes and triggers and returns what fitted."}
