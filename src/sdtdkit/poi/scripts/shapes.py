"""Block shapes: what each one looks like, how vanilla uses it, and the rotation that puts it where you want it.

The game has about 2,260 shapes (concreteShapes:crown, woodShapes:windowTrim, brickShapes:wedge60...) and 24
rotations of each. shapes.json holds every shape's geometry at rotation 0, measured from the game's own meshes,
and where the game's own POIs put it (see sdtdkit.poi.catalog). So a rotation is solved, not guessed:

    import shapes
    shapes.rot_toward("crown", "south", "top")          # crown moulding against a south wall, under the ceiling
    shapes.rot_toward("windowTrim", "north", "west")    # flat on a north wall, at the west end of its cell
    shapes.rot_toward("plate", "top")                   # a plate against the ceiling
    shapes.rot_toward("ramp", "bottom", "east")         # a roof slope with its high side to the east
    shapes.rot_facing("cubeBaseboard", "north")         # a full cube whose baseboard shows on the north face

Names may carry their material ("woodShapes:crown"); only the shape part is looked up. Sides are "north", "east",
"south", "west", "top", "bottom" (prefab z+ is north, x+ east). A shape missing from the table raises
UnknownShape: render it (7dtd-kit poi shape <name> --render x.png) and pass a rotation yourself.
"""
import json
import math
import os
from pathlib import Path

import numpy as np

SIDES = ("south", "west", "north", "east")          # rotation r turns side i into side (i + r) % 4
VEC = {"top": (0, 1, 0), "bottom": (0, -1, 0), "north": (0, 0, 1), "south": (0, 0, -1), "east": (1, 0, 0), "west": (-1, 0, 0)}
COVER = ("top", "bottom", "north", "west", "south", "east")     # order of a shape's "cover" list (and of paint faces)
_PATH = Path(os.environ.get("SDTDKIT_SHAPES") or Path(__file__).with_name("shapes.json"))
_TABLE = None


class UnknownShape(ValueError):
    pass


def _quat(angle, axis):
    s = math.sin(math.radians(angle) / 2)
    return np.array([axis[0] * s, axis[1] * s, axis[2] * s, math.cos(math.radians(angle) / 2)])


def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz])


def _qmat(q):
    x, y, z, w = q
    return np.rint(np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                             [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                             [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])).astype(int)


_UP, _RIGHT, _FWD = (0, 1, 0), (1, 0, 0), (0, 0, 1)
# BlockShapeNew.rotationsToQuats, rotations 0-23 (24-27 are the 45-degree turns; they have no integer matrix):
# 0-3 upright, turned clockwise seen from above; 4-7 upside down; 8-23 lying on a side.
ROT = ([_qmat(_quat(a, _UP)) for a in (0, 90, 180, 270)]
       + [_qmat(_qmul(_quat(180, _RIGHT), _quat(a, _UP))) for a in (180, 270, 360, 450)]
       + [_qmat(_qmul(_quat(90, _RIGHT), _quat(a, _UP))) for a in (180, 270, 360, 450)]
       + [_qmat(_qmul(_quat(90, _FWD), _quat(a, _UP))) for a in (0, 90, 180, 270)]
       + [_qmat(_qmul(_quat(270, _RIGHT), _quat(a, _UP))) for a in (0, 90, 180, 270)]
       + [_qmat(_qmul(_quat(270, _FWD), _quat(a, _UP))) for a in (0, 90, 180, 270)])
_INDEX = {m.tobytes(): i for i, m in enumerate(ROT)}


def table():
    global _TABLE
    if _TABLE is None:
        if not _PATH.is_file():
            raise UnknownShape(f"No shapes table at {_PATH}; run: 7dtd-kit poi shapes --rebuild")
        _TABLE = json.loads(_PATH.read_text())["shapes"]
    return _TABLE


def key(name):
    """The table key of a block name: the shape of a "material:shape" block, else the name itself."""
    return name.split(":", 1)[1] if ":" in name else name


def known(name):
    return key(name) in table()


