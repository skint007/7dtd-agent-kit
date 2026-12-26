"""Where a block's surface really is inside its cell, and where a prop, a door or a window sits in its own.

shapes.py knows each shape's bounding box; that is too coarse for a round log, a ramp or a frame, and says nothing about
props. surfaces.npz holds every vanilla shape as a 32 x 32 x 32 grid of its cell (3 cm steps) and the size of every prop
model, measured from the game's meshes by `7dtd-kit poi shapes --rebuild`. Ask before putting something on, in front of
or into a wall that may not be a full block:

    import surfaces
    s = surfaces.surface(b, 5, 2, 9, "north")      # the north face of the block in that cell
    s.near, s.far, s.flush                         # 0.5, 0.5, 0.0: a half wall whose face is half a block back
    surfaces.reach("woodShapes:cubeHalf", 8)       # how far each side's surface is from that side of the cell
    surfaces.prop_box(b.game, "keyRackWood01", 0)  # (lo, hi) of its model, in cells from its parent cell's corner
    surfaces.back_gap(b, 5, 2, 10, "keyRackWood01", 0)   # the air between its back and the wall
    surfaces.under_gap(b, 5, 3, 9, "decoLamp", 0)  # the air between its foot and what it stands on
    surfaces.door_gaps(b, 7, 1, 9)                 # sides of a door you can look past: {"west": 0.12}
    surfaces.siblings(b.game, "recessedLight")     # the same model at another offset: {"recessedLightOffset": (0, 1, 0)}

`b` is a prefab_builder.Builder, or the view of a finished prefab `poi design` makes. Distances are in blocks (metres).
Terrain and blocks the table lacks (a mod's shapes, 45-degree turns) count as full: nothing is refused on a guess.
"""
import os
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import numpy as np

import shapes

N = 32                                                   # steps to a cell
_PATH = Path(os.environ.get("SDTDKIT_SURFACES") or Path(__file__).with_name("surfaces.npz"))
STEP = {"north": (0, 1), "east": (1, 0), "south": (0, -1), "west": (-1, 0)}
OPPOSITE = {"north": "south", "south": "north", "east": "west", "west": "east", "top": "bottom", "bottom": "top"}
SHORT = 0.1                                              # a surface this far short of a prop's cell leaves a gap you see
FLUSH = 0.07                                             # a surface no farther back than this reads as touching
SLIT = 0.35                                              # wider than this is an opening beside the door, not a slit
SEAM = 0.05                                              # a slit narrower than this between a door and its wall isn't seen
_T = None
_GAPS = {}                                               # door_gaps and window_gaps by what stands there


def _table():
    """surfaces.npz, read whole. Read again when a rebuild has replaced it, with everything worked out from the old one
    dropped (a long-running MCP server, a script beside a rebuild)."""
    global _T
    st = os.stat(_PATH)
    stamp = (st.st_ino, st.st_mtime_ns, st.st_size)
    if _T is None or _T["stamp"] != stamp:
        with open(_PATH, "rb") as h:
            st = os.fstat(h.fileno())                    # of the file read, should it be replaced meanwhile
            with np.load(h) as f:
                doors = {m: (f[f"d{i}_"], f[f"d{i}"]) for i, m in enumerate(f["solid_models"].tolist())}
                _T = dict(shape=dict(zip(f["shapes"].tolist(), f["index"].tolist())), voxels=f["voxels"],
                          box=dict(zip(f["models"].tolist(), f["boxes"].tolist())), doors=doors,
                          stamp=(st.st_ino, st.st_mtime_ns, st.st_size))
        for cached in (_solid, _depth, _door_model):
            cached.cache_clear()
        _GAPS.clear()
    return _T


def known(name):
    """True for a shape block the table has measured."""
    return ":" in name and shapes.key(name) in _table()["shape"] or name in _table()["shape"]


def solid(name, rot=0):
    """The shape as a grid [x, y, z] of N steps a side, True where it is solid, at a rotation (0-23). None for a block
    the table lacks."""
    _table()
    return _solid(name, rot)


@lru_cache(maxsize=4096)
def _solid(name, rot):
    if rot >= 24 or not known(name):
        return None
    t = _table()
    v = np.unpackbits(t["voxels"][t["shape"][shapes.key(name)]]).reshape(N, N, N).astype(bool)
    m = shapes.ROT[rot]                                  # world = m @ own: each world axis reads one own axis
    axes = [int(np.nonzero(m[a])[0][0]) for a in range(3)]
    v = v.transpose(axes)
    for a in range(3):
        if m[a][axes[a]] < 0:
            v = np.flip(v, a)
    v.setflags(write=False)
    return v


def depth(name, rot, side):
    """How far behind each point of the cell's face on `side` the shape's surface lies: an N x N grid over the face's two
    axes (x, y, z order), 0 at the face, inf where you look right through the cell. None for a block the table lacks."""
    _table()
    return _depth(name, rot, side)


@lru_cache(maxsize=8192)
def _depth(name, rot, side):
    v = _solid(name, rot)
    if v is None:
        return None
    axis = next(a for a in range(3) if shapes.VEC[side][a])
    if shapes.VEC[side][axis] > 0:
        v = np.flip(v, axis)
    d = np.where(v.any(axis), v.argmax(axis) / N, np.inf)
    d.setflags(write=False)
    return d