def info(name):
    """A shape's entry: lo/hi (bounding box in the unit cell), vol (share of the cell filled; None for panes and
    other open meshes), cen (centre of mass), cover (how much of each cell face it covers, in COVER order), cat
    (the game's shape menu categories), front, and vanilla's usage when it places the shape (n, pois, rot, sides,
    near, mats, where, eg)."""
    v = table().get(key(name))
    if v is None:
        raise UnknownShape(f"{name}: not in the shapes table. Look it up with `7dtd-kit poi shapes --search`, or "
                           "pass a rotation yourself.")
    return v


def box(name, rot=0):
    """(lo, hi) of the shape's bounding box in its cell at a rotation (0-23)."""
    v = info(name)
    corners = np.array([v["lo"], v["hi"]]) - 0.5
    turned = corners @ ROT[rot].T
    return turned.min(0) + 0.5, turned.max(0) + 0.5


def lean(name, rot=0):
    """Where the shape's bulk sits in its cell at a rotation: its centre of mass minus the cell centre."""
    return ROT[rot] @ (np.array(info(name)["cen"]) - 0.5)


def covers(name, rot, side):
    """Share (0-1) of the cell face on `side` the shape covers at a rotation: 1.0 means it closes that face."""
    v = info(name)
    back = ROT[rot].T @ np.array(VEC[side])              # the rotation-0 face that ends up on `side`
    for face, vec in VEC.items():
        if tuple(int(c) for c in back) == vec:
            return v["cover"][COVER.index(face)]
    return 0.0


def rot_toward(name, *sides):
    """The rotation (0-23) that puts the shape's bulk toward the given sides, most important first: the side it
    lies flat against, then the end or edge of the cell it sits at. Upright and upside-down rotations win over
    lying ones whenever one of them reaches every side. Raises for shapes whose bulk is centred (full cubes,
    centred poles): they look the same turned any way, or need rot_facing."""
    if not sides:
        raise ValueError("rot_toward needs at least one side")
    m = np.array(info(name)["cen"]) - 0.5
    if float(np.abs(m).max()) < 0.02:
        raise UnknownShape(f"{name} sits in the middle of its cell, so it has no side to put toward {sides}. "
                           "For a full cube with a trim face use rot_facing.")
    weights = (4.0, 2.0, 1.0)
    want = [np.array(VEC[s]) for s in sides[:3]]

    def leans(r):
        t = ROT[r] @ m
        return [float(t @ v) for v in want]
    # an upright or upside-down rotation that reaches every side wins; lying ones only when none does (a plate
    # against a wall). Among those that reach, the first side counts most.
    for group in (range(8), range(24)):
        ok = [r for r in group if min(leans(r)) > 0.02]
        if ok:
            return max(ok, key=lambda r: (round(sum(w * d for w, d in zip(weights, leans(r))), 4), -r))
    raise UnknownShape(f"{name} can't be turned toward {sides}: its bulk doesn't reach all of them at once")


def rot_facing(name, side):
    """The rotation (0-3) that turns the shape's front (the face with the baseboard, trim line or opening; for
    shapes that hug a wall, the side away from it) to `side`."""
    front = info(name).get("front")
    if front not in SIDES:
        raise UnknownShape(f"{name} has no single front in the shapes table (front: {front!r}); use rot_toward, or "
                           f"check it with `7dtd-kit poi shape {key(name)} --render x.png`.")
    return (SIDES.index(side) - SIDES.index(front)) % 4


FULL_FACE = frozenset((i, j) for i in (1, 3, 5, 7) for j in (1, 3, 5, 7))      # a cube's face: all sixteen squares
_FACES = {}
_PLANE = {(1, 8): "top", (1, 0): "bottom", (2, 8): "north", (0, 0): "west", (2, 0): "south", (0, 8): "east"}