class Surface(NamedTuple):
    """One face of a cell. near / far: the nearest and farthest the surface lies behind the face (inf: a hole through);
    flush: the share of the face where it is within FLUSH of it; open: the share you can look through; lo, hi: the box of
    the flush part on the face, in blocks along its two axes (x, y, z order), None when there is none."""
    near: float
    far: float
    flush: float
    open: float
    lo: tuple | None
    hi: tuple | None


FULL = Surface(0.0, 0.0, 1.0, 0.0, (0.0, 0.0), (1.0, 1.0))
NOTHING = Surface(np.inf, np.inf, 0.0, 1.0, None, None)


def _at(b, x, y, z):
    """(name, rotation) of the block that owns a cell ("air" outside the prefab)."""
    if not b.inb(x, y, z):
        return "air", 0
    c = b.reserved.get((x, y, z), (x, y, z))
    return b.name(*c), b.rot(*c)


def _solid_block(b, n):
    return n not in ("air", "") and b.game.props(n).get("Shape") != "ModelEntity"


def face_depth(b, x, y, z, side):
    """depth() of the block in a cell: zeros for terrain and unmeasured blocks, inf for air and props."""
    n, r = _at(b, x, y, z)
    if not _solid_block(b, n):
        return np.full((N, N), np.inf)
    d = depth(n, r, side)
    return np.zeros((N, N)) if d is None else d


def surface(b, x, y, z, side):
    """The Surface a cell's block shows on `side` ("north", "east", "south", "west", "top", "bottom")."""
    return _measure(face_depth(b, x, y, z, side))


def _measure(d):
    on = np.argwhere(d <= FLUSH)
    lo, hi = (tuple(float(v) / N for v in on.min(0)), tuple(float(v + 1) / N for v in on.max(0))) if len(on) else (None, None)
    return Surface(float(d.min()), float(d.max()), round(float((d <= FLUSH).mean()), 3),
                   round(float(np.isinf(d).mean()), 3), lo, hi)


def reach(name, rot=0):
    """{side: how far back from that side of the cell the shape's nearest surface lies} (0: it reaches the side, 0.5: a
    half block's hollow side)."""
    out = {}
    for side in shapes.VEC:
        d = depth(name, rot, side)
        out[side] = 0.0 if d is None else float(d.min())
    return out


# ---- props -----------------------------------------------------------------------------------------

def _offset(game, name):
    """Where the model's own origin lands from the middle of the parent cell (BlockShapeModelEntity)."""
    p, dim = game.props(name), game.multidim(name)
    o = np.array([float(c) for c in (p.get("ModelOffset") or "0,0.5,0").split(",")])
    return o + [-0.5 if dim and dim[0] % 2 == 0 else 0.0, -0.5, -0.5 if dim and dim[2] % 2 == 0 else 0.0]


def _model(game, name):
    p = game.props(name)
    return p.get("Model") if p.get("Shape") == "ModelEntity" else None


def prop_box(game, name, rot=0):
    """(lo, hi) of a prop's model in blocks from the low corner of its parent cell, at a rotation (0-27): a wall clock's
    back at rotation 0 is the side it hangs by, a door's lo / hi along the wall's thickness where its leaf and frame are.
    None for a block with no measured model."""
    v = _table()["box"].get(_model(game, name) or "")
    if v is None or rot >= 28:
        return None
    c = np.array([v[:3], v[3:]]) + _offset(game, name)
    if rot >= 24:                                        # a 45-degree turn: the box round the turned box
        c, turn = np.array([(x, y, z) for x in c[:, 0] for y in c[:, 1] for z in c[:, 2]]), np.radians(45 + 90 * (rot - 24))
        c = np.stack([c[:, 0] * np.cos(turn) + c[:, 2] * np.sin(turn), c[:, 1],
                      c[:, 2] * np.cos(turn) - c[:, 0] * np.sin(turn)], 1) + 0.5
    else:
        c = c @ shapes.ROT[rot].T + 0.5
    return c.min(0), c.max(0)