def faces(name, rot=0):
    """What the shape shows a neighbour on each side at a rotation (0-23): for every cell face, the set of its
    sixteen squares the shape closes, as pairs of odd coordinates in eighths of a cell along the face's two axes
    (x, y, z order). A full cube closes FULL_FACE on every side; a destroyed piece closes most of the face at its
    tall end and little or nothing at its broken end. Two neighbours fit when the sets on their shared face
    agree."""
    k = (key(name), rot)
    if k not in _FACES:
        v = info(name)
        ends = v.get("ends") or ([0xFFFF] * 6 if min(v["cover"]) == 1 else [0] * 6)
        out = {side: set() for side in VEC}
        for f, (axis, at) in enumerate(((1, 8), (1, 0), (2, 8), (0, 0), (2, 0), (0, 8))):
            u, w = [a for a in range(3) if a != axis]
            for i in range(4):
                for j in range(4):
                    if ends[f] >> (i * 4 + j) & 1:
                        p = np.zeros(3, int)
                        p[axis], p[u], p[w] = at, 2 * i + 1, 2 * j + 1
                        q = ROT[rot] @ (p - 4) + 4
                        a2 = next(a for a in range(3) if q[a] in (0, 8))
                        out[_PLANE[(a2, int(q[a2]))]].add(tuple(int(q[a]) for a in range(3) if a != a2))
        _FACES[k] = {side: frozenset(pts) for side, pts in out.items()}
    return _FACES[k]


def fit_cost(name, around, toward=None, tilt=0.3):
    """(cost, rotation) of the best fit: see fit. tilt is added for every rotation that is not upright, so a
    piece is only laid on its side or hung upside down when that fits clearly better (a remnant under a lintel)."""
    def cost(r):
        mine = faces(name, r)
        return sum(w * len(mine[side] ^ theirs) for side, (theirs, w) in around.items()) / 16 + (tilt if r >= 4 else 0)
    rots = range(24)
    if toward:                                             # thin axis across that side, flat against it
        axis = next(a for a in range(3) if VEC[toward][a])
        end = 1 if VEC[toward][axis] > 0 else 0

        def flush(r):
            lo, hi = box(name, r)
            size = hi - lo
            return abs((hi if end else lo)[axis] - end) < 0.01 and size[axis] <= size.min() + 0.01 and size[axis] < 0.99
        rots = [r for r in rots if flush(r)] or rots
    r = min(rots, key=lambda r: (round(cost(r), 4), r))
    return round(cost(r), 4), r


def fit(name, around, toward=None, tilt=0.3):
    """The rotation (0-23) at which the shape's faces agree best with what stands round it. around: side ->
    (squares, weight): the squares of the shared face the neighbour closes (faces(neighbour)[opposite side],
    FULL_FACE for a cube, empty for air) and how much a mismatch there costs (2 against something solid, 1 against
    air: a broken face toward the open is normal, a tall end against a low neighbour is a step). toward: keep a
    thin shape flat against that side of its cell (a thin wall's remains flush with its outer face). Upright
    rotations win unless another fits better by more than `tilt`."""
    return fit_cost(name, around, toward, tilt)[1]


_EDGE = {"S": "south", "W": "west", "N": "north", "E": "east"}


def edges(name, rot=0):
    """The sides of its cell where a thin shape stands upright at rotation 0-3: a catwalk's rails, a railing, a
    window pane. catwalkV2Rail has two (both long edges), catwalkV2RailSingle one, catwalkV2RailCorner two that
    meet, a plain catwalkV2 none."""
    return {SIDES[(SIDES.index(_EDGE[c]) + rot) % 4] for c in info(name).get("edges", "")}


def rot_edges(name, wanted):
    """The rotation (0-3) that puts the shape's upright edges exactly on the wanted sides; raises when no turn
    does (the piece has more, fewer or differently placed rails than asked for)."""
    wanted = set(wanted)
    for r in range(4):
        if edges(name, r) == wanted:
            return r
    raise UnknownShape(f"{name} has upright edges on {sorted(edges(name))} at rotation 0: no turn puts them on "
                       f"exactly {sorted(wanted)}")


def turn(rot, quarter_turns):
    """The rotation a block ends up with when the thing it belongs to is turned clockwise (seen from above) by
    quarter turns: what Builder.stamp applies to every block of a part."""
    k = quarter_turns % 4
    if rot >= 28:  # decoration data, outside the 24 orthogonal and four diagonal rotations
        return rot
    if rot >= 24:
        return 24 + (rot - 24 + k) % 4
    return _INDEX[(ROT[k] @ ROT[rot]).tobytes()]


def turn_offset(offset, quarter_turns):
    """A cell offset (dx, dy, dz) turned clockwise by quarter turns, matching turn()."""
    v = ROT[quarter_turns % 4] @ np.array(offset)
    return int(v[0]), int(v[1]), int(v[2])