@lru_cache(maxsize=None)
def _footprint(dim, rot):
    """(lowest, highest) cell a block of a size takes along each axis, from its parent cell."""
    from poi_edit import child_offset
    spans = [range(-(d // 2), round(d / 2 + 0.1)) if a != 1 else range(d) for a, d in enumerate(dim)]
    cells = np.array([child_offset((i, j, k), rot) for i in spans[0] for j in spans[1] for k in spans[2]])
    return cells.min(0), cells.max(0)


def siblings(game, name):
    """{block: (dx, dy, dz)} of the blocks that draw the same model in the same colour shifted from `name`'s place, at
    rotation 0, in blocks (the game's Offset and Centered variants): the way to bring a prop to a surface that isn't at
    the edge of its cell."""
    if _model(game, name) is None:
        return {}
    cache = game.__dict__.setdefault("_offset_siblings", {})
    if not cache:
        for n in game.blocks:
            m = _model(game, n)
            if m:
                p = game.props(n)
                key = (m, p.get("TintColor"), p.get("MultiBlockDim"), p.get("Class"), p.get("LootList"))
                cache.setdefault(key, []).append((n, tuple(round(float(v), 3) for v in _offset(game, n))))
                cache.setdefault(("of", n), key)
    key = cache[("of", name)]
    mine = np.array(dict(cache[key])[name])
    return {n: tuple(float(v) for v in np.round(np.array(o) - mine, 3)) for n, o in cache[key]
            if n != name and np.abs(np.array(o) - mine).max() > 0.01}


def _window(lo, hi):
    """The slice of an N-step cell a span covers (at least one step)."""
    a, c = int(np.floor(max(0.0, lo) * N + 1e-6)), int(np.ceil(min(1.0, hi) * N - 1e-6))
    a = min(a, N - 1)
    return slice(a, max(a + 1, min(c, N)))


def _behind(b, x, y, z, name, rot, side):
    """The air between a prop and what stands on `side` of it, over the part of the wall it covers: (how far the
    surface lies back from the edge of the cells the block takes, one flat array; how far the prop's own back stops short
    of that edge, negative when it reaches past it: a HalfBlock variant's does by half a block), or None without a measured
    model."""
    box = prop_box(b.game, name, rot)
    if box is None:
        return None
    lo, hi = box
    axis = next(a for a in range(3) if shapes.VEC[side][a])
    up = shapes.VEC[side][axis] > 0
    edge = float(hi[axis] if up else lo[axis])
    u, v = [a for a in range(3) if a != axis]

    def look(plane):                                     # the cells beyond the boundary `plane`
        out = []
        for i in range(int(np.floor(lo[u] + 0.03)), int(np.ceil(hi[u] - 0.03))):
            for j in range(int(np.floor(lo[v] + 0.03)), int(np.ceil(hi[v] - 0.03))):
                c = [0, 0, 0]
                c[axis], c[u], c[v] = plane if up else plane - 1, i, j
                d = face_depth(b, x + c[0], y + c[1], z + c[2], OPPOSITE[side])
                out.append(d[_window(lo[u] - i, hi[u] - i), _window(lo[v] - j, hi[v] - j)].ravel())
        return np.concatenate(out) if out else None
    first, last = _footprint(b.game.multidim(name) or (1, 1, 1), rot)
    plane = int(last[axis]) + 1 if up else int(first[axis])
    d = look(plane)
    if d is None:
        return None
    if np.isinf(d).all():                                # nothing there: a model that stands out over the next cell
        far = int(np.ceil(edge - 0.25)) if up else int(np.floor(edge + 0.25))       # (a hood's, a sink's Offset variant)
        if far > plane if up else far < plane:
            plane, d = far, look(far)
    return d, plane - edge if up else edge - plane


class Gap(NamedTuple):
    """near: the least air between the prop and the surface (inf: nothing there); recess: how much of it is the surface
    lying back from the edge of its cell, the rest being the prop's own shape; backed: the share of the prop's back (or
    foot) that has the surface within FLUSH of its nearest point."""
    near: float
    recess: float
    backed: float

    @property
    def short(self):
        """The surface stops short of the prop, and that is why there is air between them."""
        return min(self.near, self.recess) > SHORT


def _gap(b, x, y, z, name, rot, side):
    got = _behind(b, x, y, z, name, rot, side)
    if got is None:
        return None
    d, own = got
    r = float(d.min())
    return Gap(round(r + own, 3), round(r, 3), round(float((d <= r + FLUSH).mean()), 3) if np.isfinite(r) else 0.0)


def back_gap(b, x, y, z, name, rot, side=None):
    """The Gap between a prop put at a cell and the wall behind it. side: the side its back is on (from fronts.json when
    left out). None when its model or its back isn't known."""
    if side is None:
        import fronts
        side = fronts.back_at(name, rot)
    return _gap(b, x, y, z, name, rot, side) if side else None


def under_gap(b, x, y, z, name, rot):
    """The Gap between a prop's foot and what it stands on: recess 0.5 for a lamp in the cell over a bottom half block.
    Props count as nothing to stand on here. None when its model isn't known."""
    return _gap(b, x, y, z, name, rot, "bottom")


def off_wall(b, x, y, z, name, rot):
    """The Gap behind a prop vanilla always backs flush onto a wall (fronts.flush) when the wall behind it stops short of
    its cell: a key rack half a block off the hollow side of a half-thick wall. None when it touches, when nothing at all
    stands there, or for props that needn't touch."""
    import fronts
    if rot > 3 or not fronts.flush(name):
        return None
    g = back_gap(b, x, y, z, name, rot)
    return g if g and g.short and g.recess < 1 and g.near - g.recess <= 2 * SHORT else None


def hovers(b, x, y, z, name, rot):
    """The Gap under a prop vanilla stands on things (fronts.rests) when what is under it stops short of its cell: a
    lantern half a block over a bottom half block, a toilet over one whatever the wall behind it. None when it stands,
    when nothing at all is under it, or for props that hang."""
    import fronts
    if 3 < rot < 24 or not (fronts.rests(name) or fronts.rests_loosely(name)):
        return None
    g = under_gap(b, x, y, z, name, rot)
    if g is None or not g.short or g.recess >= 1 or g.near - g.recess > 2 * SHORT:
        return None                                      # it stands, or its model never reaches the floor of its cell
    return g


VARIANT = ("HalfBlock", "Offset", "Centered", "SideCentered", "CTR")


def variants(game, name):
    """The game's other versions of a prop that sit elsewhere in the cell: those that draw the same model shifted
    (siblings), and those named for it (conduitSingleCentered, conduitSingleOffset, elevatorOutsideButtonPanelHalfBlock)."""
    out = [n for n in siblings(game, name)]
    stem = name
    for w in ("SideCentered", *VARIANT):
        stem = stem.replace(w, "")
    cuts = [stem] + [stem[:i] + w + stem[i:] for w in VARIANT for i in range(len(stem), 2, -1)]
    return out + [n for n in dict.fromkeys(cuts) if n != name and n not in out and game.exists(n) and _model(game, n)]


def reaching(b, x, y, z, name, rot, side):
    """The first of a prop's variants whose back meets the wall on `side` at the same cell and rotation, or None."""
    for n in variants(b.game, name):
        g = back_gap(b, x, y, z, n, rot, side)
        if g and -SHORT <= g.near <= FLUSH and (b.game.multidim(n) or (1, 1, 1)) == (b.game.multidim(name) or (1, 1, 1)):
            return n
    return None


HUNG_SHAPES = ("crown", "signLetter")                     # shape blocks that hang on the wall behind them


def shape_off_wall(b, x, y, z, name, rot):
    """The gap behind a crown moulding or a sign letter whose wall stops short of its cell (a window's pane in the middle
    of its own, the hollow side of a half-thick wall), or None."""
    if rot >= 24 or not known(name) or not shapes.key(name).startswith(HUNG_SHAPES):
        return None
    lo, hi = shapes.box(name, rot)
    for side, (dx, dz) in STEP.items():
        a = 0 if dx else 2
        if hi[a] - lo[a] > 0.55:
            continue                                     # not the side it lies flat on
        g = shape_gap(b, x, y, z, name, rot, side)
        n = _at(b, x + dx, y, z + dz)[0]
        if g is not None and SHORT < g < 1 and "Destroyed" not in n and not shapes.key(n).startswith(HUNG_SHAPES):
            return round(g, 2)
    return None


def shape_gap(b, x, y, z, name, rot, side):
    """How far back the wall on `side` lies behind the part of a shape block (a crown moulding, a shelf) that touches
    that side of its cell: 0 when they meet, inf with nothing there, None when the shape doesn't touch it."""
    mine = depth(name, rot, side)
    if mine is None or not (mine <= FLUSH).any():
        return None
    dx, dy, dz = shapes.VEC[side]
    return float(face_depth(b, x + dx, y + dy, z + dz, OPPOSITE[side])[mine <= FLUSH].min())


# ---- doors -----------------------------------------------------------------------------------------

HEIGHTS = (0.3, 0.8, 1.2, 1.7)                           # where a door's sides are looked past, above its foot


@lru_cache(maxsize=None)
def _door_model(model):
    if (packed := _table()["doors"].get(model)) is None:
        return None
    head, bits = packed
    size = head[3:]
    v = np.unpackbits(bits)[:int(np.prod(size))].reshape(size).astype(bool)
    return head[:3], v


# Doors vanilla itself hangs with their edges open: bars and grilles, roll-ups and shutters on a wall's face, closet,
# cabinet and stall doors (one in ten of these and more have a slit; few of the rest do)
LOOSE_DOORS = ("jailDoor", "chainlink", "rollUp", "shutters", "closetDoor", "tallCabinet", "bathroomStall", "ironGarage",
               "portaPotty", "woodenFence", "BulletproofSliding", "banditWall", "tentBio", "shippingContainer", "cellarDoor", "houseSliding",
               "elevatorDoor")


def is_loose(name):
    """One of LOOSE_DOORS: its edges show in any wall, so no gap beside it is a fault."""
    return any(w in name for w in LOOSE_DOORS)


def is_door(game, name):
    """A door, gate or roll-up door that has a measured leaf (not an armoire's, a hatch's or a car's)."""
    return (game.props(name).get("BlockTag") == "Door" and not name.startswith("cnt")
            and _model(game, name) in _table()["doors"] and "atch" not in name)


def _door_slices(game, name):
    """The door at rotation 0, seen from above and from its side: (plan [x, z], section [y, z], first step of each axis
    from the parent cell's corner). A step counts when the door fills it over half its height (width): handles, hinges
    and panels don't."""
    head, v = _door_model(_model(game, name))
    lo = np.rint(head + (_offset(game, name) + 0.5) * N).astype(int)
    y0, y1 = max(0, N // 4 - lo[1]), max(1, 7 * N // 4 - lo[1])
    plan = v[:, y0:y1].mean(1) >= 0.5
    w = v.shape[0]
    section = v[w // 4:max(w // 4 + 1, 3 * w // 4)].mean(0) >= 0.5
    return plan, section, lo


def _paste(grid, part, at):
    """OR a 2D part into a grid with its corner at `at`, clipped."""
    a = [max(0, at[i]) for i in (0, 1)]
    e = [min(grid.shape[i], at[i] + part.shape[i]) for i in (0, 1)]
    if a[0] < e[0] and a[1] < e[1]:
        grid[a[0]:e[0], a[1]:e[1]] |= part[a[0] - at[0]:e[0] - at[0], a[1] - at[1]:e[1] - at[1]]


def _see_through(grid):
    """How wide a view crosses a 2D grid [across, depth] from its first depth to its last, in steps: straight lines up to
    60 degrees off square through empty steps, counted by the narrowest slit they pass. 0 when none gets through."""
    na, nd = grid.shape
    if grid.all(0).any():
        return 0.0                                       # one depth is closed right across
    at = np.rint(np.arange(na)[None, :, None] + _SLOPES[:, None, None] * np.arange(nd)).astype(int)
    clear = ((at >= 0) & (at < na)).all(2) & ~grid[np.clip(at, 0, na - 1), np.arange(nd)].any(2)
    run, best = np.zeros(len(_SLOPES)), np.zeros(len(_SLOPES))
    for i in range(na):                                  # neighbouring clear lines: the slit's width at each slant
        run = np.where(clear[:, i], run + 1, 0)
        best = np.maximum(best, run)
    return float((best / np.sqrt(1 + _SLOPES ** 2)).max())


_SLOPES = np.linspace(-1.75, 1.75, 43)


def door_gaps(b, x, y, z, name=None, rot=None):
    """{side: width} of the slits you can look through past a door's edges with the door shut: "north" / "east" /
    "south" / "west" for its two jambs and "top" for the lintel, each in blocks; {} when it is sealed all round. The jamb
    may be up to a cell in front of or behind the door's own cell. A side with nothing but air beside it (no wall at all)
    is left out, as is one with broken wall, and the slit a leaf narrower than its opening shows in any wall (a trailer
    door's 5 cm). x, y, z: the door's parent cell; name and rot when it isn't put yet."""
    if name is None:
        name, rot = b.name(x, y, z), b.rot(x, y, z)
    if not is_door(b.game, name) or rot > 3:
        return {}
    plan, section, lo = _door_slices(b.game, name)
    dim = b.game.multidim(name) or (1, 2, 1)
    x0, x1 = -(dim[0] // 2), round(dim[0] / 2 + 0.1)     # the opening it stands in, in its own cells: [x0, x1)
    m = shapes.ROT[rot]
    low, high = prop_box(b.game, name, 0)                # a leaf narrower than its opening shows a slit in any wall
    seams = [max(SEAM, float(c) + 1 / N) for c in (low[0] - x0, x1 - high[0], dim[1] - high[1])]
    door = (_model(b.game, name), tuple(_offset(b.game, name)), tuple(dim))       # a mod can redraw a vanilla door

    def cell(i, j, k):
        """(solid grid, kind) of the block at an offset in the door's own turn"""
        d = m @ np.array((i, j, k))
        c = (x + int(d[0]), y + int(d[1]), z + int(d[2]))
        n, r = _at(b, *c)
        if n == "air":
            return "air"
        if not _solid_block(b, n):
            return ("prop", n, (r - rot) % 4) if r < 4 else "air"
        if not known(n) or r >= 24:
            return "full"
        return n, shapes.turn(r, -rot)
    out = {}
    turn = {v: k for k, v in shapes.VEC.items()}
    for side, wall, inner, seam in ((-1, x0 - 1, x0, seams[0]), (1, x1, x1 - 1, seams[1])):
        rows = [tuple(cell(wall, j, k) for k in (-1, 0, 1)) for j in range(min(2, dim[1]))]
        reveal = [tuple(cell(inner, j, k) for k in (-1, 1)) for j in range(min(2, dim[1]))]
        key = (door, side, tuple(rows), tuple(reveal))
        if key not in _GAPS:
            _GAPS[key] = _side_gap(plan, lo, side, wall, rows, reveal, seam)
        if _GAPS[key]:
            out[turn[tuple(int(v) for v in m @ np.array((side, 0, 0)))]] = _GAPS[key]
    top = {tuple(cell(i, dim[1], k) for k in (-1, 0, 1)) for i in range(x0, x1)}
    widths = []
    for row in top:
        key = (door, "top", row)
        if key not in _GAPS:
            _GAPS[key] = _top_gap(section, lo, dim[1], row, seams[2])
        widths.append(_GAPS[key])
    if widths and max(widths):
        out["top"] = max(widths)
    return out


def _slab(what, take):
    """A cell's 2D cut: take(solid grid) for a shape, everything for a full block, nothing for air and props."""
    if what == "full":
        return np.ones((N, N), bool)
    if what == "air" or what[0] == "prop":
        return np.zeros((N, N), bool)
    return take(solid(*what))


def _ruin(row):
    return any(w not in ("air", "full") and ("Destroyed" in w[0] or "roken" in w[0]) for w in row)


def _side_gap(plan, lo, side, wall, rows, reveal, seam):
    if any(_ruin(r) for r in rows) or any(all(w == "air" or w[0] == "prop" for w in r) for r in rows):
        return 0.0                                       # broken on purpose, or no wall beside it
    if any(w != "air" and w[0] == "prop" for r in rows for w in r[1:2]):
        return 0.0                                       # another door, a cupboard: not judged
    widths = []
    for h in HEIGHTS:
        j = int(h)
        if j >= len(rows):
            continue
        level = int((h - j) * N)
        # the jamb's cell and the first cell of the opening, three cells deep
        grid = np.zeros((2 * N, 3 * N), bool)
        jamb, open_ = (0, N) if side < 0 else (N, 0)
        for k in range(3):
            grid[jamb:jamb + N, k * N:(k + 1) * N] = _slab(rows[j][k], lambda v: v[:, level])
        for k, w in zip((0, 2), reveal[j]):
            grid[open_:open_ + N, k * N:(k + 1) * N] = _slab(w, lambda v: v[:, level])
        first = wall if side < 0 else wall - 1           # the cell at the grid's low end
        _paste(grid, plan, (lo[0] - first * N, lo[2] + N))
        if side < 0:
            grid[2 * N - N // 4:] = True                 # past the door's middle is the other side's
        else:
            grid[:N // 4] = True
        widths.append(_see_through(grid) / N)
    widths.sort()
    w = widths[len(widths) // 2] if widths else 0.0      # at half its height or more
    return round(w, 2) if w > seam else 0.0


def _top_gap(section, lo, height, row, seam):
    if _ruin(row) or all(w == "air" or w[0] == "prop" for w in row):
        return 0.0
    grid = np.zeros((2 * N, 3 * N), bool)
    for k in range(3):                                   # the cut through the middle of the lintel
        grid[N:, k * N:(k + 1) * N] = _slab(row[k], lambda v: v[N // 2])
    _paste(grid, section, (lo[1] - (height - 1) * N, lo[2] + N))
    grid[:N // 4] = True
    w = _see_through(grid) / N
    return round(w, 2) if w > seam else 0.0


# ---- windows ---------------------------------------------------------------------------------------

REVEAL = 0.4                                             # share of its face a wall shows a window set in it: half a block
NOT_REVEAL = ("window", "door", "rail", "fence", "stair", "ladder")
JOINT = N // 4                                           # how far from the joint a slit counts, in steps
PANE = 0.25                                              # a window no thicker than this is a pane that needs its wall


def _is_glass(name):
    n = name.lower()
    return "window" in n and not any(w in n for w in ("trim", "curtain", "blind", "shutter", "awning", "sill", "drapes",
                                                      "plug", "boarded", "filler",
                                                      "wedge", "triangle", "ramp"))


def pane(name, rot):
    """(axis, from, to) of a window pane: the axis (0 east, 1 up, 2 north) it is thin along and where in its cell it
    stands; None for a window as thick as its wall, or no window."""
    if ":" not in name and not known(name) or not _is_glass(name) or not known(name) or rot >= 24:
        return None
    lo, hi = shapes.box(name, rot)
    size = hi - lo
    axis = int(size.argmin())
    if size[axis] > PANE or axis == 1 or sorted(size)[1] < 0.9:
        return None
    return axis, round(float(lo[axis]), 3), round(float(hi[axis]), 3)


def window_gaps(b, x, y, z, name=None, rot=None, strict=False):
    """{side: width} of the slits between a window pane and the wall it stands in, as door_gaps gives them for a door:
    "top", "bottom" and the two sides along the wall. {} when it meets the wall all round; sides with another window, a
    door, a prop, broken wall or nothing at all are left out, and with strict=False so are posts and plates (mullions)."""
    if name is None:
        name, rot = _at(b, x, y, z)
    p = pane(name, rot)
    if p is None or "roken" in name or "Empty" in name:
        return {}
    axis = p[0]
    own = solid(name, rot)
    seen = own.any(axis)                                 # its outline, over the two other axes in x, y, z order
    along = 2 - axis                                     # the other level axis
    out = {}

    def what(c):
        n, r = _at(b, *c)
        if n == "air" or not _solid_block(b, n):
            return "air"
        return (n, r) if known(n) and r < 24 else "full"
    nrm = np.eye(3, dtype=int)[axis]
    for side, v in shapes.VEC.items():
        if v[axis]:
            continue
        edge = seen.take(0 if min(v) < 0 else N - 1, [a for a in range(3) if a != axis].index(next(a for a in range(3) if v[a])))
        if edge.mean() < 0.8:
            continue                                     # a triangle's or an arch's point
        c = np.array((x, y, z)) + v
        if not b.inb(*(int(i) for i in c)):
            continue
        n = _at(b, *(int(i) for i in c))[0]
        if n == "air" or not _solid_block(b, n) or any(w in n.lower() for w in NOT_REVEAL):
            continue
        if surface(b, *(int(i) for i in c), OPPOSITE[side]).flush < (0.02 if strict else REVEAL):
            continue                                     # a post, a bar or a plate: a mullion, not the wall
        row = tuple(what(tuple(int(i) for i in c + k * nrm)) for k in (-1, 0, 1))
        near = tuple(what((x + int(k * nrm[0]), y, z + int(k * nrm[2]))) for k in (-1, 1))
        if _ruin(row):
            continue
        key = (name, rot, side, row, near)
        if key not in _GAPS:
            _GAPS[key] = _pane_gap(own, axis, along, side, v, row, near)
        if _GAPS[key]:
            out[side] = _GAPS[key]
    return out


def _pane_gap(own, axis, along, side, v, row, near):
    across = 1 if side in ("top", "bottom") else along
    third = 3 - axis - across                            # slices are taken at steps along this axis
    first = v[across] < 0                                # the wall is at the grid's low end
    widths = []
    for level in (3, 9, 16, 22, 28):
        def take(s):
            cut = np.take(s, level, third)               # two axes left, in x, y, z order
            return cut if across < axis else cut.T
        grid = np.zeros((2 * N, 3 * N), bool)
        wall, mine = (0, N) if first else (N, 0)
        for k in range(3):
            grid[wall:wall + N, k * N:(k + 1) * N] = _slab(row[k], take)
        for k, w in zip((0, 2), near):
            grid[mine:mine + N, k * N:(k + 1) * N] = _slab(w, take)
        # a view over a sill plate or a slope's low end isn't one past the pane: the wall counts as solid on from
        # the first thing met in it, and from JOINT on
        cell = grid[wall:wall + N, N:2 * N]
        cell = cell[::-1] if first else cell
        cell[JOINT:] = True
        cell |= np.logical_or.accumulate(cell, 0)
        grid[mine:mine + N, N:2 * N] |= take(own)
        if first:
            grid[2 * N - N // 4:] = True
        else:
            grid[:N // 4] = True
        widths.append(_see_through(grid) / N)
    w = sorted(widths)[2]                                # half its length, or the notches between round logs
    if w <= SEAM and side not in ("top", "bottom") and max(widths) > 2 * SEAM:
        w = max(widths)
    return round(w, 2) if w > SEAM else 0.0


# ---- sinks -----------------------------------------------------------------------------------------

BASIN = 0.15                                             # a counter top's opening: deeper than this
SINKS = {"counterMountedSinkCommercial": "round", "counterMountedSinkCommercialOffset": "round", "sinkKitchen": "square"}


def _plan(game, name, rot):
    """A stored model seen from above: (filled [x, z], first step of each axis from the parent cell's corner), or
    None for a model the table lacks (a mod's)."""
    if (m := _door_model(_model(game, name))) is None:
        return None
    head, v = m
    lo = np.rint(head + (_offset(game, name) + 0.5) * N).astype(int)
    p = v.any(1)
    corners = [(lo[0], lo[2]), (lo[0] + p.shape[0], lo[2] + p.shape[1])]
    for _ in range(rot % 4):                             # a clockwise quarter turn: (x, z) -> (z, 1 - x)
        p = np.flip(p.T, 1)
        corners = [(c[1], N - c[0]) for c in corners]
    return p, np.array(corners).min(0)


def counter_hole(name, rot=0):
    """The share of a counter's top that opens into it (0: a plain top a sink can't go in), or None when unknown."""
    d = depth(name, rot, "top")
    return None if d is None else round(float((d > BASIN).mean()), 3)


def sink_fit(b, x, y, z, name=None, rot=None):
    """How a counter sink sits in the counter under it: (cell of the counter, its block, share of the counter's top left
    open round the basin). The share is None when that top has no hole for it, the block is "air" when there is no counter.
    None for other blocks and for a sink or counter with no measured model. x, y, z: the sink's parent cell; name and rot when it isn't put yet."""
    if name is None:
        name, rot = _at(b, x, y, z)
    if name not in SINKS or rot > 3:
        return None
    if (seen := _plan(b.game, name, rot)) is None:
        return None
    p, lo = seen
    mid = lo + np.array(p.shape) / 2                     # the Offset one draws its model over the next cell
    cx, cz = int(np.floor(mid[0] / N)), int(np.floor(mid[1] / N))
    c = (x + cx, y - 1, z + cz)
    n, r = _at(b, *c)
    if not _solid_block(b, n):
        return c, n if n else "air", 0.0
    if not known(n) or r >= 24:
        return None
    hole = depth(n, r, "top") > BASIN
    if hole.mean() < 0.05:
        return c, n, None
    over = np.zeros((N, N), bool)
    _paste(over, p, (int(lo[0]) - cx * N, int(lo[1]) - cz * N))
    return c, n, round(float((hole & ~over).mean()), 3)


# ---- a whole prefab --------------------------------------------------------------------------------

def _behind_name(b, x, y, z, name, rot):
    import fronts
    dx, dz = STEP[fronts.back_at(name, rot)]
    return _at(b, x + dx, y, z + dz)[0]


# ---- doors out of their wall, shapes that hang in the air --------------------------------------------

def _band(b, x, y, z, rot):
    """(first, last) depth a wall block takes up in its cell, in blocks along a door's own thickness at the door's rotation
    (0 at its south face), or None for air, props, panes and broken blocks."""
    n, r = _at(b, x, y, z)
    if not _solid_block(b, n) or _is_glass(n) or _ruin([(n,)]):
        return None
    if not known(n) or r >= 24:
        return 0.0, 1.0
    on = np.nonzero(solid(n, shapes.turn(r, -rot))[:, N // 2].mean(0) > 0.5)[0]
    return (on[0] / N, (on[-1] + 1) / N) if len(on) else None


def door_proud(b, x, y, z, name=None, rot=None):
    """How far a door's leaf stands out of the thinner wall right beside it, in blocks: 0.0 when at least half of its thickness is
    within the wall on both sides. Nothing shows through such a door, but its frame sticks out of the wall or its edge is bare."""
    if name is None:
        name, rot = b.name(x, y, z), b.rot(x, y, z)
    if not is_door(b.game, name) or is_loose(name) or rot > 3:
        return 0.0
    plan, _, lo = _door_slices(b.game, name)
    on = np.nonzero(plan.any(0))[0]
    a, e = max(0.0, (lo[2] + on[0]) / N), min(1.0, (lo[2] + on[-1] + 1) / N)      # the part of the leaf in its own cell
    if e - a <= 0:
        return 0.0                                       # a trailer door: outside its cell in any wall
    dim = b.game.multidim(name) or (1, 2, 1)
    worst = 0.0
    for side in (-(dim[0] // 2) - 1, round(dim[0] / 2 + 0.1)):
        for j in range(min(2, dim[1])):
            c = shapes.ROT[rot] @ np.array((side, j, 0))
            band = _band(b, x + int(c[0]), y + int(c[1]), z + int(c[2]), rot)
            if band and min(e, band[1]) - max(a, band[0]) < (e - a) / 2:
                worst = max(worst, e - band[1], band[0] - a)
    return round(float(worst), 2)


SLOPES = ("ramp", "wedge", "plateRamp", "plateWedge", "halfRamp")
_SHARED = {}


def _touch(b, p, q, side):
    """The shapes in two neighbouring cells meet (q lies on `side` of p)."""
    k = _at(b, *p), _at(b, *q), side
    if k not in _SHARED:
        _SHARED[k] = int((face_depth(b, *p, side) + face_depth(b, *q, OPPOSITE[side]) <= SHORT).sum()) >= 8
    return _SHARED[k]


def _held(b, c, most=60):
    """The cells joined to a shape by faces that touch, or None when something may hold them: the building (more than `most`
    cells), a prop under them, a block close over them."""
    todo, seen = [c], {c}
    while todo:
        p = todo.pop()
        for side, v in shapes.VEC.items():
            q = p[0] + v[0], p[1] + v[1], p[2] + v[2]
            if q in seen or not b.inb(*q) or not _solid_block(b, _at(b, *q)[0]) or not _touch(b, p, q, side):
                continue
            seen.add(q)
            todo.append(q)
            if len(seen) > most:
                return None
    for x, y, z in seen:                                 # standing on props (a trailer on its wheels), or tucked up under a roof
        low, high = _at(b, x, y - 1, z)[0], _at(b, x, y + 1, z)[0]
        if _model(b.game, low) or (x, y + 1, z) not in seen and _solid_block(b, high):
            return None
    return seen


def floating(b):
    """Shapes with air all round them that should stand on the floor, as (cells, lowest cell, blocks of air under it, "floor" or
    "slope"): a half block turned to the top of its cell as a table without legs, or a level post on a sloping floor."""
    out, seen, flat = [], set(), {}
    for z, y, x in np.argwhere(b.blocks != 0) if hasattr(b, "blocks") else np.argwhere(b.g.type != 0):
        c, under = (int(x), int(y), int(z)), (int(x), int(y) - 1, int(z))
        if c in b.reserved or c in seen or c[1] < 1:
            continue
        n, r = b.name(*c), b.rot(*c)
        floor, turn = _at(b, *under)
        if (n, r, floor, turn) not in flat:
            flat[n, r, floor, turn] = _air_under(b, c, under, n, floor)
        gap, what = flat[n, r, floor, turn]
        if gap and (cells := _held(b, c)):
            seen |= cells
            out.append((sorted(cells), c, gap, what))
    return out


def _air_under(b, c, under, n, floor):
    if not (_solid_block(b, n) and known(n) and _solid_block(b, floor)) or _is_glass(n) or _ruin([(n,)]):
        return 0.0, ""
    up, down = face_depth(b, *under, "top"), face_depth(b, *c, "bottom")
    if np.isinf(up).any():
        return 0.0, ""
    gap = down + up
    if shapes.key(floor).startswith(SLOPES) and np.ptp(up) > 0.3:
        least = float(gap.min())
        return (round(least, 2), "slope") if SHORT < least < 1 and not shapes.key(n).startswith(SLOPES) else (0.0, "")
    # a thin rail or trim may hang a little off the floor: only a wide, level underside reads as a table top
    wide = np.isfinite(gap).mean() > 0.6
    return (round(float(gap.min()), 2), "floor") if wide and gap.min() >= 0.3 else (0.0, "")


def faults(b):
    """Everything in a prefab that misses the surface it belongs on, as {"off_wall", "hovering", "doors", "proud",
    "windows", "sinks", "floating"}: lists of (cell, block, what, blocks of air or sides). `poi design` reports the same: run it on a Builder
    before saving to fix them in the script."""
    out = {k: [] for k in ("off_wall", "hovering", "doors", "proud", "windows", "sinks", "floating")}
    import fronts
    g = b.game
    names = {}
    for z, y, x in np.argwhere(b.blocks != 0) if hasattr(b, "blocks") else np.argwhere(b.g.type != 0):
        c = (int(x), int(y), int(z))
        if c in b.reserved:
            continue
        n, r = b.name(*c), b.rot(*c)
        if n not in names:
            prop = _model(g, n) is not None
            names[n] = (prop and fronts.flush(n), prop and (fronts.rests(n) or fronts.rests_loosely(n)),
                        prop and is_door(g, n) and not is_loose(n), _is_glass(n) and known(n),
                        n in SINKS, not prop and known(n) and shapes.key(n).startswith(HUNG_SHAPES))
        flush, rests, door, glass, sink, hung = names[n]
        if flush and (v := off_wall(b, *c, n, r)):
            out["off_wall"].append((c, n, _behind_name(b, *c, n, r), round(v.recess, 2)))
        if hung and (v := shape_off_wall(b, *c, n, r)):
            out["off_wall"].append((c, n, "", v))
        if rests and (v := hovers(b, *c, n, r)):
            out["hovering"].append((c, n, _at(b, c[0], c[1] - 1, c[2])[0], round(v.recess, 2)))
        if door and (v := {k: w for k, w in door_gaps(b, *c, n, r).items() if w <= SLIT}):
            out["doors"].append((c, n, "", v))
        elif door and (v := door_proud(b, *c, n, r)) > SHORT:
            out["proud"].append((c, n, "", v))
        if glass and (v := window_gaps(b, *c, n, r)):
            out["windows"].append((c, n, "", v))
        if sink and (v := sink_fit(b, *c, n, r)) and (v[2] is None or v[2] > 0.01):
            out["sinks"].append((c, n, v[1], v[2]))
    for _, c, gap, what in floating(b):
        out["floating"].append((c, b.name(*c), what, gap))
    return out
